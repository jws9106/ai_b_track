'use strict';
const $ = (id) => document.getElementById(id);

/* ───────── 공통 ───────── */
async function api(method, url, body) {
  const opt = { method, headers: {} };
  if (body !== undefined) { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
  const r = await fetch(url, opt);
  let json = null;
  try { json = await r.json(); } catch (e) { /* 본문 없음 */ }
  return { status: r.status, ok: r.ok, json };
}
function el(tag, props = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === 'class') n.className = v; else if (k === 'text') n.textContent = v;
    else if (k.startsWith('on')) n.addEventListener(k.slice(2), v); else n.setAttribute(k, v);
  }
  for (const kid of kids) if (kid != null) n.append(kid);
  return n;
}
const pretty = (o) => JSON.stringify(o, null, 2);

/* ───────── 탭 ───────── */
// 탭 버튼의 data-tab 값과 같은 id("pane-" + 값)의 영역만 보여 준다.
document.querySelectorAll('.tab').forEach((b) => b.addEventListener('click', () => {
  document.querySelectorAll('.tab').forEach((x) => x.classList.toggle('on', x === b));
  document.querySelectorAll('section[id^="pane-"]').forEach((p) => { p.hidden = p.id !== 'pane-' + b.dataset.tab; });
}));

/* ───────── 생산라인 탭 ───────── */
async function refreshLine() {
  try {
    const r = await api('GET', '/api/events?since=0');
    if (!r.ok) throw Error('서버 응답 오류');
    const d = r.json;
    $('status').textContent = `${d.sim_seconds} / 180초 · ${d.released_count} / 13개 공개 · ${d.complete ? '완료' : d.playing ? '재생 중' : '대기'}`;
    $('bar').style.width = d.sim_seconds / 180 * 100 + '%';
    const body = $('events'); body.replaceChildren();
    for (const e of d.events) {
      const tr = el('tr');
      for (const v of [e.seq, e.t + '초', e.equipment, e.message]) tr.append(el('td', { text: v }));
      body.append(tr);
    }
  } catch (e) { $('error').textContent = e.message; }
}
document.querySelectorAll('[data-ctl]').forEach((b) => b.addEventListener('click', async () => {
  const action = b.dataset.ctl;
  const r = await api('POST', '/api/' + action, action === 'advance' ? { to: 180 } : {});
  $('error').textContent = r.ok ? '' : (r.json && r.json.error) || '요청 실패';
  refreshLine();
}));
refreshLine(); setInterval(refreshLine, 1000);


/* ───────── 감시 탭 (2단계: 서버 감시 + Decisions 판정) ───────── */
// 감시 시작 → POST /api/watch/start (서버가 처음부터 재생). 2초마다 새 이벤트를 가져와 표에 한 줄씩 추가하고,
// 한 번에 하나씩 POST /api/watch/decide로 판정을 요청한다. 감시 종료(180초·중지·재생 변경·새 감시)는 서버가 정한다.
const WATCH_POLL_MS = 2000;
const STOP_REASON = { time_limit: '180초 경과', user_stop: '사용자 중지', run_changed: '재생이 바뀜', restarted: '새 감시 시작' };
const DEC_STATUS = { ok: '완료', http_error: 'HTTP 오류', network_error: '네트워크 오류', refusal: '거부',
  format_error: '응답 형식 오류', no_key: 'API 키 없음', skipped: '미호출(감시 종료 후)' };
const watch = {
  info: null,          // 서버의 감시 객체
  syncedAt: 0,         // info를 받은 시각(경과 시간 보간용)
  lastSeq: 0,
  rows: new Map(),     // seq → {event, request, response, tr, phase: queued|deciding|done, record, error}
  queue: [],
  deciding: false,
  timer: null,
  selected: null,
};

function copyButton(getText) {
  const b = el('button', { class: 'small secondary copy', text: '복사' });
  b.addEventListener('click', () => copyText(b, getText()));
  return b;
}
async function copyText(btn, text) {
  try { await navigator.clipboard.writeText(text); btn.textContent = '복사됨'; }
  catch (e) { btn.textContent = '복사 실패'; }
  setTimeout(() => { btn.textContent = '복사'; }, 1200);
}
document.querySelectorAll('[data-copy]').forEach((b) =>
  b.addEventListener('click', () => copyText(b, $(b.dataset.copy).textContent)));

