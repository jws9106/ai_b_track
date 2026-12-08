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
  $("#p5-need").classList.toggle("hidden", HAVE.store > 0);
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
// 문장 조각을 이어 그리고, 질문과 가장 가까운 조각만 <mark>로 감싼다.
// 조각 앞뒤 공백은 강조 밖에 둔다. 조각을 이어 붙이면 청크 원문과 같다.
function highlightedBody(sentences, best) {
  const body = el("div", "body");
  sentences.forEach((s, i) => {
    if (i !== best) { body.appendChild(document.createTextNode(s.text)); return; }
    const [, pre, core, post] = s.text.match(/^(\s*)([\s\S]*?)(\s*)$/);
    if (pre) body.appendChild(document.createTextNode(pre));
    const mark = el("mark", "hl", core);
    mark.title = "질문과 가장 가까운 문장 · 유사도 " + s.score;
    body.appendChild(mark);
    if (post) body.appendChild(document.createTextNode(post));
  });
  return body;
}

function chunkNode(c, extra) {
  const n = el("div", "chunk");
  const meta = el("div", "meta");
  if (extra && extra.rank !== undefined) meta.appendChild(el("span", "no", extra.rank + "위"));
  meta.appendChild(el("span", "no", "#" + (c.chunk_index ?? c.index)));
  if (extra && extra.score !== undefined)
    meta.appendChild(el("span", "score", (extra.scoreLabel || "유사도") + " " + extra.score));
  if (c.vector_rank !== undefined) {           // 하이브리드: 두 방식에서의 순위
    meta.appendChild(el("span", null, c.vector_rank
      ? "벡터 " + c.vector_rank + "위 (" + c.vector_score + ")" : "벡터 후보 밖"));
    meta.appendChild(el("span", null, c.bm25_rank
      ? "BM25 " + c.bm25_rank + "위 (" + c.bm25_score + ")" : "BM25 후보 밖"));
  }
  if (c.matched && c.matched.length)
    meta.appendChild(el("span", null, "일치 단어: " + c.matched.join(", ")));
  meta.appendChild(el("span", null, (c.n_chars ?? c.text.length) + "자"));
  if (c.page) meta.appendChild(el("span", null, c.page + "쪽"));
  if (c.document) meta.appendChild(el("span", null, c.document));
  const hl = c.sentences && c.best !== null && c.best !== undefined ? c.sentences[c.best] : null;
  if (hl) meta.appendChild(el("span", "hl-score", "최근접 문장 유사도 " + hl.score));
  n.appendChild(meta);
  n.appendChild(hl ? highlightedBody(c.sentences, c.best) : el("div", "body", c.text));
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
  // 강조한 문장이 접힌 두 줄 밖에 있을 수 있으므로 펼친 상태로 보여 준다
  if (hl) toggleBody();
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
  msg("#chunk-msg", strategy === "semantic"
    ? "문장마다 임베딩해 경계를 찾는 중… (임베딩 API 호출)" : "자르는 중…");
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

// ── ③ 의미 기반 청킹 그래프 ─────────────────────────────────────
// 가로축은 문장 경계(문장 i와 i+1 사이), 세로축은 두 문장의 임베딩 유사도다.
// 점선은 하위 20% 임계값, 세로선은 청크가 나뉜 곳이다.
const SVG_NS = "http://www.w3.org/2000/svg";
const svgEl = (t, attrs) => {
  const n = document.createElementNS(SVG_NS, t);
  for (const k in attrs) n.setAttribute(k, attrs[k]);
  return n;
};
const BREAK_LABEL = { semantic: "의미 경계", size: "길이 상한 경계" };
let SEMANTIC_PROFILE = null;

function drawSemanticChart(box, p) {
  SEMANTIC_PROFILE = p;
  box.innerHTML = "";
  if (!p || !p.sims || !p.sims.length) { box.classList.add("hidden"); return; }
  box.classList.remove("hidden");

  const sims = p.sims, n = sims.length;
  const nSem = p.breaks.filter((b) => b.kind === "semantic").length;
  const nCap = p.breaks.length - nSem;
  const breakAt = new Map(p.breaks.map((b) => [b.after, b.kind]));
  const summary = "문장 " + nf(p.n_sentences) + "개 · 하위 " + p.percentile + "% 임계값 "
    + p.threshold + " · 의미 경계 " + nf(nSem) + "곳 · 길이 상한(" + nf(p.size) + "자) 경계 " + nf(nCap) + "곳";

  const head = el("div", "chart-head");
  head.appendChild(el("strong", null, "이웃 문장 유사도와 청크 경계"));
  head.appendChild(el("span", "hint", summary));
  box.appendChild(head);

  const legend = el("div", "chart-legend");
  [["line", "이웃 문장 유사도"], ["thr", "임계값 (하위 " + p.percentile + "%)"],
   ["sem", "의미 경계"], ["cap", "길이 상한 경계"]].forEach(([k, label]) => {
    const item = el("span");
    item.appendChild(el("i", "sw sw-" + k));
    item.appendChild(document.createTextNode(label));
    legend.appendChild(item);
  });
  box.appendChild(legend);

  const W = Math.max(480, box.clientWidth), H = 240;
  const m = { l: 44, r: 16, t: 12, b: 28 };
  const pw = W - m.l - m.r, ph = H - m.t - m.b;
  let lo = sims.reduce((a, v) => Math.min(a, v), Infinity);
  let hi = sims.reduce((a, v) => Math.max(a, v), -Infinity);
  lo = Math.floor(lo * 10) / 10;
  hi = Math.min(1, Math.ceil(hi * 10) / 10);
  if (hi <= lo) hi = lo + 0.1;
  const x = (i) => m.l + (n === 1 ? pw / 2 : (i / (n - 1)) * pw);
  const y = (v) => m.t + ((hi - v) / (hi - lo)) * ph;

  const svg = svgEl("svg", { width: W, height: H, viewBox: "0 0 " + W + " " + H,
    role: "img", "aria-label": "이웃 문장 유사도 선 그래프. " + summary });
  for (let k = 0; k <= 4; k++) {
    const v = lo + ((hi - lo) * k) / 4, yy = y(v);
    svg.appendChild(svgEl("line", { x1: m.l, x2: W - m.r, y1: yy, y2: yy, class: "grid" }));
    const t = svgEl("text", { x: m.l - 6, y: yy + 4, class: "tick", "text-anchor": "end" });
    t.textContent = v.toFixed(2);
    svg.appendChild(t);
  }
  for (let k = 0; k <= 4; k++) {
    const i = Math.round(((n - 1) * k) / 4);
    const t = svgEl("text", { x: x(i), y: H - 8, class: "tick",
      "text-anchor": k === 0 ? "start" : k === 4 ? "end" : "middle" });
    t.textContent = "문장 " + nf(i + 1);
    svg.appendChild(t);
  }
  p.breaks.forEach((b) => svg.appendChild(svgEl("line", {
    x1: x(b.after), x2: x(b.after), y1: m.t, y2: m.t + ph,
    class: b.kind === "semantic" ? "brk-sem" : "brk-cap" })));
  let d = "";
  sims.forEach((v, i) => { d += (i ? "L" : "M") + x(i).toFixed(1) + "," + y(v).toFixed(1); });
  svg.appendChild(svgEl("path", { d, class: "sim-line" }));
  if (p.threshold !== null && p.threshold !== undefined) {
    const ty = y(p.threshold);
    svg.appendChild(svgEl("line", { x1: m.l, x2: W - m.r, y1: ty, y2: ty, class: "thr" }));
  }

  // 마우스를 올린 경계의 유사도·청크 번호·앞뒤 문장을 보여 준다
  const cross = svgEl("line", { y1: m.t, y2: m.t + ph, class: "cross", visibility: "hidden" });
  const dot = svgEl("circle", { r: 4, class: "dot", visibility: "hidden" });
  const hit = svgEl("rect", { x: m.l, y: m.t, width: pw, height: ph, fill: "transparent" });
  svg.append(cross, dot, hit);
  const wrap = el("div", "chart-wrap");
  const tip = el("div", "chart-tip hidden");
  wrap.append(svg, tip);
  box.appendChild(wrap);

  hit.addEventListener("mousemove", (ev) => {
    const px = ev.clientX - svg.getBoundingClientRect().left;
    const i = Math.max(0, Math.min(n - 1, Math.round(((px - m.l) / pw) * (n - 1))));
    const cx = x(i), cy = y(sims[i]);
    cross.setAttribute("x1", cx); cross.setAttribute("x2", cx);
    dot.setAttribute("cx", cx); dot.setAttribute("cy", cy);
    cross.setAttribute("visibility", "visible"); dot.setAttribute("visibility", "visible");
    tip.innerHTML = "";
    tip.appendChild(el("strong", null, "문장 " + nf(i + 1) + " → " + nf(i + 2)
      + " · 유사도 " + sims[i].toFixed(3)));
    const kind = breakAt.get(i);
    tip.appendChild(el("div", kind ? "tip-break" : "hint", kind
      ? BREAK_LABEL[kind] + " · 청크 #" + p.chunk_of[i] + " | #" + p.chunk_of[i + 1]
      : "청크 #" + p.chunk_of[i] + " 안"));
    tip.appendChild(el("div", "tip-sent", "① " + p.snippets[i]));
    tip.appendChild(el("div", "tip-sent", "② " + p.snippets[i + 1]));
    tip.classList.remove("hidden");
    const left = cx + 14 + 280 > W ? cx - 14 - 280 : cx + 14;
    tip.style.left = Math.max(0, left) + "px";
  });
  hit.addEventListener("mouseleave", () => {
    tip.classList.add("hidden");
    cross.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden");
  });

  // 표로 보기: 그래프를 읽기 어려울 때 경계 위치를 숫자로 확인한다
  const det = el("details", "chart-table");
  det.appendChild(el("summary", null, "경계 목록 표로 보기 (" + nf(p.breaks.length) + "곳)"));
  const t = el("table", "document-table");
  const hr = el("tr");
  ["경계 (문장)", "종류", "유사도", "청크"].forEach((h) => hr.appendChild(el("th", null, h)));
  const thead = el("thead"); thead.appendChild(hr); t.appendChild(thead);
  const tb = el("tbody");
  p.breaks.forEach((b) => {
    const tr = el("tr");
    tr.appendChild(el("td", null, nf(b.after + 1) + " → " + nf(b.after + 2)));
    tr.appendChild(el("td", null, BREAK_LABEL[b.kind]));
    tr.appendChild(el("td", null, sims[b.after].toFixed(3)));
    tr.appendChild(el("td", null, "#" + p.chunk_of[b.after] + " | #" + p.chunk_of[b.after + 1]));
    tb.appendChild(tr);
  });
  t.appendChild(tb); det.appendChild(t); box.appendChild(det);
}

let SEMANTIC_RESIZE = 0;
window.addEventListener("resize", () => {
  clearTimeout(SEMANTIC_RESIZE);
  SEMANTIC_RESIZE = setTimeout(() => {
    if (SEMANTIC_PROFILE) drawSemanticChart($("#semantic-chart"), SEMANTIC_PROFILE);
  }, 150);
});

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
  drawSemanticChart($("#semantic-chart"), null);
  $("#peek-out").classList.add("hidden");
  $("#peek-document").textContent = "문서 목록에서 조회할 문서를 선택하세요.";
}

