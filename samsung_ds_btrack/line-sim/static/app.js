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