function threshold() {
  const v = $('threshold').value.trim();
  const t = Number(v);
  return v !== '' && Number.isFinite(t) && t >= 0 && t <= 1 ? t : null;
}
function setWatchInfo(info) {
  if (!info || (watch.info && info.watch_id !== watch.info.watch_id)) return;
  const wasActive = watch.info && watch.info.active;
  watch.info = info;
  watch.syncedAt = performance.now();
  renderWatchState();
  if (wasActive && !info.active) for (const seq of watch.rows.keys()) renderRow(seq);   // [조사] 버튼 감추기
}
function watchElapsed() {
  const w = watch.info;
  if (!w) return 0;
  return w.active ? Math.min(w.limit, w.elapsed + (performance.now() - watch.syncedAt) / 1000) : w.elapsed;
}
function renderWatchState() {
  const w = watch.info;
  const pill = $('watch-state');
  pill.className = 'pill' + (!w ? '' : w.active ? ' run' : ' stop');
  pill.textContent = !w ? '대기' : w.active ? '감시 중' : `중지 · ${STOP_REASON[w.stop_reason] || w.stop_reason || ''}`;
  $('watch-elapsed').textContent = `경과 ${Math.floor(watchElapsed())}초 / ${w ? w.limit : 180}초`;
  $('watch-stop').disabled = !(w && w.active);
}

function statusText(row) {
  if (row.phase === 'queued') return '대기';
  if (row.phase === 'deciding') return '판정 중';
  if (row.error) return '요청 실패';
  return DEC_STATUS[row.record.status] || row.record.status;
}
function isTarget(row, th) {
  return th !== null && row.record && row.record.status === 'ok' && row.record.probability >= th;
}
function renderRow(seq) {
  const row = watch.rows.get(seq);
  const th = threshold();
  const prob = row.record && row.record.status === 'ok' ? String(row.record.probability) : '-';
  const status = el('td', { text: statusText(row) });
  const bad = row.error || (row.record && !['ok', 'skipped'].includes(row.record.status));
  if (bad) status.replaceChildren(el('span', { class: 'badge bad', text: statusText(row) }));
  else if (isTarget(row, th)) {
    status.append(' ', el('span', { class: 'badge t', text: '조사 대상' }));
    if (!row.inv && !row.invPending && watch.info && watch.info.active) {
      status.append(' ', el('button', { class: 'small', text: '조사',
        onclick: (ev) => { ev.stopPropagation(); requestInvestigation(seq); } }));
    }
  }
  row.tr.replaceChildren(...[row.event.seq, row.event.equipment, row.event.message, prob].map((v) => el('td', { text: v })), status);
  row.tr.classList.toggle('target', isTarget(row, th));
  if (watch.selected === seq) renderDetail(false);
}
$('threshold').addEventListener('input', () => {
  $('watch-error').textContent = threshold() === null ? '조사 기준값은 0~1 사이 숫자입니다.' : '';
  for (const seq of watch.rows.keys()) renderRow(seq);
});

function addWatchRow(event, request, response) {
  if (watch.rows.has(event.seq)) return;          // 같은 seq는 한 번만
  const tr = el('tr', { class: 'click', 'data-seq': event.seq, onclick: () => selectRow(event.seq) });
  watch.rows.set(event.seq, { event, request, response, tr, phase: 'queued', record: null, error: null,
    inv: null, invPending: false, invTr: null });
  $('watch-events').append(tr);
  $('watch-empty').hidden = true;
  renderRow(event.seq);
  watch.queue.push(event.seq);
  pumpDecide();
}

function decisionInput(row) {
  if (row.record && row.record.input) return row.record.input;
  return '다음은 교육용 합성 생산라인 이벤트이다. 실제 공정 데이터가 아니다.\n이벤트(JSON):\n' + pretty(row.event);
}
function selectRow(seq) {
  watch.selected = seq;
  document.querySelectorAll('#watch-events tr').forEach((tr) => tr.classList.toggle('sel', Number(tr.dataset.seq) === seq));
  renderDetail(true);
}
function renderDetail(fillTest) {
  const row = watch.rows.get(watch.selected);
  if (!row) return;
  $('watch-detail').hidden = false;
  $('watch-detail-title').textContent = `seq ${row.event.seq} 상세`;
  $('watch-method').textContent = row.request.method;
  $('watch-url').textContent = row.request.url;
  $('watch-json').textContent = pretty(row.response);
  const rec = row.record;
  const api = rec && rec.decisions_api;
  $('dec-summary').textContent = row.error ? `요청 실패: ${row.error}`
    : !rec ? `${statusText(row)} · 아직 판정 기록이 없습니다.`
    : `상태 ${statusText(row)} · 확률 ${rec.status === 'ok' ? rec.probability : '-'} · ${rec.elapsed}초` + (rec.error ? ` · ${rec.error}` : '');
  $('dec-req').textContent = api ? pretty(api.request) : '(호출하지 않음)';
  $('dec-res').textContent = api && api.response ? pretty(api.response) : '(응답 없음)';
  if (fillTest) { $('test-input').value = decisionInput(row); $('test-error').textContent = ''; }
}

