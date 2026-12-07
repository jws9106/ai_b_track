"use strict";

const $ = (s) => document.querySelector(s);
const $$ = (s) => Array.from(document.querySelectorAll(s));
const el = (t, c, txt) => {
  const n = document.createElement(t);
  if (c) n.className = c;
  if (txt !== undefined) n.textContent = txt;
  return n;
};
const nf = (n) => (n ?? 0).toLocaleString("ko-KR");

let PAGE = 1, NPAGES = 1, DOCUMENT_REVISION = 0, PAGE_REQUEST = 0;
let DOCUMENT_READY = Promise.resolve();
let SELECTED_DOCUMENT = null, STORED_OFFSET = 0, STORE_REQUEST = 0;
let STRATEGY_LABELS = {};
const HAVE = { doc: false, chunks: 0, store: 0 };

// 청크 카드를 한 번에 모두 그리면 브라우저가 느려진다. 문서가 크면 천 개가 넘는다.
// 미리보기는 앞에서부터 이만큼만 그리고, [더 보기]를 누르면 이어서 그린다.
const PREVIEW_STEP = 40;
let ALL_CHUNKS = [], SHOWN = 0;

// ── 탭 ──────────────────────────────────────────────────────────
function show(pane) {
  $$(".pane").forEach((p) => p.classList.toggle("on", p.id === pane));
  $$(".tab").forEach((t) => {
    t.classList.toggle("on", t.dataset.pane === pane);
    t.setAttribute("aria-current", t.dataset.pane === pane ? "step" : "false");
  });
  gate();
}
$$(".tab").forEach((t) => { t.onclick = () => show(t.dataset.pane); });

/** 앞 단계가 끝나지 않았으면 무엇을 먼저 해야 하는지 안내한다. 탭 이동은 막지 않는다. */
function gate() {
  $("#btn-chunk").disabled = !HAVE.doc;
  $("#btn-embed").disabled = !HAVE.chunks;
  $("#p2-need").classList.toggle("hidden", HAVE.doc);
  $("#p3-need").classList.toggle("hidden", HAVE.chunks > 0);
  $("#p4-need").classList.toggle("hidden", HAVE.store > 0);
  $$(".tab").forEach((t) => {
    const done = (t.dataset.pane === "p1" && HAVE.doc)
      || (t.dataset.pane === "p2" && HAVE.chunks > 0)
      || (t.dataset.pane === "p3" && HAVE.store > 0);
    t.classList.toggle("done", !!done);
  });
}

// ── 상단 현황 ───────────────────────────────────────────────────
function setStatus(part) {
  if (part.doc !== undefined) {
    const d = part.doc;
    HAVE.doc = !!(d && d.loaded);
    $("#st-doc").textContent = HAVE.doc
      ? d.name : "—";
    $("#full-document-name").textContent = HAVE.doc ? d.name : "처리 중인 문서가 없습니다.";
    $("#doc-name-toggle").title = HAVE.doc ? d.name + " — 전체 이름 보기" : "처리 중인 문서가 없습니다.";
    $("#doc-name-toggle").disabled = !HAVE.doc;
    $("#st-size").textContent = HAVE.doc
      ? nf(d.n_pages) + "쪽 · " + nf(d.n_chars) + "자" : "—";
  }
  if (part.chunks !== undefined) {
    HAVE.chunks = part.chunks.count || 0;
    $("#st-chunks").textContent = HAVE.chunks
      ? nf(HAVE.chunks) + "개 · " + (part.chunks.label || "") : "—";
  }
  if (part.store !== undefined) {
    const s = part.store;
    HAVE.store = s.total || 0;
    $("#st-store").textContent = nf(HAVE.store);
    $("#st-database").textContent = s.database || "ChromaDB";
    $("#st-model").textContent = s.model ? s.model : "—";
  }
  gate();
}