async function selectStoredDocument(name, more = false) {
  const request = ++STORE_REQUEST;
  if (!more) {
    SELECTED_DOCUMENT = name; STORED_OFFSET = 0;
    $("#stored-records").innerHTML = "";
    drawSemanticChart($("#semantic-chart"), null);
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
    if (!more) drawSemanticChart($("#semantic-chart"), d.profile);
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
    clearRerank();
    $("#answer").classList.add("hidden");
    $("#hyde-box").classList.add("hidden");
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
    clearRerank();
    $("#answer").classList.add("hidden");
    $("#hyde-box").classList.add("hidden");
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
  const wantHighlight = $("#hl").checked;
  const mode = $("#mode").value;
  const wantHyde = $("#hyde").checked;
  if (!query) return msg("#search-msg", "질문을 입력하세요", "err");
  msg("#search-msg", (wantHyde ? "영문 가상 답변을 만들고 " : "")
    + (wantAnswer ? "검색하고 답을 만드는 중…" : "검색 중…"));
  $("#answer").classList.add("hidden");
  $("#hyde-box").classList.add("hidden");
  try {
    const d = await api("/api/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query, k, mode, hyde: wantHyde, answer: wantAnswer, highlight: wantHighlight }),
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
    if (d.hyde) {
      const hb = $("#hyde-box");
      hb.innerHTML = "";
      const head = el("div", "head");
      head.appendChild(el("span", null, "HyDE 가상 답변 (영문) · " + d.hyde.model));
      head.appendChild(el("span", null, nf(d.hyde.text.length) + "자"));
      head.appendChild(el("span", null, d.hyde.latency + "초"));
      hb.appendChild(head);
      hb.appendChild(el("div", "text", d.hyde.text));
      hb.appendChild(el("p", "hint", "모델이 지어낸 문단이며 검색에만 씁니다. "
        + "실제 근거는 아래 검색 결과이고, 답변 생성도 검색 결과만 사용합니다."));
      hb.classList.remove("hidden");
    }

    const lines = [];
    const MAX_TOKENS_SHOWN = 40;
    if (d.query_vector_head)
      lines.push((d.hyde ? "검색 벡터 (질문 + 가상 답변 평균) " : "질문 벡터 ") + d.dim
        + "차원 중 앞 10개 — [" + d.query_vector_head.join(", ") + ", …]");
    if (d.query_tokens)
      lines.push("BM25 " + (d.hyde ? "질문 + 가상 답변" : "질문") + " 토큰 " + d.query_tokens.length + "개 — ["
        + d.query_tokens.slice(0, MAX_TOKENS_SHOWN).join(", ")
        + (d.query_tokens.length > MAX_TOKENS_SHOWN ? ", …" : "") + "]");
    if (d.mode === "hybrid")
      lines.push("하이브리드 — 두 방식에서 각각 " + d.candidates + "개 후보, RRF = Σ 1/(" + d.rrf_k + " + 순위)");
    v.textContent = lines.join("\n");
    const box = $("#hits");
    box.innerHTML = "";
    if (!d.hits.length) {
      box.appendChild(el("p", "hint", d.mode === "bm25" && HAVE.store
        ? "질문의 단어와 겹치는 청크가 없습니다. 다른 단어로 물어보거나 벡터 검색을 써 보세요."
        : "데이터베이스가 비어 있습니다. ③에서 먼저 적재하세요."));
    } else {
      const scoreLabel = { hybrid: "RRF", bm25: "BM25" }[d.mode] || "유사도";
      d.hits.forEach((h) => box.appendChild(chunkNode(h, { rank: h.rank, score: h.score, scoreLabel })));
    }
    if (d.highlight_error) msg("#search-msg", d.hits.length + "건 · 문장 하이라이트 실패 — " + d.highlight_error, "err");
    else msg("#search-msg", d.hits.length + "건", "ok");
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

// ── ⑤ 재정렬 ────────────────────────────────────────────────────
// RR: 마지막 재정렬 결과. 기준값을 움직이면 서버를 다시 부르지 않고 이 결과로 다시 그린다.
let RR = null, RR_ANSWER_TH = null, RR_ANSWER_K = null;
const rrKey = (h) => h.document + "#" + h.chunk_index;

function rrThreshold() {
  const v = Number($("#rr-th-num").value);
  return Number.isFinite(v) ? Math.max(0, Math.min(1, v)) : 0.5;
}

function clearRerank() {
  RR = null; RR_ANSWER_TH = null;
  ["#rr-summary", "#rr-grid", "#rr-answers", "#rr-answers-label", "#btn-rr-answer"]
    .forEach((id) => $(id).classList.add("hidden"));
  $("#rr-before-list").innerHTML = "";
  $("#rr-after-list").innerHTML = "";
  $("#rr-answers").innerHTML = "";
}

function rrPasses(r, th) { return r.status === "ok" && r.probability >= th; }

function renderRerank() {
  if (!RR) return;
  const th = rrThreshold(), k = Number($("#rr-k").value) || 5;
  const afterByKey = new Map(RR.after.map((r) => [rrKey(r), r]));
  const passing = RR.after.filter((r) => rrPasses(r, th));

  cards("#rr-summary", [
    ["후보", nf(RR.candidates) + "개"],
    ["판정 모델", RR.model],
    ["기준값 " + th.toFixed(2) + " 이상", nf(passing.length) + "개", passing.length === 0],
    ["판정 실패", nf(RR.failed) + "건", RR.failed > 0],
    ["판정 시간", RR.latency + "초"],
  ]);
  $("#rr-th-info").textContent = passing.length
    ? "기준값 이상 " + passing.length + "개 중 위에서 " + Math.min(k, passing.length) + "개를 답변 근거로 씁니다."
    : "기준값 이상인 청크가 없습니다. 답변 대신 관련 근거가 없다고 알립니다.";

  // 왼쪽: 벡터 검색 순위. 각 후보가 재정렬 후 몇 위로 갔는지 함께 적는다.
  const left = $("#rr-before-list");
  left.innerHTML = "";
  RR.before.forEach((b) => {
    const r = afterByKey.get(rrKey(b));
    const li = el("li");
    li.dataset.key = rrKey(b);
    li.classList.toggle("pass", rrPasses(r, th));
    const top = el("div", "top");
    top.appendChild(el("span", "rk", b.rank));
    top.appendChild(el("span", null, "#" + b.chunk_index));
    top.appendChild(el("span", "sim", b.score.toFixed(3)));
    top.appendChild(el("span", "to", "→ " + r.rank + "위"));
    li.appendChild(top);
    li.appendChild(el("div", "snip", b.text));
    li.title = b.document + " · " + b.page + "쪽";
    left.appendChild(li);
  });

  // 오른쪽: 재정렬 순서. 순위 변동·판정 확률·기준값 통과 여부를 붙인다.
  const right = $("#rr-after-list");
  right.innerHTML = "";
  RR.after.forEach((r) => {
    const card = chunkNode(r, { rank: r.rank, score: r.score, scoreLabel: "벡터 유사도" });
    card.dataset.key = rrKey(r);
    const line = el("div", "rr-line");
    const delta = el("span", "delta " + (r.change > 0 ? "up" : r.change < 0 ? "down" : "same"),
      r.change > 0 ? "▲ " + r.change : r.change < 0 ? "▼ " + (-r.change) : "– 0");
    delta.title = "벡터 " + r.before_rank + "위 → 재정렬 " + r.rank + "위";
    line.appendChild(delta);
    line.appendChild(el("span", "hint", r.before_rank + "위 → " + r.rank + "위"));
    if (r.status === "ok") {
      const bar = el("span", "prob");
      bar.setAttribute("role", "img");
      bar.setAttribute("aria-label", "근거 확률 " + r.probability.toFixed(3) + ", 기준값 " + th.toFixed(2));
      const fill = el("i"); fill.style.width = (r.probability * 100) + "%";
      const mark = el("b", "th"); mark.style.left = "calc(" + (th * 100) + "% - 1px)";
      bar.append(fill, mark);
      line.appendChild(bar);
      line.appendChild(el("span", "prob-num", "근거 확률 " + r.probability.toFixed(3)));
      line.appendChild(el("span", "verdict " + (rrPasses(r, th) ? "pass" : "fail"),
        rrPasses(r, th) ? "✓ 근거" : "기준 미달"));
    } else {
      const v = el("span", "verdict err", "⚠ " + (RR.status_labels[r.status] || r.status));
      v.title = r.error || "";
      line.appendChild(v);
      line.appendChild(el("span", "hint", "판정 실패 — 확률 없이 맨 뒤에 두고 근거로 쓰지 않습니다"));
    }
    card.insertBefore(line, card.firstChild);
    card.classList.toggle("below", !rrPasses(r, th));
    right.appendChild(card);
  });
  $("#rr-grid").classList.remove("hidden");

  // 기준값이나 K를 바꾸면 이미 만든 답변과 근거가 달라진다
  const stale = RR_ANSWER_TH !== null && (RR_ANSWER_TH !== th || RR_ANSWER_K !== k);
  $("#btn-rr-answer").classList.toggle("hidden", !stale && RR_ANSWER_TH !== null);
  $("#rr-answers").classList.toggle("stale", stale);
}

// 같은 청크를 양쪽에서 함께 강조한다
function rrHover(ev, on) {
  const item = ev.target.closest("[data-key]");
  if (!item) return;
  $$("#rr-grid [data-key]").forEach((n) => n.classList.toggle("hot", on && n.dataset.key === item.dataset.key));
}
["#rr-before-list", "#rr-after-list"].forEach((id) => {
  $(id).addEventListener("mouseover", (ev) => rrHover(ev, true));
  $(id).addEventListener("mouseleave", (ev) => $$("#rr-grid .hot").forEach((n) => n.classList.remove("hot")));
});

function answerBlock(title, sub, a) {
  const box = el("div", "answer" + (a.no_evidence ? " none" : a.error ? " none" : ""));
  const head = el("div", "head");
  head.appendChild(el("strong", null, title));
  head.appendChild(el("span", null, sub));
  if (a.used && a.used.length) head.appendChild(el("span", null, "근거 #" + a.used.map((u) => u.chunk_index).join(", #")));
  if (a.latency !== undefined) head.appendChild(el("span", null, a.latency + "초"));
  box.appendChild(head);
  box.appendChild(el("div", "text", a.error ? "답변 생성 실패 — " + a.error
    : a.no_evidence ? "⚠ 관련 근거 없음 — " + a.text : a.text));
  return box;
}

function showRerankAnswers(ans, th, k) {
  RR_ANSWER_TH = th; RR_ANSWER_K = k;
  const box = $("#rr-answers");
  box.innerHTML = "";
  box.appendChild(answerBlock("재정렬 전", "벡터 상위 " + k + "개", ans.before));
  box.appendChild(answerBlock("재정렬 후", "기준값 " + th.toFixed(2) + " 이상 상위 " + k + "개", ans.after));
  box.classList.remove("hidden");
  $("#rr-answers-label").classList.remove("hidden");
  renderRerank();
}

function syncThreshold(src) {
  const v = src.value;
  $("#rr-th").value = v; $("#rr-th-num").value = v;
  renderRerank();
}
$("#rr-th").oninput = () => syncThreshold($("#rr-th"));
$("#rr-th-num").oninput = () => syncThreshold($("#rr-th-num"));
$("#rr-k").oninput = () => renderRerank();

$("#btn-rerank").onclick = async () => {
  const query = $("#rr-query").value.trim();
  if (!query) return msg("#rr-msg", "질문을 입력하세요", "err");
  const candidates = Number($("#rr-n").value) || 20, k = Number($("#rr-k").value) || 5;
  const wantAnswer = $("#rr-answer").checked, threshold = rrThreshold();
  clearRerank();
  $("#btn-rerank").disabled = true;
  msg("#rr-msg", "후보 " + candidates + "개를 판정하는 중… (Decisions API " + candidates + "회 호출"
    + (wantAnswer ? ", 답변 2개 생성" : "") + ")");
  try {
    const d = await api("/api/rerank", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query, candidates, k, threshold, answer: wantAnswer }),
    });
    RR = d;
    renderRerank();
    if (d.answers) showRerankAnswers(d.answers, d.threshold, d.k);
    msg("#rr-msg", "후보 " + d.candidates + "개 판정 완료 · " + d.latency + "초"
      + (d.failed ? " · 판정 실패 " + d.failed + "건" : ""), d.failed ? "err" : "ok");
  } catch (e) { msg("#rr-msg", e.message, "err"); }
  finally { $("#btn-rerank").disabled = false; }
};
$("#rr-query").addEventListener("keydown", (e) => { if (e.key === "Enter") $("#btn-rerank").click(); });

$("#btn-rr-answer").onclick = async () => {
  if (!RR) return;
  const threshold = rrThreshold(), k = Number($("#rr-k").value) || 5;
  $("#btn-rr-answer").disabled = true;
  msg("#rr-msg", "같은 후보로 답변을 다시 만드는 중…");
  try {
    const d = await api("/api/rerank/answer", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ rerank_id: RR.rerank_id, threshold, k }),
    });
    showRerankAnswers(d.answers, d.threshold, d.k);
    msg("#rr-msg", "기준값 " + d.threshold.toFixed(2) + "로 답변을 다시 만들었습니다", "ok");
  } catch (e) { msg("#rr-msg", e.message, "err"); }
  finally { $("#btn-rr-answer").disabled = false; }
};