async function pumpDecide() {
  if (watch.deciding || !watch.queue.length || !watch.info) return;
  const wid = watch.info.watch_id;
  const seq = watch.queue.shift();
  const row = watch.rows.get(seq);
  watch.deciding = true;
  row.phase = 'deciding'; renderRow(seq);
  let r;
  try { r = await api('POST', '/api/watch/decide', { watch_id: wid, seq }); }
  catch (e) { r = { ok: false, json: { error: e.message } }; }
  watch.deciding = false;
  if (!watch.info || watch.info.watch_id !== wid) return pumpDecide();   // 그 사이 새 감시가 시작됨
  row.phase = 'done';
  if (r.ok) { row.record = r.json.record; setWatchInfo(r.json.watch); }
  else row.error = (r.json && r.json.error) || '요청 실패';
  renderRow(seq);
  if (isTarget(row, threshold())) requestInvestigation(seq);   // 판정 완료 + 기준값 이상 → 자동 조사(같은 seq는 한 번)
  pumpDecide();
}

/* 조사 Agent: POST /api/watch/investigate. 결과는 행 바로 아래 펼침 영역에 보여 준다. */
const INV_TITLE = { running: '조사 중…', done: '조사 결과', cancelled: '조사 중단', error: '조사 오류' };

async function requestInvestigation(seq) {
  const row = watch.rows.get(seq);
  const th = threshold();
  if (!row || row.inv || row.invPending || th === null || !watch.info) return;
  const wid = watch.info.watch_id;
  row.invPending = true;
  row.inv = { seq, status: 'running', tools: [], steps: 0, elapsed: 0, evidence: { event_seqs: [], maintenance_ids: [] } };
  renderRow(seq); renderInv(row);
  let r;
  try { r = await api('POST', '/api/watch/investigate', { watch_id: wid, seq, threshold: th }); }
  catch (e) { r = { ok: false, json: { error: e.message } }; }
  if (!watch.info || watch.info.watch_id !== wid) return;   // 그 사이 새 감시가 시작됨
  row.invPending = false;
  if (r.ok) { row.inv = r.json.record; setWatchInfo(r.json.watch); }
  else {                                                   // 서버가 조사 기록을 만들지 않은 경우(400·409 등)
    row.inv = null;
    if (row.invTr) { row.invTr.remove(); row.invTr = null; }
    $('watch-error').textContent = `seq ${seq} 조사 요청 실패: ${(r.json && r.json.error) || r.status}`;
  }
  renderRow(seq); if (row.inv) renderInv(row);
}

function renderInv(row) {
  const rec = row.inv;
  if (!row.invTr) {
    row.invTr = el('tr', { class: 'inv-row' });
    row.tr.after(row.invTr);
  }
  const ev = rec.evidence || { event_seqs: [], maintenance_ids: [] };
  const list = (a) => (a && a.length ? a.join(', ') : '없음');
  const body = [];
  if (rec.answer) body.push(el('p', { class: 'ans', text: rec.answer }));
  if (rec.detail) body.push(el('p', { class: rec.status === 'done' ? 'muted' : 'err', text: rec.detail }));
  body.push(el('p', { text: `조회한 근거 · 이벤트 seq: ${list(ev.event_seqs)} · 정비 기록 ID: ${list(ev.maintenance_ids)}` }));
  body.push(el('p', { class: 'muted', text: `호출한 도구 ${(rec.tools || []).length}건 · 모델 호출 ${rec.steps || 0}회 · ${rec.elapsed || 0}초` }));
  const ul = el('ul');
  for (const t of rec.tools || []) {
    ul.append(el('li', {}, el('b', { text: t.name }), ` → ${t.summary}`, ' ',
      el('code', { text: JSON.stringify(t.args) })));
  }
  if ((rec.tools || []).length) body.push(ul);
  const prev = row.invTr.querySelector('details');
  const details = el('details', { class: 'inv' },
    el('summary', { text: `seq ${rec.seq} · ${INV_TITLE[rec.status] || rec.status}` }), ...body);
  details.open = prev ? prev.open : true;                  // 사용자가 접어 둔 상태는 유지
  row.invTr.replaceChildren(el('td', { colspan: '5' }, details));
}