$("#doc-name-toggle").onclick = () => {
  const button = $("#doc-name-toggle");
  const expanded = button.getAttribute("aria-expanded") !== "true";
  button.setAttribute("aria-expanded", String(expanded));
  $("#full-document-name").classList.toggle("hidden", !expanded);
};

function msg(id, text, kind) {
  const n = $(id);
  n.textContent = text || "";
  n.className = "msg" + (kind ? " " + kind : "");
}

async function api(path, opts) {
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({ error: "응답을 읽지 못했습니다" }));
  if (!res.ok || data.error) throw new Error(data.error || ("HTTP " + res.status));
  return data;
}

function cards(target, items) {
  const box = $(target);
  box.innerHTML = "";
  box.classList.remove("hidden");
  items.forEach(([k, v, warn]) => {
    const c = el("div", "card" + (warn ? " warn" : ""));
    c.appendChild(el("span", "k", k));
    c.appendChild(el("span", "v", v));
    box.appendChild(c);
  });
}

// ── ① PDF 업로드 ────────────────────────────────────────────────
function showDoc(d) {
  if (!d.loaded) { clearCurrentDocument(); return; }
  const thin = (d.thin_pages || []).length;
  cards("#doc-summary", [
    ["쪽", nf(d.n_pages)],
    ["뽑아낸 글자", nf(d.n_chars)],
    ["글자가 거의 없는 쪽", nf(thin), thin > 0],
  ]);
  NPAGES = d.n_pages; PAGE = 1;
  $("#doc-view").classList.remove("hidden");
  drawBars(d.pages || []);
  loadPage().catch(e => msg("#upload-msg", e.message, "err"));
  setStatus({ doc: d });
}

function drawBars(pages) {
  const box = $("#page-bars");
  box.innerHTML = "";
  const max = Math.max(1, ...pages.map((p) => p.n_chars));
  pages.forEach((p) => {
    const b = el("i");
    b.style.height = Math.max(3, Math.round((p.n_chars / max) * 42)) + "px";
    if (p.thin) b.classList.add("thin");
    b.title = p.page + "쪽 · " + nf(p.n_chars) + "자";
    b.onclick = () => { PAGE = p.page; loadPage(); };
    box.appendChild(b);
  });
}

async function loadPage() {
  const revision = DOCUMENT_REVISION, request = ++PAGE_REQUEST;
  const d = await api("/api/document?page=" + PAGE);
  if (revision !== DOCUMENT_REVISION || request !== PAGE_REQUEST) return;
  if (!d.loaded) { clearCurrentDocument(); return; }
  PAGE = d.page; NPAGES = d.n_pages;
  $("#page-label").textContent = PAGE + " / " + NPAGES;
  $("#page-chars").textContent = nf(d.n_chars) + "자"
    + (d.thin ? " — 글자가 거의 없습니다. 원본 PDF의 이 쪽을 열어 보세요." : "");
  $("#page-chars").className = "hint" + (d.thin ? " warn-text" : "");
  $("#doc-text").textContent = d.text || "(뽑아낸 글자가 없습니다)";
  const bars = $("#page-bars").children;
  for (let i = 0; i < bars.length; i++) bars[i].classList.toggle("cur", i === PAGE - 1);
}

function clearCurrentDocument() {
  DOCUMENT_REVISION++;
  PAGE = NPAGES = 1;
  ALL_CHUNKS = []; SHOWN = 0;
  ["#doc-summary", "#doc-view", "#chunk-summary", "#full-document-name"].forEach(id => $(id).classList.add("hidden"));
  ["#doc-summary", "#doc-text", "#page-bars", "#chunk-list", "#chunk-summary"].forEach(id => $(id).innerHTML = "");
  $("#page-label").textContent = "—";
  $("#page-chars").textContent = "";
  $("#doc-name-toggle").setAttribute("aria-expanded", "false");
  setStatus({ doc: { loaded: false }, chunks: { count: 0 } });
  msg("#chunk-msg", "");
  msg("#embed-msg", "");
}

$("#file").onchange = () => {
  if (!$("#file").files[0]) return;
  clearCurrentDocument();
  msg("#upload-msg", "파일을 선택했습니다. [업로드 & 파싱]을 눌러 주세요.");
  $("#btn-upload").disabled = true;
  $("#file").disabled = true;
  DOCUMENT_READY = DOCUMENT_READY.catch(() => {}).then(() => api("/api/document/reset", { method: "POST" }));
  DOCUMENT_READY.then(() => {
    $("#btn-upload").disabled = false;
  }).catch(e => {
    msg("#upload-msg", "작업 상태 초기화 실패: " + e.message + " — 파일을 다시 선택하세요.", "err");
  }).finally(() => { $("#file").disabled = false; });
};

$("#btn-upload").onclick = async () => {
  const f = $("#file").files[0];
  if (!f) return msg("#upload-msg", "PDF를 골라 주세요", "err");
  $("#btn-upload").disabled = true;
  $("#file").disabled = true;
  clearCurrentDocument();
  msg("#upload-msg", "파싱 중…");
  const fd = new FormData(); fd.append("file", f);
  try {
    await DOCUMENT_READY;
    const d = await api("/api/upload", { method: "POST", body: fd });
    showDoc(d);
    msg("#upload-msg", "파싱 완료 — ② 청킹으로 넘어가세요", "ok");
  } catch (e) { msg("#upload-msg", e.message, "err"); }
  finally { $("#btn-upload").disabled = false; $("#file").disabled = false; }
};

$("#page-prev").onclick = () => { if (PAGE > 1) { PAGE--; loadPage(); } };
$("#page-next").onclick = () => { if (PAGE < NPAGES) { PAGE++; loadPage(); } };

// ── ② 청킹 ──────────────────────────────────────────────────────
function chunkNode(c, extra) {
  const n = el("div", "chunk");
  const meta = el("div", "meta");
  if (extra && extra.rank !== undefined) meta.appendChild(el("span", "no", extra.rank + "위"));
  meta.appendChild(el("span", "no", "#" + (c.chunk_index ?? c.index)));
  if (extra && extra.score !== undefined)
    meta.appendChild(el("span", "score", "유사도 " + extra.score));
  meta.appendChild(el("span", null, (c.n_chars ?? c.text.length) + "자"));
  if (c.page) meta.appendChild(el("span", null, c.page + "쪽"));
  if (c.document) meta.appendChild(el("span", null, c.document));
  n.appendChild(meta);
  n.appendChild(el("div", "body", c.text));
  const toggle = el("button", "chunk-toggle", "원문 펼치기");
  toggle.setAttribute("aria-expanded", "false");
  const toggleBody = () => {
    const open = n.classList.toggle("open");
    toggle.setAttribute("aria-expanded", String(open));
    toggle.textContent = open ? "원문 접기" : "원문 펼치기";
  };
  toggle.onclick = (event) => { event.stopPropagation(); toggleBody(); };
  n.appendChild(toggle);
  n.onclick = (event) => {
    if (!event.target.closest("button, details")) toggleBody();
  };
  return n;
}

function renderMoreChunks() {
  const list = $("#chunk-list");
  const old = $("#chunk-more");
  if (old) old.remove();

  const next = ALL_CHUNKS.slice(SHOWN, SHOWN + PREVIEW_STEP);
  next.forEach((c) => list.appendChild(chunkNode({ ...c, chunk_index: c.index })));
  SHOWN += next.length;

  if (SHOWN < ALL_CHUNKS.length) {
    const bar = el("div", "more");
    bar.id = "chunk-more";
    bar.appendChild(el("span", "hint",
      ALL_CHUNKS.length + "개 중 " + SHOWN + "개를 보고 있습니다"));
    const b = el("button", null, "더 보기");
    b.onclick = renderMoreChunks;
    bar.appendChild(b);
    list.appendChild(bar);
  }
}