async function pollWatch() {
  const w = watch.info;
  if (!w) return;
  const url = `/api/events?since=${watch.lastSeq}&run_id=${encodeURIComponent(w.run_id)}`;
  try {
    const r = await api('GET', url);
    if (!watch.info || watch.info.watch_id !== w.watch_id) return;   // 그 사이 새 감시가 시작됨
    if (r.ok) {
      $('watch-error').textContent = '';
      for (const e of r.json.events) {
        addWatchRow(e, { method: 'GET', url }, r.json);
        watch.lastSeq = Math.max(watch.lastSeq, e.seq);
      }
    } else if (r.status !== 409) throw Error((r.json && r.json.error) || `서버 응답 오류 (${r.status})`);
    const s = await api('GET', '/api/watch/state');
    if (s.ok && s.json.watch) {
      setWatchInfo(s.json.watch);
      if (s.json.watch.watch_id === w.watch_id) {               // 진행 중인 조사의 중간 경과를 반영
        for (const [k, rec] of Object.entries(s.json.investigations || {})) {
          const row = watch.rows.get(Number(k));
          if (row && (!row.inv || row.inv.status === 'running')) { row.inv = rec; renderInv(row); }
        }
      }
    }
  } catch (e) {
    $('watch-error').textContent = e.message;       // 다음 주기에 다시 가져온다
  }
  if (!watch.info || watch.info.watch_id !== w.watch_id) return;
  if (watch.info.active) watch.timer = setTimeout(pollWatch, WATCH_POLL_MS);
}

$('watch-start').addEventListener('click', async () => {
  $('watch-start').disabled = true;
  $('watch-error').textContent = '';
  const r = await api('POST', '/api/watch/start', {});
  $('watch-start').disabled = false;
  if (!r.ok) { $('watch-error').textContent = (r.json && r.json.error) || '감시를 시작하지 못했습니다.'; return; }
  clearTimeout(watch.timer);
  Object.assign(watch, { info: null, lastSeq: 0, rows: new Map(), queue: [], selected: null });
  setWatchInfo(r.json.watch);
  $('watch-events').replaceChildren();
  $('watch-empty').hidden = false;
  $('watch-detail').hidden = true;
  refreshLine();
  pollWatch();
});

$('watch-stop').addEventListener('click', async () => {
  if (!watch.info) return;
  const r = await api('POST', '/api/watch/stop', { watch_id: watch.info.watch_id });
  if (r.ok) { setWatchInfo(r.json.watch); clearTimeout(watch.timer); }
  else $('watch-error').textContent = (r.json && r.json.error) || '감시를 멈추지 못했습니다.';
});

$('test-run').addEventListener('click', async () => {
  const input = $('test-input').value;
  const b = $('test-run');
  b.disabled = true; $('test-error').textContent = '호출 중…';
  const r = await api('POST', '/api/decisions/test', { input });
  b.disabled = false;
  if (!r.ok) { $('test-error').textContent = (r.json && r.json.error) || '요청 실패'; return; }
  $('test-error').textContent = '';
  const rec = r.json.record;
  const api_ = rec.decisions_api;
  const req = pretty(api_.request), res = api_.response ? pretty(api_.response) : '(응답 없음)';
  $('test-results').prepend(el('div', { class: 'card' },
    el('p', { text: `${new Date().toLocaleTimeString()} · 상태 ${DEC_STATUS[rec.status] || rec.status} · 확률 ${rec.status === 'ok' ? rec.probability : '-'} · ${rec.elapsed}초` + (rec.error ? ` · ${rec.error}` : '') }),
    el('div', { class: 'grid2' },
      el('div', {}, copyButton(() => req), el('p', { class: 'muted', text: 'Request' }), el('pre', { text: req })),
      el('div', {}, copyButton(() => res), el('p', { class: 'muted', text: 'Response' }), el('pre', { text: res })))));
});

(async () => {
  const r = await api('GET', '/api/config');
  if (!r.ok) return;
  $('watch-key').hidden = r.json.has_key;
  $('watch-model').textContent = `판정 모델 ${r.json.decisions_model} · 기본 조사 기준값 ${r.json.default_threshold}`;
  $('threshold').value = r.json.default_threshold;
})();
setInterval(renderWatchState, 500);
renderWatchState();