$("#btn-chunk").onclick = async () => {
  const revision = DOCUMENT_REVISION;
  const strategy = document.querySelector("input[name=strategy]:checked").value;
  const size = Number($("#size").value) || 500;
  msg("#chunk-msg", "자르는 중…");
  try {
    const d = await api("/api/chunk", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ strategy, size }),
    });
    if (revision !== DOCUMENT_REVISION) return;
    cards("#chunk-summary", [
      ["전략", d.strategy_label],
      ["청크", nf(d.summary.count)],
      ["최대", nf(d.summary.max) + "자"],
      ["최소", nf(d.summary.min) + "자"],
      ["평균", nf(d.summary.avg) + "자"],
    ]);
    ALL_CHUNKS = d.chunks;
    SHOWN = 0;
    $("#chunk-list").innerHTML = "";
    renderMoreChunks();
    setStatus({ chunks: { count: d.summary.count, label: d.strategy_label } });
    msg("#chunk-msg", "청크 " + d.summary.count + "개 — ③ 임베딩으로 넘어가세요", "ok");
  } catch (e) { msg("#chunk-msg", e.message, "err"); }
};

// ── ③ 임베딩 ────────────────────────────────────────────────────
function showStore(s) {
  cards("#store-summary", [
    ["적재된 청크", nf(s.total)],
    ["임베딩 모델", s.model || "-"],
    ["차원", s.dim ? nf(s.dim) : "-"],
  ]);
  const wrap = $("#store-docs");
  wrap.innerHTML = "";
  if (s.documents && s.documents.length) {
    const t = el("table", "document-table");
    const hr = el("tr");
    ["문서", "청크", "청킹 전략", "삭제"].forEach((h) => hr.appendChild(el("th", null, h)));
    const thead = el("thead"); thead.appendChild(hr); t.appendChild(thead);
    const tb = el("tbody");
    s.documents.forEach((d) => {
      const tr = el("tr");
      tr.classList.toggle("selected", SELECTED_DOCUMENT === d.document);
      const nameCell = el("td");
      const select = el("button", "document-link", d.document);
      select.setAttribute("aria-pressed", String(SELECTED_DOCUMENT === d.document));
      select.onclick = () => selectStoredDocument(d.document);
      nameCell.appendChild(select);
      tr.appendChild(nameCell);
      tr.appendChild(el("td", null, nf(d.chunks)));
      const strategyCell = el("td");
      strategyCell.textContent = STRATEGY_LABELS[d.strategy] || d.strategy;
      tr.appendChild(strategyCell);
      const deleteCell = el("td", "delete-cell");
      const trash = el("button", "trash");
      trash.innerHTML = '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7M14 10v7"/></svg>';
      trash.title = d.document + "의 DB 기록 삭제";
      trash.setAttribute("aria-label", trash.title);
      trash.onclick = () => deleteStoredDocument(d, trash);
      deleteCell.appendChild(trash);
      tr.appendChild(deleteCell);
      tb.appendChild(tr);
    });
    t.appendChild(tb); wrap.appendChild(t);
  }
  if (SELECTED_DOCUMENT && !(s.documents || []).some(d => d.document === SELECTED_DOCUMENT)) clearStoredDocument();
  if (!s.total) wrap.appendChild(el("p", "hint", "데이터베이스에 적재된 문서가 없습니다."));
  setStatus({ store: s });
}

function clearStoredDocument() {
  SELECTED_DOCUMENT = null; STORE_REQUEST++;
  $("#stored-document").classList.add("hidden");
  $("#stored-records").innerHTML = "";
  $("#peek-out").classList.add("hidden");
  $("#peek-document").textContent = "문서 목록에서 조회할 문서를 선택하세요.";
}

async function selectStoredDocument(name, more = false) {
  const request = ++STORE_REQUEST;
  if (!more) {
    SELECTED_DOCUMENT = name; STORED_OFFSET = 0;
    $("#stored-records").innerHTML = "";
    $("#peek-out").classList.add("hidden");
    $("#peek-idx").value = 0;
  }
  $("#stored-document").classList.remove("hidden");
  $("#stored-title").textContent = name + " — 조회 중…";
  $("#peek-document").textContent = "선택 문서: " + name;
  $("#stored-more").classList.add("hidden");
  $$(".document-link").forEach(b => {
    const selected = b.textContent === name;
    b.setAttribute("aria-pressed", String(selected));
    b.closest("tr").classList.toggle("selected", selected);
  });
  try {
    const d = await api("/api/store/document", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ document: name, offset: STORED_OFFSET }),
    });
    if (request !== STORE_REQUEST) return;
    $("#stored-title").textContent = name + " · " + nf(d.total) + "개 청크";
    d.records.forEach(r => {
      const card = chunkNode({ ...r, document: null });
      card.querySelector(".meta").appendChild(el("span", null, STRATEGY_LABELS[r.strategy] || r.strategy));
      const vector = el("details", "vector-details");
      const summary = el("summary");
      summary.appendChild(el("span", "vector-dimension", "벡터 " + nf(r.dim) + "차원"));
      summary.appendChild(el("span", "vector-action", "앞 10개 보기"));
      vector.appendChild(summary);
      vector.appendChild(el("div", "vec", "[" + r.vector_head.join(", ") + ", …]"));
      vector.addEventListener("toggle", () => {
        summary.querySelector(".vector-action").textContent = vector.open ? "접기" : "앞 10개 보기";
      });
      card.appendChild(vector);
      $("#stored-records").appendChild(card);
    });
    if (!d.total) $("#stored-records").appendChild(el("p", "hint", "이 문서의 DB 기록이 없습니다."));
    STORED_OFFSET = d.next_offset;
    $("#stored-more").classList.toggle("hidden", STORED_OFFSET >= d.total);
  } catch (e) {
    if (request === STORE_REQUEST) $("#stored-title").textContent = e.message;
  }
}
$("#stored-more").onclick = () => selectStoredDocument(SELECTED_DOCUMENT, true);

async function deleteStoredDocument(d, button) {
  if (!confirm(d.document + "\n\n이 문서의 청크 " + d.chunks + "개와 벡터·메타데이터를 데이터베이스에서 삭제할까요? 원본 PDF와 현재 파싱·청킹 결과는 유지됩니다.")) return;
  button.disabled = true;
  try {
    const result = await api("/api/store/delete-document", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ document: d.document }),
    });
    showStore(result.status);
    $("#hits").innerHTML = "";
    $("#answer").classList.add("hidden");
    $("#query-vec").classList.add("hidden");
    msg("#embed-msg", d.document + " · " + result.deleted + "개 청크 삭제 완료", "ok");
  } catch (e) { msg("#embed-msg", e.message, "err"); }
  finally { button.disabled = false; }
}

$("#btn-embed").onclick = async () => {
  msg("#embed-msg", "임베딩 중… 창을 닫지 마세요");
  $("#btn-embed").disabled = true;
  try {
    const d = await api("/api/embed", { method: "POST" });
    showStore(d.status);
    msg("#embed-msg", d.added + "건 적재 완료 — ④ 검색으로 넘어가세요", "ok");
  } catch (e) { msg("#embed-msg", e.message, "err"); }
  finally { $("#btn-embed").disabled = false; }
};

$("#btn-reset").onclick = async () => {
  if (!confirm("데이터베이스의 모든 문서·청크·벡터를 삭제할까요?")) return;
  try {
    const d = await api("/api/reset", { method: "POST" });
    clearStoredDocument();
    showStore(d.status);
    $("#hits").innerHTML = "";
    $("#answer").classList.add("hidden");
    $("#query-vec").classList.add("hidden");
    msg("#embed-msg", "데이터베이스를 비웠습니다", "ok");
  } catch (e) { msg("#embed-msg", e.message, "err"); }
};

$("#btn-peek").onclick = async () => {
  const idx = Number($("#peek-idx").value) || 0;
  if (!SELECTED_DOCUMENT) return msg("#peek-msg", "문서 목록에서 조회할 문서를 선택하세요", "err");
  try {
    const d = await api("/api/vector", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ document: SELECTED_DOCUMENT, chunk_index: idx }),
    });
    const out = $("#peek-out");
    out.classList.remove("hidden");
    out.textContent = "#" + idx + " → " + d.dim + "차원 중 앞 10개  ["
      + d.head.join(", ") + ", …]";
    msg("#peek-msg", "", "ok");
  } catch (e) { msg("#peek-msg", e.message, "err"); }
};

// ── ④ 검색 ──────────────────────────────────────────────────────
async function search() {
  const query = $("#query").value.trim();
  const k = Number($("#k").value) || 5;
  const wantAnswer = $("#gen").checked;
  if (!query) return msg("#search-msg", "질문을 입력하세요", "err");
  msg("#search-msg", wantAnswer ? "검색하고 답을 만드는 중…" : "검색 중…");
  $("#answer").classList.add("hidden");
  try {
    const d = await api("/api/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query, k, answer: wantAnswer }),
    });

    if (d.answer) {
      const a = $("#answer");
      a.innerHTML = "";
      a.classList.remove("hidden");
      const head = el("div", "head");
      head.appendChild(el("span", null, "답변 · " + d.answer.model));
      head.appendChild(el("span", null, "근거 " + d.answer.used.length + "조각"));
      head.appendChild(el("span", null, "프롬프트 " + nf(d.answer.prompt_chars) + "자"));
      head.appendChild(el("span", null, d.answer.latency + "초"));
      a.appendChild(head);
      a.appendChild(el("div", "text", d.answer.text));
    }

    const v = $("#query-vec");
    v.classList.remove("hidden");
    v.textContent = "질문 벡터 " + d.dim + "차원 중 앞 10개 — ["
      + d.query_vector_head.join(", ") + ", …]";
    const box = $("#hits");
    box.innerHTML = "";
    if (!d.hits.length) {
      box.appendChild(el("p", "hint", "데이터베이스가 비어 있습니다. ③에서 먼저 적재하세요."));
    } else {
      d.hits.forEach((h) => box.appendChild(chunkNode(h, { rank: h.rank, score: h.score })));
    }
    msg("#search-msg", d.hits.length + "건", "ok");
  } catch (e) { msg("#search-msg", e.message, "err"); }
}

$("#btn-search").onclick = search;
$("#query").addEventListener("keydown", (e) => { if (e.key === "Enter") search(); });

// ── 시작 ────────────────────────────────────────────────────────
(async () => {
  const initialRevision = DOCUMENT_REVISION;
  try {
    const s = await api("/api/status");
    STRATEGY_LABELS = s.strategies || {};
    showStore(s.store);
    if (initialRevision !== DOCUMENT_REVISION) return;
    if (s.document && s.document.loaded) {
      showDoc(s.document);
      msg("#upload-msg", "현재 파싱된 문서입니다. 다른 파일을 선택하면 이전 결과가 초기화됩니다.");
    } else clearCurrentDocument();
    // 새로고침해도 청킹까지 진행한 상태가 현황에 남아 있어야 한다
    const c = s.chunking || {};
    if (c.summary && c.summary.count) {
      setStatus({ chunks: { count: c.summary.count, label: c.label } });
      const r = document.querySelector('input[name=strategy][value="' + c.strategy + '"]');
      if (r) r.checked = true;
      if (c.size) $("#size").value = c.size;
    }
  } catch (e) { /* 서버가 막 시작했을 때는 조용히 넘어간다 */ }
  show("p1");
})();
