/*
 * The review window's page.  meta_model/review_app.py does the work; this
 * asks it what changed (long polls: each request waits on the server until
 * there is something new) and draws it.
 *
 *   Review   Needs you / Corrections / Applied / Edit a dataset, and Save
 *   Report   the review page of a project: verdict, action list, checks
 *
 * "Edit a dataset" is the workbook in the window: a cell changed or a row
 * deleted there is your edit, exactly as one made in Excel -- it wins over
 * the answers kept in the review and the pipeline's own corrections
 * (meta_model/your_edits.py).
 */
(function () {
  'use strict';

  const TOKEN = new URLSearchParams(location.search).get('t') || '';

  // ── small helpers ─────────────────────────────────────────────────────
  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    if (attrs) for (const [k, v] of Object.entries(attrs)) {
      if (v == null || v === false) continue;
      if (k === 'class') el.className = v;
      else if (k === 'text') el.textContent = v;
      else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
      else if (k === 'value') el.value = v;
      else if (k === 'checked') el.checked = !!v;
      else el.setAttribute(k, v === true ? '' : v);
    }
    add(el, kids);
    return el;
  }
  function add(el, kid) {
    if (kid == null || kid === false) return;
    if (Array.isArray(kid)) { kid.forEach(k => add(el, k)); return; }
    el.appendChild(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  const $ = (sel, el = document) => el.querySelector(sel);
  const str = v => (v == null ? '' : String(v));
  const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const enc = encodeURIComponent;
  const store = {
    get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* private window */ } }
  };
  function fmtWhen(sec) {
    if (!sec) return '';
    const d = new Date(sec * 1000), now = new Date();
    const time = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    if (d.toDateString() === now.toDateString()) return 'today ' + time;
    return d.toLocaleDateString([], { day: 'numeric', month: 'short', year: d.getFullYear() === now.getFullYear() ? undefined : 'numeric' }) + ' ' + time;
  }
  function toast(text, kind) {
    const t = h('div', { class: 'toast' + (kind ? ' ' + kind : '') }, text);
    $('#toasts').appendChild(t);
    setTimeout(() => t.remove(), kind === 'bad' ? 7000 : 3500);
  }

  async function api(path, body) {
    const init = { method: body === undefined ? 'GET' : 'POST', headers: { 'X-Token': TOKEN } };
    if (body !== undefined) { init.body = JSON.stringify(body); init.headers['Content-Type'] = 'application/json'; }
    const res = await fetch(path, init);
    let data = null;
    try { data = await res.json(); } catch (e) { /* no body */ }
    if (!res.ok) {
      const err = new Error((data && data.error) || res.statusText || 'Request failed');
      err.status = res.status;
      throw err;
    }
    return data || {};
  }
  async function act(fn, okText) {
    try { const r = await fn(); if (okText) toast(okText); return r; }
    catch (e) { toast(e.message, 'bad'); return null; }
  }

  function pill(text, tone) { return h('span', { class: 'pill tone-' + (tone || 'neutral') }, text); }
  const SEV_TONE = { Critical: 'critical', Decision: 'decision', Medium: 'medium', High: 'high', Verify: 'verify' };

  // ── word diff (as on the review page) ─────────────────────────────────
  const TOKEN_RE = /\s+|[0-9A-Za-zÀ-ɏ_]+|[^\s0-9A-Za-zÀ-ɏ_]/g;
  function diff(a, b) {
    const A = str(a).match(TOKEN_RE) || [], B = str(b).match(TOKEN_RE) || [], ops = [];
    let p = 0;
    while (p < A.length && p < B.length && A[p] === B[p]) p++;
    let s = 0;
    while (s < A.length - p && s < B.length - p && A[A.length - 1 - s] === B[B.length - 1 - s]) s++;
    const a1 = A.slice(p, A.length - s), b1 = B.slice(p, B.length - s);
    if (p) ops.push(['=', A.slice(0, p).join('')]);
    const n = a1.length, m = b1.length;
    if (n * m > 360000) {
      if (n) ops.push(['-', a1.join('')]);
      if (m) ops.push(['+', b1.join('')]);
    } else if (n || m) {
      const w = m + 1, L = new Uint32Array((n + 1) * w);
      for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--)
        L[i * w + j] = a1[i] === b1[j] ? L[(i + 1) * w + j + 1] + 1 : Math.max(L[(i + 1) * w + j], L[i * w + j + 1]);
      let x = 0, y = 0;
      while (x < n && y < m) {
        if (a1[x] === b1[y]) { ops.push(['=', a1[x]]); x++; y++; }
        else if (L[(x + 1) * w + y] >= L[x * w + y + 1]) { ops.push(['-', a1[x]]); x++; }
        else { ops.push(['+', b1[y]]); y++; }
      }
      while (x < n) ops.push(['-', a1[x++]]);
      while (y < m) ops.push(['+', b1[y++]]);
    }
    if (s) ops.push(['=', A.slice(A.length - s).join('')]);
    const out = [];
    let run = null;
    const same = t => { if (out.length && out[out.length - 1][0] === '=') out[out.length - 1][1] += t; else out.push(['=', t]); };
    const flush = () => {
      if (!run) return;
      if (!run.d.trim() && !run.a.trim()) same(run.a);
      else if (!run.d.trim()) out.push(['+', run.a]);
      else if (!run.a.trim()) { out.push(['-', run.d]); if (run.a) same(run.a); }
      else { out.push(['-', run.d]); out.push(['+', run.a]); }
      run = null;
    };
    ops.forEach((op, k) => {
      if (op[0] === '=') {
        if (run && /^\s+$/.test(op[1]) && k + 1 < ops.length && ops[k + 1][0] !== '=') { run.d += op[1]; run.a += op[1]; return; }
        flush(); same(op[1]);
      } else {
        run = run || { d: '', a: '' };
        if (op[0] === '-') run.d += op[1]; else run.a += op[1];
      }
    });
    flush();
    return out;
  }
  function diffView(before, after) {
    const box = h('div', { class: 'diff' });
    if (str(before) === str(after)) { add(box, after); add(box, h('span', { class: 'muted' }, '  (unchanged)')); return box; }
    if (!str(before)) { add(box, h('ins', null, after)); return box; }
    if (!str(after)) { add(box, h('del', null, before)); return box; }
    const ops = diff(before, after);
    ops.forEach(op => add(box, op[0] === '=' ? op[1] : h(op[0] === '+' ? 'ins' : 'del', null, op[1])));
    if (ops.every(op => op[0] === '=')) add(box, h('span', { class: 'muted' }, '  (only the spacing changed)'));
    return box;
  }
  const PROPOSED = ['Current version', 'Proposed correction'];
  const WRITTEN = ['Before', 'After (written)'];
  function sideBySide(before, after, caps) {
    caps = caps || PROPOSED;
    const left = h('div', { class: 'was' }, h('span', { class: 'cap' }, caps[0])), right = h('div', { class: 'now-is' }, h('span', { class: 'cap' }, caps[1]));
    diff(before, after).forEach(op => {
      if (op[0] !== '+') add(left, op[0] === '=' ? op[1] : h('del', null, op[1]));
      if (op[0] !== '-') add(right, op[0] === '=' ? op[1] : h('ins', null, op[1]));
    });
    if (!str(before)) add(left, h('span', { class: 'muted' }, '(empty)'));
    if (!str(after)) add(right, h('span', { class: 'muted' }, '(empty)'));
    return h('div', { class: 'sbs' }, left, right);
  }
  function changeBody(before, after, caps) {
    const wrap = h('div');
    let sbs = store.get('review-sbs') !== '0';       // side by side unless you chose inline
    const draw = () => {
      wrap.replaceChildren(sbs ? sideBySide(before, after, caps) : h('div', null,
          h('div', { class: 'legend' }, h('del', null, 'removed from the ' + (caps || PROPOSED)[0].toLowerCase()), ' ',
            h('ins', null, 'added by the ' + (caps || PROPOSED)[1].toLowerCase().replace(' (written)', ''))),
          diffView(before, after)),
        h('div', { style: 'margin-top:4px' }, h('button', {
          class: 'linkish', type: 'button',
          onclick: () => { sbs = !sbs; store.set('review-sbs', sbs ? '1' : '0'); draw(); }
        }, sbs ? 'Inline' : 'Side by side')));
    };
    draw();
    return wrap;
  }

  // ── state ─────────────────────────────────────────────────────────────
  const S = {
    boot: null, view: 'review', connected: true, log: [], logNext: 0, busyReason: '',
    rv: null, rvV: -1, rvTab: 'needs', selNeed: '', selCorr: '', drafts: {},
    needQ: '', needField: '', corrQ: '', corrField: '', appQ: '', appShown: 80,
    corrCase: '', appCase: '', folded: {},
    rvProjects: [], pickerOpen: false, pickerQ: '', lastNotice: 0, lastError: '',
    reportProject: '',
    // "Edit a dataset": the one open, what it holds, and your edits not yet saved
    // (cell id -> value; row id -> true for a row deleted), kept per dataset
    ed: { path: '', view: null, loading: false, q: '', drafts: {}, dels: {}, props: false }
  };

  function show(view) {
    S.view = view;
    // the view in the address, so a reload comes back to it
    try { history.replaceState(null, '', location.pathname + location.search + '#' + view); } catch (e) { /* ignore */ }
    document.querySelectorAll('.view').forEach(v => { v.hidden = v.id !== 'view-' + view; });
    document.querySelectorAll('#tabs button').forEach(b => b.classList.toggle('on', b.dataset.view === view));
    if (view === 'review') { loadReviewProjects(); renderReview(true); }
    if (view === 'report') renderReport();
  }
  document.querySelectorAll('#tabs button').forEach(b => b.addEventListener('click', () => show(b.dataset.view)));

  // ═══ Review ═══════════════════════════════════════════════════════════
  async function loadReviewProjects() {
    const r = await act(() => api('/api/review/projects'));
    if (r) {
      S.rvProjects = r.projects || [];
      if (S.view === 'review') { if (S.rv) renderTop(true); else renderReview(true); }
    }
  }
  function needsOpen(rv) { return rv ? rv.groups.filter(g => !g.answer).length : 0; }

  function onReview(prev, rv) {
    const badge = $('#review-count');
    const open = needsOpen(rv);
    badge.hidden = !open;
    badge.textContent = open;
    // after a scan, the tab worth showing -- unless you are editing a dataset,
    // which is read again (what the scan wrote) when nothing of yours is unsaved
    if (prev && prev.busy && !rv.busy && rv.tab && S.rvTab !== 'edit') S.rvTab = rv.tab;
    if (prev && prev.busy && !rv.busy && S.rvTab === 'edit' && S.ed.path && !edPending(S.ed.path)) openDataset(S.ed.path, true);
    if (rv.notice && rv.notice.id !== S.lastNotice) {
      S.lastNotice = rv.notice.id;
      toast(rv.notice.text + '\nLogged in the Changes Applied sheet of the review workbook.', 'good');
    }
    if (rv.error && rv.error !== S.lastError) {
      S.lastError = rv.error;
      modal('Something went wrong', h('pre', { style: 'white-space:pre-wrap;font:12px var(--mono);max-height:50vh;overflow:auto;background:var(--sunken);padding:10px;border-radius:8px' }, rv.error), [['Close', null]]);
    }
    if (S.view === 'review') renderReview(false);
    setSub();
  }

  function renderReview(full) {
    const view = $('#view-review');
    const rv = S.rv;
    if (!rv) {
      const pick = h('select', { 'aria-label': 'Project', onchange: e => { if (e.target.value) act(() => api('/api/review/project', { project: e.target.value })); } },
        h('option', { value: '' }, 'Choose a project...'), S.rvProjects.map(p => h('option', { value: p }, p)));
      view.replaceChildren(h('div', { class: 'empty-state' }, h('h2', null, 'The review'),
        h('p', null, 'Choose a project and scan it: the mechanical corrections are written for you, and what needs a decision is listed.'),
        h('div', { style: 'display:flex;gap:8px;justify-content:center;margin-top:12px' }, pick)));
      return;
    }
    if (full || !$('#rv-root')) {
      view.replaceChildren(h('div', { id: 'rv-root', style: 'display:contents' },
        h('div', { class: 'rv-top', id: 'rv-top' }),
        h('div', { class: 'rv-tabs', id: 'rv-tabs' }),
        h('div', { class: 'md', id: 'rv-md' },
          h('nav', { class: 'md-nav', id: 'rv-nav', 'aria-label': 'Cases', hidden: true }),
          h('div', { class: 'md-list' }, h('div', { class: 'md-tools', id: 'rv-tools' }), h('div', { class: 'md-items', id: 'rv-items' })),
          h('div', { class: 'md-detail', id: 'rv-detail' })),
        h('div', { class: 'savebar', id: 'rv-save' })));
      $('#rv-top').__sig = $('#rv-tools').__sig = $('#rv-detail').__sig = null;
    }
    renderTop(full);
    renderTabs();
    renderTools();
    renderItems();
    renderDetail();
    renderSave();
  }

  function projectSelect() {
    const rv = S.rv;
    const sel = h('select', { 'aria-label': 'Project', onchange: e => act(() => api('/api/review/project', { project: e.target.value })) },
      (S.rvProjects.length ? S.rvProjects : ['(all projects)']).map(p => h('option', { value: p }, p)));
    sel.value = rv ? rv.project : '(all projects)';
    return sel;
  }

  function renderTop(force) {
    const el = $('#rv-top');
    if (!el || !S.rv) return;
    const rv = S.rv;
    const total = rv.entries.length, chosen = rv.entries.filter(e => e.selected).length;
    const sig = JSON.stringify([rv.project, total, chosen, rv.busy, rv.status, rv.writing_review, S.rvProjects.length, S.pickerOpen, rv.review_projects]);
    if (!force && el.__sig === sig) return;
    el.__sig = sig;
    const picker = h('div', { class: 'picker' },
      h('button', { class: 'btn', type: 'button', onclick: () => { S.pickerOpen = !S.pickerOpen; renderTop(true); } },
        `Datasets: ${chosen === total ? 'all ' + total : chosen + ' of ' + total}`, h('span', { class: 'faint' }, ' ▾')),
      S.pickerOpen ? datasetPopover() : null);
    el.replaceChildren(
      projectSelect(), picker,
      h('button', { class: 'btn primary', type: 'button', disabled: !!rv.busy || !total, onclick: () => act(() => api('/api/review/scan', {})) }, rv.scanned ? 'Scan again' : 'Scan'),
      h('div', { class: 'rv-status' }, rv.busy ? h('span', { class: 'spinner' }) : null, h('span', { title: rv.status }, rv.status),
        rv.writing_review ? h('span', { class: 'chip-busy' }, h('span', { class: 'spinner' }), 'Updating the review workbook') : null),
      h('button', { class: 'btn small', type: 'button', onclick: () => openThing('workbook'), title: 'The checklist, the Action_list, everything the model flagged -- in Excel' }, 'Review workbook'),
      h('button', { class: 'btn small', type: 'button', onclick: () => { S.reportProject = (rv.review_projects || [])[0] || ''; show('report'); } }, 'Report'));
  }
  async function openThing(what) {
    const projects = (S.rv && S.rv.review_projects) || [];
    if (!projects.length) { toast('Choose a project first.', 'bad'); return; }
    for (const p of projects) await act(() => api('/api/open', { what, project: p }));
  }
  function datasetPopover() {
    const rv = S.rv;
    const chosen = new Set(rv.entries.filter(e => e.selected).map(e => e.path));
    let timer = null;
    const push = () => { clearTimeout(timer); timer = setTimeout(() => act(() => api('/api/review/select', { paths: [...chosen] })), 250); };
    const list = h('div', { class: 'pop-list' });
    const draw = () => {
      const q = S.pickerQ.trim().toLowerCase();
      list.replaceChildren(...rv.entries.filter(e => !q || e.label.toLowerCase().includes(q)).map(e =>
        h('label', null, h('input', { type: 'checkbox', checked: chosen.has(e.path), onchange: ev => { if (ev.target.checked) chosen.add(e.path); else chosen.delete(e.path); push(); } }), e.label)));
    };
    draw();
    return h('div', { class: 'popover', onclick: e => e.stopPropagation() },
      h('div', { class: 'pop-h' },
        h('input', { type: 'search', placeholder: 'Find a dataset', value: S.pickerQ, oninput: e => { S.pickerQ = e.target.value; draw(); } }),
        h('button', { class: 'btn small', type: 'button', onclick: () => { rv.entries.forEach(e => chosen.add(e.path)); draw(); push(); } }, 'All'),
        h('button', { class: 'btn small', type: 'button', onclick: () => { chosen.clear(); draw(); push(); } }, 'None'),
        h('button', { class: 'btn small primary', type: 'button', onclick: () => { S.pickerOpen = false; renderTop(true); } }, 'Done')),
      list);
  }
  document.addEventListener('click', e => {
    if (S.pickerOpen && !e.target.closest('.picker')) { S.pickerOpen = false; renderTop(true); }
  });

  function renderTabs() {
    const el = $('#rv-tabs');
    if (!el) return;
    const rv = S.rv;
    const tab = (k, t, n) => h('button', { type: 'button', class: S.rvTab === k ? 'on' : '', onclick: () => { S.rvTab = k; renderReview(false); } }, t, h('span', { class: 'n' }, n));
    const k = (...keys) => keys.map(x => h('kbd', null, x));
    const keys = S.rvTab === 'needs' ? [h('span', null, k('↑', '↓'), ' move'), h('span', null, k('1'), '–', k('9'), ' pick'), h('span', null, k('Ctrl'), '+', k('Enter'), ' set'), h('span', null, k('Ctrl'), '+', k('S'), ' save')]
      : S.rvTab === 'corrections' ? [h('span', null, k('↑', '↓'), ' move'), h('span', null, k('Space'), ' tick'), h('span', null, k('Ctrl'), '+', k('S'), ' save')] : [];
    el.replaceChildren(
      tab('needs', 'Needs you', `${needsOpen(rv)} / ${rv.groups.length}`),
      tab('corrections', 'Corrections', `${rv.checked} / ${rv.corrections.length}`),
      tab('applied', 'Applied', rv.applied.length),
      tab('edit', 'Edit a dataset', edPending() || ''),
      h('div', { class: 'keys' }, keys));
  }

  // the rows of the current tab, filtered
  function needItems() {
    const q = S.needQ.trim().toLowerCase();
    return S.rv.groups.filter(g => (!S.needField || g.column === S.needField) &&
      (!q || [g.kind, g.column, g.found, g.answer, ...g.datasets.map(d => d.dataset + ' ' + d.activity)].join('\n').toLowerCase().includes(q)));
  }
  // A case: the same kind of correction in the same field, whichever dataset
  // -- "yield line not in the locked format" with or without "(stated
  // mid-sentence)" or a "; whitespace" besides.  The register's
  // "[automatic, applied; first ..., last ...]" is no part of it.
  function caseIssue(x) {
    const first = str(x.issues).replace(/\s*\[[^\]]*\]\s*$/, '').split(';')[0];
    return first.replace(/\s*\([^)]*\)/g, '').replace(/\s+/g, ' ').trim() || 'other changes';
  }
  // one case for the same correction on any exchange: each row says which
  function caseField(x) { const e = exchangeOf(x.column); return e ? (e.label === 'Exchange' ? 'exchanges' : e.label.toLowerCase()) : x.column; }
  function caseKey(x) { return caseField(x) + '\u241f' + caseIssue(x); }
  function casesOf(list) {
    const cases = new Map();
    list.forEach(x => {
      const key = caseKey(x);
      if (!cases.has(key)) cases.set(key, { key, field: caseField(x), issue: caseIssue(x), items: [] });
      cases.get(key).items.push(x);
    });
    return [...cases.values()].sort((a, b) => b.items.length - a.items.length ||
      a.issue.localeCompare(b.issue) || a.field.localeCompare(b.field));
  }
  // folded unless opened -- or holding the correction being looked at
  function folded(tab, key) {
    const set = S.folded[tab + key];
    if (set != null) return set;
    if (tab === 'corrections') { const c = S.rv.corrections.find(x => x.key === S.selCorr); return !(c && caseKey(c) === key); }
    return S.rv.applied.length > 30;
  }
  function corrBase() {
    const q = S.corrQ.trim().toLowerCase();
    return S.rv.corrections.filter(c => (!S.corrField || c.column === S.corrField) &&
      (!q || [c.dataset, c.project, c.column, c.issues, c.after].join('\n').toLowerCase().includes(q)));
  }
  function corrItems() {           // case by case, the ones needing your yes first in each
    return casesOf(corrBase()).filter(k => !S.corrCase || k.key === S.corrCase)
      .flatMap(k => k.items.slice().sort((a, b) => (b.proposal - a.proposal)));
  }
  function appliedBase() {
    const q = S.appQ.trim().toLowerCase();
    return S.rv.applied.filter(a => !q || [a.dataset, a.project, a.column, a.issues, a.after, a.before].join('\n').toLowerCase().includes(q));
  }
  function appliedItems() {
    return casesOf(appliedBase()).filter(k => !S.appCase || k.key === S.appCase).flatMap(k => k.items);
  }

  // ── the cases, as a layer of the navigation ───────────────────────────
  function renderNav() {
    const el = $('#rv-nav');
    if (!el) return;
    const corr = S.rvTab === 'corrections';
    const base = corr ? corrBase() : S.rvTab === 'applied' ? appliedBase() : [];
    const cases = casesOf(base);
    const chosen = corr ? 'corrCase' : 'appCase';
    if (S.rvTab === 'needs' || !base.length) { el.hidden = true; return; }
    el.hidden = false;
    if (S[chosen] && !cases.some(k => k.key === S[chosen])) S[chosen] = '';
    const pick = key => { S[chosen] = key; if (key) S.folded[S.rvTab + key] = false; S.appShown = 80; renderItems(); };
    const row = (key, issue, field, n, k) => h('div', { class: 'case-nav' + (S[chosen] === key ? ' on' : ''), onclick: () => pick(key), title: field ? `${issue} -- ${field}` : issue },
      corr && k ? caseTick(k) : h('span'),
      h('div', { style: 'min-width:0' }, h('div', { class: 'ci' }, issue), field ? h('div', { class: 'cf' }, field) : null),
      h('span', { class: 'cn' }, corr && k ? `${k.items.filter(c => c.checked).length}/${n}` : n));
    el.replaceChildren(
      h('div', { class: 'nav-h' }, `${plural(cases.length, 'case')}`),
      row('', 'All cases', '', base.length, null),
      ...cases.map(k => row(k.key, k.issue, k.field, k.items.length, k)));
  }
  // tick or untick a whole case at once: ticked when every one of it is
  function caseTick(k) {
    const on = k.items.filter(c => c.checked).length;
    const box = h('input', { type: 'checkbox', checked: on === k.items.length, title: 'Tick or untick every correction of this case',
      onclick: e => {
        e.stopPropagation();
        const value = on !== k.items.length, keys = k.items.map(c => c.key);
        k.items.forEach(c => { c.checked = value; });
        renderItems(); renderSave();
        if (keys.includes($('#rv-detail').__key)) renderDetail(true);
        act(() => api('/api/review/check', { keys, value }));
      } });
    box.indeterminate = on > 0 && on < k.items.length;
    return box;
  }
  function caseHead(tab, k, extra) {
    const open = !folded(tab, k.key);
    return h('div', { class: 'case-h' + (open ? ' open' : ''), onclick: () => { S.folded[tab + k.key] = open; renderItems(); } },
      h('span', { class: 'chev' }, '▶'), extra || h('span'),
      h('div', { style: 'min-width:0' }, h('div', { class: 'ci' }, k.issue), h('div', { class: 'cf' }, k.field)),
      h('span', { class: 'cn' }, tab === 'corrections' ? `${k.items.filter(c => c.checked).length}/${k.items.length}` : k.items.length));
  }

  function renderTools() {
    const el = $('#rv-tools');
    if (!el) return;
    const rv = S.rv;
    const fields = S.rvTab === 'needs' ? [...new Set(rv.groups.map(g => g.column))] : S.rvTab === 'corrections' ? [...new Set(rv.corrections.map(c => c.column))] : [];
    const sig = JSON.stringify([S.rvTab, fields]);
    if (el.__sig === sig) return;
    el.__sig = sig;
    const search = (key, ph) => h('input', { type: 'search', id: 'rv-search', placeholder: ph, value: S[key],
      oninput: e => { S[key] = e.target.value; S.appShown = 80; renderItems(); } });
    const fieldSel = key => {
      const s = h('select', { 'aria-label': 'Field', onchange: e => { S[key] = e.target.value; renderItems(); } },
        h('option', { value: '' }, 'All fields'), fields.sort().map(f => h('option', { value: f }, f)));
      if (!fields.includes(S[key])) S[key] = '';
      s.value = S[key];
      return s;
    };
    if (S.rvTab === 'edit') el.replaceChildren(h('input', { type: 'search', id: 'rv-search', placeholder: 'Find a dataset', value: S.pickerQ,
      oninput: e => { S.pickerQ = e.target.value; renderItems(); } }));
    else if (S.rvTab === 'needs') el.replaceChildren(search('needQ', 'Search issues, values, datasets'), fieldSel('needField'));
    else if (S.rvTab === 'corrections') el.replaceChildren(search('corrQ', 'Search corrections'), fieldSel('corrField'),
      h('button', { class: 'btn small', type: 'button', title: 'Tick every correction shown', onclick: () => tickShown(true) }, 'Tick shown'),
      h('button', { class: 'btn small', type: 'button', title: 'Untick every correction shown', onclick: () => tickShown(false) }, 'Untick shown'));
    else el.replaceChildren(search('appQ', 'Search what was written'));
  }
  function tickShown(value) {
    const keys = corrItems().map(c => c.key);
    S.rv.corrections.forEach(c => { if (keys.includes(c.key)) c.checked = value; });
    renderItems(); renderSave();
    act(() => api('/api/review/check', { keys, value }));
  }

  function renderItems() {
    const el = $('#rv-items');
    if (!el) return;
    const keep = el.scrollTop;
    const rv = S.rv;
    let rows = [];
    if (S.rvTab === 'needs') {
      const items = needItems();
      if (items.length && !items.some(g => g.id === S.selNeed)) S.selNeed = (items.find(g => !g.answer) || items[0]).id;
      rows = items.map(g => h('div', { class: 'item' + (g.id === S.selNeed ? ' on' : ''), 'data-id': g.id, onclick: () => { S.selNeed = g.id; renderItems(); renderDetail(); } },
        pill(g.severity, SEV_TONE[g.severity]),
        h('div', { style: 'min-width:0' }, h('div', { class: 'ttl' }, g.kind),
          exBadge(g.column, g.datasets[0].exchange),
          h('div', { class: 'meta', title: g.column }, (exchangeOf(g.column) ? '' : g.column + ' · ') + (g.datasets.length === 1 ? g.datasets[0].dataset : plural(g.datasets.length, 'dataset'))),
          // the value tells apart two items of the same issue and field
          g.found ? h('div', { class: 'meta', title: g.found }, 'Now: ' + g.found) : null,
          g.answer ? h('div', { class: 'done meta' }, '✓ ' + g.answer) : g.partly ? h('div', { class: 'meta' }, 'answered for some datasets') : null)));
      if (!rows.length) rows = [h('div', { class: 'empty-state' }, rv.groups.length ? 'No item matches.' : (rv.scanned ? h('div', null, h('h2', null, 'Nothing needs you'), 'Every finding was settled automatically.') : 'Scan to see what needs you.'))];
    } else if (S.rvTab === 'corrections') {
      const items = corrItems();
      if (items.length && !items.some(c => c.key === S.selCorr)) S.selCorr = items[0].key;
      const one = c => h('div', { class: 'item in-case' + (c.key === S.selCorr ? ' on' : '') + (c.proposal ? ' proposal' : ''), 'data-id': c.key,
        onclick: () => { S.selCorr = c.key; renderItems(); renderDetail(); } },
        h('input', { type: 'checkbox', checked: c.checked, title: 'Write this correction when saving', onclick: e => { e.stopPropagation(); toggleCorr(c); } }),
        h('div', { style: 'min-width:0' }, h('div', { class: 'ttl', title: c.dataset }, c.dataset + (multiProject() ? ' · ' + c.project : '')),
          exBadge(c.column),
          h('div', { class: 'line' }, c.proposal ? pill('Needs your yes', 'high') : null, c.edited ? pill('Your text', 'decision') : null,
            h('span', { class: 'meta' }, c.issues))));
      rows = casesOf(items).flatMap(k => [caseHead('corrections', k, caseTick(k)),
        ...(folded('corrections', k.key) ? [] : k.items.slice().sort((a, b) => (b.proposal - a.proposal)).map(one))]);
      if (!rows.length) rows = [h('div', { class: 'empty-state' }, rv.corrections.length ? 'No correction matches.' :
        (rv.scanned ? h('div', null, h('h2', null, 'Nothing left to correct'), 'What was written is in Applied.') : 'Scan to see the corrections.'))];
    } else if (S.rvTab === 'edit') {
      const q = S.pickerQ.trim().toLowerCase();
      const shown = rv.entries.filter(e => e.selected && (!q || e.label.toLowerCase().includes(q)));
      if (!S.ed.path && shown.length) openDataset(shown[0].path);
      rows = shown.map(e => {
        const n = edPending(e.path);
        return h('div', { class: 'item' + (e.path === S.ed.path ? ' on' : ''), 'data-id': e.path, onclick: () => openDataset(e.path) },
          h('span', { class: 'ed-dot' + (n ? ' on' : '') }),
          h('div', { style: 'min-width:0' }, h('div', { class: 'ttl', title: e.path }, e.name),
            h('div', { class: 'meta' }, multiProject() ? e.project : 'output/' + e.project),
            n ? h('div', { class: 'meta', style: 'color:var(--high)' }, `${plural(n, 'edit')} not saved`) : null));
      });
      if (!rows.length) rows = [h('div', { class: 'empty-state' }, rv.entries.length ? 'No dataset matches.' : 'Choose a project first.')];
    } else {
      const items = appliedItems();
      // drawn again only when what is listed changes: each row is a diff
      const cases = casesOf(items);
      const sig = JSON.stringify([S.appQ, S.appCase, S.appShown, items.length, items.length && items[0].id,
        cases.map(k => folded('applied', k.key))]);
      if (el.__sig === sig && el.__tab === 'applied') { renderNav(); return; }
      el.__sig = sig;
      let budget = S.appShown, hidden = 0;
      rows = cases.flatMap(k => {
        if (folded('applied', k.key)) return [caseHead('applied', k)];
        const shown = k.items.slice(0, Math.max(0, budget));
        budget -= shown.length; hidden += k.items.length - shown.length;
        return [caseHead('applied', k), ...shown.map(a => h('div', { class: 'applied in-case' },
          h('div', { class: 'ch' }, h('b', null, a.dataset),
            entryOf(a) ? h('button', { class: 'btn small', type: 'button', style: 'margin-left:auto',
              title: 'Open this dataset in "Edit a dataset": what you change there is your edit, and wins over this correction',
              onclick: () => changeApplied(a) }, 'Change in the dataset') : null),
          exBadge(a.column),
          h('div', { class: 'meta', style: 'margin-bottom:6px' }, a.issues),
          changeBody(a.before, a.after, WRITTEN)))];
      });
      if (hidden) rows.push(h('div', { class: 'list-more' }, h('button', { class: 'btn small', type: 'button', onclick: () => { S.appShown += 120; renderItems(); } }, `Show more (${hidden})`)));
      if (!items.length) rows = [h('div', { class: 'empty-state' }, rv.applied.length ? 'Nothing matches.' : 'Nothing written yet in this session.')];
    }
    el.replaceChildren(...rows);
    el.__tab = S.rvTab;
    if (S.rvTab !== 'applied') el.__sig = null;
    el.scrollTop = keep;
    // the case layer on Corrections and Applied; no detail pane for the
    // Applied list, or for a tab with nothing in it
    const empty = S.rvTab === 'needs' ? !rv.groups.length : S.rvTab === 'corrections' ? !rv.corrections.length
      : S.rvTab === 'edit' ? !rv.entries.length : !rv.applied.length;
    $('#rv-md').dataset.layout = empty ? 'single' : S.rvTab === 'needs' ? 'needs' : S.rvTab === 'corrections' ? 'corr'
      : S.rvTab === 'edit' ? 'edit' : 'applied';
    $('#rv-detail').hidden = empty || S.rvTab === 'applied';
    renderNav();
  }
  function multiProject() { return new Set(S.rv.entries.map(e => e.project)).size > 1; }
  function toggleCorr(c) {
    c.checked = !c.checked;
    renderItems(); renderSave();
    if ($('#rv-detail').__key === c.key) renderDetail(true);
    act(() => api('/api/review/check', { keys: [c.key], value: c.checked }));
  }

  function renderDetail(force) {
    const el = $('#rv-detail');
    if (!el || S.rvTab === 'applied') return;
    if (S.rvTab === 'edit') {
      // drawn again only when the dataset or what it holds changes: never
      // under the cursor while you type
      const v = S.ed.view;
      const sig = JSON.stringify([S.ed.path, S.ed.loading, v ? v.stamp : 0, S.ed.q, S.ed.props]);
      if (!force && el.__sig === sig) return;
      el.__sig = sig; el.__key = S.ed.path;
      el.replaceChildren(...editDetail());
      return;
    }
    if (S.rvTab === 'needs') {
      const g = S.rv.groups.find(x => x.id === S.selNeed);
      const sig = g ? JSON.stringify(g) : 'none';
      if (!force && el.__sig === sig) return;
      el.__sig = sig; el.__key = g ? g.id : '';
      el.replaceChildren(...(g ? needDetail(g).filter(Boolean) : [h('div', { class: 'empty-state' }, 'Pick an item on the left.')]));
    } else {
      const c = S.rv.corrections.find(x => x.key === S.selCorr);
      const sig = c ? JSON.stringify(c) : 'none';
      if (!force && el.__sig === sig) return;
      el.__sig = sig; el.__key = c ? c.key : '';
      el.replaceChildren(...(c ? corrDetail(c).filter(Boolean) : [h('div', { class: 'empty-state' }, 'Pick a correction on the left.')]));
    }
  }

  // ── which exchange a finding or a correction is about ─────────────────
  // "exchange:urea", "exchange placement:Ammonia :: air / non-urban air ...",
  // "exchange group:FromTechnosphre" -- the model's keys, shown as what they name.
  const EX_KEYS = [['exchange placement:', 'Exchange'], ['exchange as resource:', 'Exchange'],
    ['exchange group:', 'Exchange group'], ['exchange compartment:', 'Compartment'], ['exchange:', 'Exchange']];
  const GROUP_WORDS = { ReferenceProduct: 'reference product', ByProduct: 'by-product', Products: 'product',
    FromTechnosphere: 'input', FromEnvironment: 'resource', ToEnvironment: 'emission' };
  function exchangeOf(column) {
    const c = str(column);
    for (const [prefix, label] of EX_KEYS) {
      if (c.startsWith(prefix)) {
        const parts = c.slice(prefix.length).split(' :: ');
        return { label, name: parts[0].trim(), pair: (parts[1] || '').trim() };
      }
    }
    if (/^exchanges[ .(]/.test(c)) return { label: 'Exchanges', name: 'several -- listed below', pair: '' };
    return null;
  }
  // what one dataset holds for it: "input · 0.002 kg" / "emission · air / non-urban air · 0.0013 kg"
  function exHolds(row) {
    if (!row) return '';
    const where = row.compartment ? row.compartment + (row.subcompartment ? ' / ' + row.subcompartment : '') : '';
    return [GROUP_WORDS[row.group] || row.group, where, row.amount !== '' ? `${row.amount} ${row.unit}`.trim() : ''].filter(Boolean).join(' · ');
  }
  function exBadge(column, exchange, big) {
    const x = exchangeOf(column);
    if (!x) return null;
    const holds = exchange && exchange.rows && exchange.rows.length ? exHolds(exchange.rows[0]) : '';
    return h('div', { class: 'exch' + (big ? ' big' : ''), title: str(column) },
      h('span', { class: 'exch-k' }, x.label), h('span', { class: 'exch-n' }, x.name),
      x.pair ? h('span', { class: 'exch-w' }, x.pair) : null,
      holds ? h('span', { class: 'exch-w' }, holds) : null);
  }

  // ── "Needs you": one entry for every dataset it affects ──────────────
  // A shared entry is answered once; each dataset gets that answer with its
  // {placeholders} filled in from its own figures, or its own answer, or is
  // left out.  An entry of the datasets' own figures is answered per dataset.
  const OWN = {};      // finding key -> this dataset's own answer (typed here, not yet set)
  const OUT = {};      // finding key -> true: left out of the answer for all
  function fillPh(text, values) {
    const missing = [];
    const out = str(text).replace(/\{([a-z_]+)\}/g, (m, name) => {
      const v = values ? values[name] : null;
      if (v != null && String(v).trim() !== '') return String(v);
      missing.push(name); return m;
    });
    return { out, missing };
  }
  function phNote(missing) {
    return `no value for ${missing.map(m => '{' + m + '}').join(', ')} here -- type this one`;
  }
  function template(g) { return S.drafts[g.id] != null ? S.drafts[g.id] : g.answer; }
  function sideOf(g, d) {
    if (OUT[d.key]) return { text: '', store: '', note: 'left out -- keeps what it has now', out: true };
    const typed = OWN[d.key] != null;
    const t = str(template(g));
    // its own answer: typed here, or set before for this dataset alone
    const own = typed ? OWN[d.key] : (!g.shared || (g.partly && !t.trim())) ? d.answer : null;
    if (own != null) {
      const f = fillPh(own, d.values);
      return { text: f.out, store: own, own: typed, bad: f.missing.length > 0,
        note: f.missing.length ? phNote(f.missing) : typed ? 'own answer for this dataset' : own ? 'answer set' : 'no answer yet' };
    }
    if (!t.trim()) return { text: '', store: '', note: 'no answer yet' };
    const f = fillPh(t, d.values);
    return { text: f.out, store: t, bad: f.missing.length > 0,
      note: f.missing.length ? phNote(f.missing)
        : t.includes('{') ? 'the answer for all, filled in for this dataset' : 'the answer for all' };
  }
  function needDetail(g) {
    const n = g.datasets.length;
    const draft = template(g);
    const warn = h('div', { class: 'warnline', hidden: !str(draft).includes('«') }, 'Replace each «...» with the real value: an answer still carrying one is not applied.');
    const rows = [];
    const refresh = () => rows.forEach(paint => paint());
    const area = !g.shared ? null : h('textarea', { id: 'answer', rows: Math.min(10, Math.max(3, Math.ceil(str(draft).length / 90))),
      placeholder: n > 1 ? 'Type once for all datasets -- e.g. This activity starts with soil preparation for the {crop}.' : 'Type the answer, or pick one above',
      oninput: e => { S.drafts[g.id] = e.target.value; warn.hidden = !e.target.value.includes('«'); refresh(); },
      onkeydown: e => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); setAnswer(g); } } });
    if (area) area.value = draft || '';
    const insert = name => {
      const tag = '{' + name + '}';
      const a = area.selectionStart != null ? area.selectionStart : area.value.length;
      const z = area.selectionEnd != null ? area.selectionEnd : a;
      area.value = area.value.slice(0, a) + tag + area.value.slice(z);
      area.focus(); area.setSelectionRange(a + tag.length, a + tag.length);
      area.dispatchEvent(new Event('input'));
    };
    const options = g.options.length ? g.options : (g.proposal ? [{ label: 'proposed', value: g.proposal }] : []);
    const versions = d => (d.options.length ? d.options : [d.proposal]).join('\n');
    const ownVersions = n > 1 && g.datasets.some(d => versions(d) !== versions(g.datasets[0]));
    const proposals = g.datasets.filter(d => d.proposal).length;

    const table = n < 2 && !(area && str(draft).includes('{')) ? null : (() => {
      const body = h('tbody');
      g.datasets.forEach(d => {
        const box = h('textarea', { class: 'side', rows: 2 });
        const note = h('span', { class: 'side-note' });
        const change = h('div', { class: 'side-diff' });
        const reset = h('button', { class: 'linkish', type: 'button', title: 'Back to the answer for all' }, 'use the answer for all');
        const tick = h('input', { type: 'checkbox', checked: !OUT[d.key], title: 'Uncheck to leave this dataset out' });
        const paint = force => {
          const s = sideOf(g, d);
          if (force || document.activeElement !== box) box.value = s.text;
          box.disabled = !!s.out;
          box.classList.toggle('mine', !!s.own); box.classList.toggle('bad', !!s.bad);
          note.textContent = s.note; note.classList.toggle('bad', !!s.bad);
          reset.hidden = !(g.shared && s.own);
          // what changes, word by word: shown where there is a correction to compare
          const text = document.activeElement === box ? box.value : s.text;
          change.hidden = !text || !d.found || text === d.found || s.out;
          if (!change.hidden) change.replaceChildren(diffView(d.found, text));
        };
        box.addEventListener('input', () => { OWN[d.key] = box.value; paint(); });
        reset.addEventListener('click', () => { delete OWN[d.key]; paint(true); });
        tick.addEventListener('change', () => { if (tick.checked) delete OUT[d.key]; else OUT[d.key] = true; paint(true); });
        rows.push(paint);
        body.appendChild(h('tr', null,
          h('td', { class: 'side-ds' }, h('label', null, g.shared && n > 1 ? tick : null, ' ', d.activity || d.dataset),
            h('div', { class: 'muted', style: 'font-size:11.5px' }, (d.project ? d.project + ' / ' : '') + d.dataset),
            d.exchange && d.exchange.rows.length ? h('div', { class: 'exch-row' }, exHolds(d.exchange.rows[0])) : null),
          h('td', { class: 'side-now' }, h('div', { class: 'now clip', title: d.found }, d.found || '(empty)')),
          h('td', { class: 'side-new' }, box, change, h('div', { class: 'side-foot' }, note, reset))));
        paint(true);
      });
      return h('div', { class: 'side-wrap' }, h('table', { class: 'sides' },
        h('thead', null, h('tr', null, h('th', null, 'Dataset'), h('th', null, 'Current version'), h('th', null, 'Proposed correction'))), body));
    })();

    const buttons = label => h('div', { class: 'answer-row' },
      h('button', { class: 'btn primary', type: 'button', onclick: () => setAnswer(g) }, label),
      h('button', { class: 'btn', type: 'button', onclick: () => clearAnswer(g) }, 'Clear'),
      h('span', { class: 'muted', style: 'font-size:12.5px' }, 'Nothing is written until you Save.'));

    return [
      h('div', { class: 'd-h' }, h('h2', null, g.kind), pill(g.severity, SEV_TONE[g.severity]), exchangeOf(g.column) ? null : h('span', { class: 'tag' }, g.column)),
      exBadge(g.column, n === 1 ? g.datasets[0].exchange : null, true),
      h('div', { class: 'd-sub' }, n === 1 ? 'One dataset'
        : g.shared ? `One answer for all ${n} datasets -- {placeholders} are filled in from each dataset, and any dataset can take its own answer`
        : `${n} datasets, each with its own ${g.column === 'activityName' ? 'name' : 'figures'} -- answer each one, or take each one’s proposal`),
      // the model's guidance speaks of the workbook's columns; here, of what is on screen
      h('div', { class: 'guide' }, !g.shared ? (g.column === 'activityName'
          ? 'Each dataset keeps a name of its own: click a proposed correction (each dataset takes its own version of it), or type each name in its row, then Set answers.'
          : 'Each dataset needs its own value: type it in its row, or take each dataset’s proposal, then Set answers.')
        : g.options.length ? 'Pick one of the answers below (or press its number), or type your own text.'
        : g.proposal && !g.proposal.includes('«') ? 'A correction is proposed below: click it to take it, or type your own text.'
        : g.proposal ? 'Click the proposal to put it in the answer box, then replace each «...» with the real value.'
        : g.how),
      g.note ? h('div', { class: 'box' }, h('div', { class: 'lbl' }, 'Why'), h('div', { style: 'white-space:pre-wrap' }, g.note)) : null,
      g.same_found ? h('div', { class: 'box' }, h('div', { class: 'lbl' }, n > 1 ? `Current version -- the same in all ${n}` : 'Current version'), h('div', { class: 'now' }, g.found || '(empty)'),
        g.expected && g.expected !== g.proposal && g.expected !== '-' ? h('div', { style: 'margin-top:8px' }, h('span', { class: 'muted' }, 'Expected: '), g.expected) : null) : null,
      options.length ? h('div', { class: 'box' },
        h('div', { class: 'lbl' }, options.length > 1 ? `${options.length} proposed corrections -- click one, or press its number` : 'Proposed correction'),
        ownVersions ? h('div', { class: 'muted', style: 'font-size:12.5px;margin-bottom:6px' }, 'Shown for the first dataset: each dataset takes its own version.') : null,
        options.map((o, k) => h('button', { type: 'button', class: 'option' + (g.answer && g.answer === o.value ? ' on' : ''), title: o.value.includes('«') ? 'A template: complete it in the answer box' : 'Use this answer',
          onclick: () => pickOption(g, o.value, k) },
          h('span', { class: 'k' }, k + 1), h('div', null, h('div', { class: 'v' }, o.value), o.label && o.label !== 'proposed' ? h('div', { class: 'why' }, o.label) : null))),
        n > 1 && proposals ? h('div', { class: 'answer-row' }, h('button', { class: 'btn small', type: 'button', onclick: () => useProposals(g) },
          `Use each dataset’s proposal (${proposals})`)) : null) : null,
      g.shared ? h('div', { class: 'box' }, h('div', { class: 'lbl' }, n > 1 ? 'Answer for all datasets' : 'Your answer',
          g.answer ? h('span', { class: 'pill tone-ok' }, 'set') : g.partly ? h('span', { class: 'pill tone-medium' }, 'differs per dataset') : null),
        area, warn,
        h('div', { class: 'phs' }, h('span', { class: 'muted' }, 'Insert:'), (S.rv.placeholders || []).map(p =>
          h('button', { type: 'button', class: 'ph', title: `Each dataset’s own ${p.replace('_', ' ')}`, onclick: () => insert(p) }, '{' + p + '}'))),
        buttons(n > 1 ? 'Set for all datasets' : 'Set answer')) : null,
      table ? h('div', { class: 'box' }, h('div', { class: 'lbl' }, n === 1 ? 'Will become' : `${n} datasets`), table,
        !g.shared ? buttons('Set answers') : null) : null
    ];
  }
  function useProposals(g) {
    g.datasets.forEach(d => { if (d.proposal && !OUT[d.key]) OWN[d.key] = d.proposal; });
    if (g.datasets.some(d => OWN[d.key] && OWN[d.key].includes('«'))) {
      renderDetail(true);
      toast('Some proposals have parts only you can fill in («...»): complete them in their rows, then Set.');
      return;
    }
    setAnswer(g);
  }
  function pickOption(g, value, index) {
    if (g.datasets.length > 1) {          // each dataset its own version of the pick
      g.datasets.forEach(d => {
        const own = index != null && d.options.length ? d.options[index] : d.proposal;
        if (own && !OUT[d.key]) OWN[d.key] = own;
      });
      if (g.datasets.some(d => OWN[d.key] && OWN[d.key].includes('«'))) {
        renderDetail(true);
        toast('This one has parts only you can fill in («...»): complete each row, then Set.');
        return;
      }
      setAnswer(g);
      return;
    }
    if (value.includes('«')) {
      S.drafts[g.id] = value;
      renderDetail(true);
      const area = $('#answer');
      if (area) { area.focus(); const at = area.value.indexOf('«'); const end = area.value.indexOf('»', at); if (at >= 0) area.setSelectionRange(at, end >= 0 ? end + 1 : at + 1); }
      toast('This one has parts only you can fill in («...»): complete it, then Set answer.');
      return;
    }
    S.drafts[g.id] = value;
    setAnswer(g);
  }
  async function clearAnswer(g) {
    S.drafts[g.id] = '';
    g.datasets.forEach(d => { delete OWN[d.key]; delete OUT[d.key]; });
    const r = await act(() => api('/api/review/answers', { answers: Object.fromEntries(g.datasets.map(d => [d.key, ''])) }));
    if (r) { toast('Answer cleared'); renderDetail(true); }
  }
  async function setAnswer(g) {
    const answers = {}, bad = [];
    g.datasets.forEach(d => {
      const s = sideOf(g, d);
      if (s.bad && !s.out) bad.push(d.activity || d.dataset);
      answers[d.key] = s.out ? '' : str(s.store).trim();
    });
    if (bad.length) {
      toast(`A placeholder has no value in ${bad.slice(0, 4).join(', ')}${bad.length > 4 ? ' …' : ''} -- type those rows yourself.`);
      return;
    }
    const given = Object.values(answers).filter(Boolean).length;
    const r = await act(() => api('/api/review/answers', { answers }));
    if (!r) return;
    delete S.drafts[g.id];
    g.datasets.forEach(d => { delete OWN[d.key]; });
    toast(!given ? 'Answer cleared' : g.datasets.length > 1 ? `Answer set for ${given} of ${g.datasets.length} datasets` : 'Answer set');
  }
  function corrDetail(c) {
    const area = h('textarea', { rows: Math.min(14, Math.max(3, Math.ceil(str(c.after).length / 90))) });
    area.value = c.after;
    return [
      h('div', { class: 'd-h' }, h('h2', null, exchangeOf(c.column) ? caseIssue(c) : c.column),
        c.proposal ? pill('Needs your yes', 'high') : null, c.edited ? pill('Your text', 'decision') : null,
        c.checked ? pill('Will be written', 'ok') : pill('Not written', 'neutral')),
      exBadge(c.column, null, true),
      h('div', { class: 'd-sub' }, c.dataset + (multiProject() ? ' · ' + c.project : '') + ' · ' + c.issues),
      c.proposal ? h('div', { class: 'guide' }, 'The model flags this naming call rather than decide it: tick it and Save to accept it.') : null,
      h('label', { class: 'tick box', style: 'display:flex' }, h('input', { type: 'checkbox', checked: c.checked, onchange: () => toggleCorr(c) }), 'Write this correction when saving'),
      h('div', { class: 'box' }, h('div', { class: 'lbl' }, 'Current version → proposed correction'), changeBody(c.before, c.after)),
      h('div', { class: 'box' }, h('div', { class: 'lbl' }, 'Proposed correction -- edit it to use your own wording'), area,
        h('div', { class: 'answer-row' },
          h('button', { class: 'btn primary', type: 'button', onclick: () => act(() => api('/api/review/edit', { key: c.key, text: area.value }), 'Your text is kept -- Save to write it') }, 'Use edited text'),
          c.edited ? h('button', { class: 'btn', type: 'button', onclick: () => act(() => api('/api/review/edit', { key: c.key, text: c.model_after }), 'Back to the model’s text') }, 'Back to the model’s text') : null))
    ];
  }

  // ── "Edit a dataset": the workbook, in the window ──────────────────────
  const SEP = '␟', ROW = '(row)';
  const META_LABEL = { includedActivitiesStart: 'Included activities -- start', includedActivitiesEnd: 'Included activities -- end',
    generalComment: 'General comment', geographyComment: 'Geography comment', technologyComment: 'Technology comment',
    timePeriodComment: 'Time period comment', allocationComment: 'Allocation comment',
    modellingAndValidation_samplingProcedure: 'Sampling procedure', modellingAndValidation_extrapolations: 'Extrapolations',
    startDate: 'Start date', endDate: 'End date' };
  const COL_LABEL = { name: 'Name', compartment: 'Compartment', subcompartment: 'Subcompartment', amount: 'Amount',
    unitName: 'Unit', comment: 'Comment', propertyName: 'Property' };
  const EX_COLS = ['name', 'compartment', 'subcompartment', 'amount', 'unitName', 'comment'];
  const PROP_COLS = ['name', 'propertyName', 'amount', 'unitName', 'comment'];

  function edDrafts(path) { return S.ed.drafts[path] || {}; }
  function edDels(path) { return S.ed.dels[path] || {}; }
  // your edits not yet saved: of one dataset, or of all
  function edPending(path) {
    if (path) return Object.keys(edDrafts(path)).length + Object.keys(edDels(path)).length;
    return [...new Set([...Object.keys(S.ed.drafts), ...Object.keys(S.ed.dels)])].reduce((n, p) => n + edPending(p), 0);
  }
  function entryOf(a) { return S.rv.entries.find(e => e.name === a.dataset && (!a.project || e.project === a.project)); }
  // what to look for in the dataset for a row of Applied: its flow, else its field
  function findTerm(a) {
    const c = str(a.column), x = exchangeOf(c);
    if (x && x.name && !x.name.startsWith('several')) return x.name;
    if (c.startsWith('comment cell:')) return (c.split(' :: ')[1] || '').trim();
    const m = c.match(/^(?:exchanges|properties): (.+?)(?: :: | #\d|: )/);
    return m ? m[1] : '';
  }
  function changeApplied(a) {
    const e = entryOf(a);
    if (!e) return;
    S.ed.q = findTerm(a);
    S.rvTab = 'edit';
    openDataset(e.path);
    renderReview(false);
  }
  async function openDataset(path, reload) {
    if (!reload && S.ed.path === path && (S.ed.view || S.ed.loading)) { renderItems(); renderDetail(); return; }
    S.ed.path = path; S.ed.view = null; S.ed.loading = true;
    renderItems(); renderDetail(true); renderSave();
    const r = await act(() => api('/api/review/dataset?path=' + enc(path)));
    if (S.ed.path !== path) return;
    S.ed.loading = false;
    S.ed.view = r ? Object.assign(r, { stamp: Date.now() }) : null;
    renderDetail(true); renderSave();
  }
  function editDetail() {
    const v = S.ed.view;
    if (!S.ed.path) return [h('div', { class: 'empty-state' }, 'Pick a dataset on the left.')];
    if (S.ed.loading || !v) return [h('div', { class: 'empty-state' }, S.ed.loading
      ? h('span', null, h('span', { class: 'spinner' }), ' Reading the dataset...') : 'The dataset could not be read.')];
    const q = S.ed.q.trim().toLowerCase();
    const drafts = S.ed.drafts[S.ed.path] = S.ed.drafts[S.ed.path] || {};
    const dels = S.ed.dels[S.ed.path] = S.ed.dels[S.ed.path] || {};
    const after = () => { renderSave(); renderTabs(); renderItems(); };
    const cell = (sheet, key, column, value, yours, multi) => {
      const id = sheet + SEP + key + SEP + column;
      const now = drafts[id] != null ? drafts[id] : value;
      const el = h(multi ? 'textarea' : 'input', { class: 'ed-in' + (yours ? ' yours' : ''), 'aria-label': COL_LABEL[column] || META_LABEL[column] || column,
        title: yours ? 'Your edit: kept over what the pipeline would write' : null,
        rows: multi ? Math.min(8, Math.max(1, Math.ceil(str(now).length / 64))) : null });
      el.value = now;
      const mark = () => el.classList.toggle('changed', drafts[id] != null);
      el.addEventListener('input', () => { if (el.value === value) delete drafts[id]; else drafts[id] = el.value; mark(); after(); });
      mark();
      return el;
    };
    const hit = values => !q || values.some(x => str(x).toLowerCase().includes(q));

    const texts = v.meta.map(m => {
      const fields = m.fields.filter(f => hit([META_LABEL[f.column] || f.column, f.value]));
      return fields.length ? h('div', null, v.meta.length > 1 ? h('div', { class: 'ed-act' }, m.activity) : null,
        fields.map(f => h('label', { class: 'ed-field' },
          h('span', { class: 'ed-lbl' }, META_LABEL[f.column] || f.column, f.yours ? pill('your edit', 'decision') : null),
          cell('meta', m.key, f.column, f.value, f.yours, !/Date$/.test(f.column))))) : null;
    }).filter(Boolean);

    const table = (sheet, title, rows, columns) => {
      const shown = rows.filter(r => hit(Object.values(r.cells)));
      const body = h('tbody');
      shown.forEach(r => {
        const rowId = sheet + SEP + r.key;
        const tr = h('tr', { class: dels[rowId] ? 'ed-gone' : null });
        columns.forEach((c, i) => tr.appendChild(h('td', { class: 'ed-c-' + c },
          i === 0 && r.group ? h('div', { class: 'ed-grp' }, GROUP_WORDS[r.group] || r.group,
            r.yours.length ? pill('your edit', 'decision') : null) : null,
          cell(sheet, r.key, c, str(r.cells[c]), r.yours.includes(c), c === 'comment'))));
        const del = h('button', { class: 'linkish', type: 'button' });
        const paint = () => { del.textContent = dels[rowId] ? 'keep' : 'delete'; del.title = dels[rowId] ? 'Keep the row' : 'Delete the row from the dataset'; tr.classList.toggle('ed-gone', !!dels[rowId]); };
        del.addEventListener('click', () => { if (dels[rowId]) delete dels[rowId]; else dels[rowId] = true; paint(); after(); });
        paint();
        tr.appendChild(h('td', { class: 'ed-del' }, del));
        body.appendChild(tr);
      });
      return h('div', { class: 'box' }, h('div', { class: 'lbl' }, `${title} (${shown.length === rows.length ? rows.length : shown.length + ' of ' + rows.length})`),
        shown.length ? h('div', { class: 'ed-wrap' }, h('table', { class: 'ed' },
          h('thead', null, h('tr', null, columns.map(c => h('th', { class: 'ed-c-' + c }, COL_LABEL[c] || c)), h('th'))), body))
          : h('div', { class: 'muted' }, 'No row matches.'));
    };
    const search = h('input', { type: 'search', id: 'ed-q', placeholder: 'Find a flow, a property, a word -- in every cell', value: S.ed.q,
      oninput: e => {
        const at = e.target.selectionStart;
        S.ed.q = e.target.value; renderDetail(true);
        const again = $('#ed-q'); if (again) { again.focus(); again.setSelectionRange(at, at); }
      } });
    const props = q || S.ed.props ? table('properties', 'Properties', v.properties, PROP_COLS)
      : h('div', { class: 'box' }, h('button', { class: 'btn small', type: 'button', onclick: () => { S.ed.props = true; renderDetail(true); } },
        `Show the properties (${v.properties.length})`));
    return [
      h('div', { class: 'd-h' }, h('h2', null, v.dataset)),
      h('div', { class: 'd-sub' }, `output/${v.project} · as the workbook holds it now`),
      h('div', { class: 'guide' }, 'Change a cell or delete a row, then Save my edits. What you save here is your edit, exactly as one made in Excel: ' +
        'it is written to the workbook, wins over the answers kept in the review and over the pipeline’s own corrections, and is logged in Changes Applied.'),
      h('div', { class: 'ed-search' }, search),
      v.deleted.length ? h('div', { class: 'box' }, h('div', { class: 'lbl' }, 'Rows you deleted -- kept out'),
        v.deleted.map(d => h('div', { class: 'meta' }, d))) : null,
      texts.length ? h('div', { class: 'box' }, h('div', { class: 'lbl' }, 'Texts and period'), texts) : null,
      table('exchanges', 'Exchanges', v.exchanges, EX_COLS),
      props
    ];
  }
  function edList() {
    const path = S.ed.path;
    const edits = Object.entries(edDrafts(path)).map(([id, value]) => { const [sheet, key, column] = id.split(SEP); return { sheet, key, column, value }; });
    Object.keys(edDels(path)).forEach(id => { const [sheet, key] = id.split(SEP); edits.push({ sheet, key, column: ROW }); });
    return edits;
  }
  function describeEdit(e) {
    const where = e.key.split(' || ').pop().replace(/ #1$/, '');
    if (e.column === ROW) return `${e.sheet} row “${where}”: deleted`;
    const what = META_LABEL[e.column] || COL_LABEL[e.column] || e.column;
    return `${e.sheet === 'meta' ? '' : where + ': '}${what} → ${str(e.value).slice(0, 90) || '(empty)'}`;
  }
  function confirmEdits() {
    const edits = edList();
    if (!edits.length || S.rv.busy) return;
    modal('Save your edits to the workbook?', h('div', null,
      h('ul', null, edits.slice(0, 10).map(e => h('li', null, describeEdit(e))),
        edits.length > 10 ? h('li', null, `… and ${edits.length - 10} more`) : null),
      h('p', { class: 'muted' }, `Written into ${S.ed.view ? S.ed.view.dataset : 'the dataset'} as your edits: they win over the answers kept in the review ` +
        'and the pipeline’s own corrections, are logged in Changes Applied, and the datasets are scanned again after.')),
      [['Cancel', null], ['Save', saveEdits]]);
  }
  async function saveEdits() {
    const path = S.ed.path;
    const r = await act(() => api('/api/review/dataset/save', { path, edits: edList() }));
    if (!r) return;
    delete S.ed.drafts[path]; delete S.ed.dels[path];
    if (!r.written) toast('Nothing had changed: the workbook already holds these values.');
    renderTabs(); renderItems();
    openDataset(path, true);
  }
  function discardEdits() {
    delete S.ed.drafts[S.ed.path]; delete S.ed.dels[S.ed.path];
    renderDetail(true); renderSave(); renderTabs(); renderItems();
  }

  function renderSave() {
    const el = $('#rv-save');
    if (!el) return;
    const rv = S.rv;
    if (S.rvTab === 'edit') {
      const n = edPending(S.ed.path);
      el.replaceChildren(
        h('div', null, h('b', null, n ? `${plural(n, 'edit')} to ${S.ed.view ? S.ed.view.dataset : 'this dataset'}` : 'No edit typed'),
          n ? h('div', { class: 'unsaved' }, 'Not saved yet -- the workbook on disk is unchanged')
            : h('div', { class: 'muted', style: 'font-size:12.5px' }, 'Your edits win over kept answers and automatic corrections, and are logged in Changes Applied.')),
        h('div', { class: 'buttons' },
          n ? h('button', { class: 'btn', type: 'button', onclick: discardEdits }, 'Discard') : null,
          h('button', { class: 'btn primary big', type: 'button', disabled: !n || !!rv.busy, onclick: confirmEdits, title: 'Ctrl+S' }, 'Save my edits')));
      return;
    }
    const can = !rv.busy && (rv.checked || rv.answers);
    el.replaceChildren(
      h('div', null, h('b', null, `${rv.checked} of ${rv.corrections.length} corrections ticked · ${plural(rv.answers, 'answer')} typed`),
        rv.unsaved ? h('div', { class: 'unsaved' }, 'Not saved yet -- the datasets on disk are unchanged') : h('div', { class: 'muted', style: 'font-size:12.5px' }, 'Every saved change is logged in the review workbook.')),
      h('div', { class: 'buttons' }, h('button', { class: 'btn primary big', type: 'button', disabled: !can, onclick: confirmSave, title: 'Ctrl+S' }, 'Save to the datasets')));
  }
  async function confirmSave() {
    const rv = S.rv;
    if (!rv || rv.busy || !(rv.checked || rv.answers)) return;
    const p = await act(() => api('/api/review/pending'));
    if (!p) return;
    modal('Save to the dataset files?', h('div', null,
      h('ul', null,
        h('li', null, plural(p.checked, 'correction') + ' ticked'),
        p.answers ? h('li', null, plural(p.answers, 'typed answer')) : null,
        p.skipped ? h('li', null, `skipping ${p.skipped} you unticked`) : null),
      h('p', { class: 'muted' }, `Into ${plural(p.datasets, 'dataset')} of ${rv.project}. Every saved change is recorded in the review workbook, and the datasets are scanned again after.`),
      p.templates ? h('p', { class: 'warnline' }, `${p.templates} answer(s) still carry a «...» part and will not be applied.`) : null),
      [['Cancel', null], ['Save', async () => { await act(() => api('/api/review/save', {})); }]]);
  }

  // ═══ Report: the checks ═══════════════════════════════════════════════
  async function renderReport() {
    const view = $('#view-report');
    const r = await act(() => api('/api/output'));
    const withReview = ((r && r.projects) || []).filter(p => p.review);
    if (!withReview.some(p => p.name === S.reportProject)) {
      const mine = (S.rv && S.rv.review_projects) || [];
      S.reportProject = (mine.find(p => withReview.some(x => x.name === p))) || (withReview[0] ? withReview[0].name : '');
    }
    if (!withReview.length) {
      view.replaceChildren(h('div', { class: 'empty-state' }, h('h2', null, 'No review yet'), 'A project’s review is written when its datasets are scanned.'));
      return;
    }
    const frame = h('iframe', { class: 'report-frame', title: 'Review page', src: `/report/${enc(S.reportProject)}?t=${enc(TOKEN)}` });
    const sel = h('select', { 'aria-label': 'Project', onchange: e => { S.reportProject = e.target.value; renderReport(); } },
      withReview.map(p => h('option', { value: p.name }, p.name)));
    sel.value = S.reportProject;
    const proj = withReview.find(p => p.name === S.reportProject);
    view.replaceChildren(h('div', { class: 'report-top' }, sel,
      h('span', { class: 'muted', style: 'font-size:12.5px' }, proj ? 'review saved ' + fmtWhen(proj.review) : ''),
      h('div', { style: 'margin-left:auto;display:flex;gap:6px' },
        h('button', { class: 'btn small', type: 'button', onclick: () => renderReport() }, 'Reload'),
        h('button', { class: 'btn small', type: 'button', title: 'The page in your browser: print it, or attach it to an email', onclick: () => act(() => api('/api/open', { what: 'page', project: S.reportProject })) }, 'Open in browser'),
        h('button', { class: 'btn small', type: 'button', onclick: () => act(() => api('/api/open', { what: 'workbook', project: S.reportProject })) }, 'Open the workbook'))),
      frame);
  }

  // ═══ shared pieces ════════════════════════════════════════════════════
  function modal(title, body, buttons) {
    const root = $('#modal-root');
    const close = () => root.replaceChildren();
    const back = h('div', { class: 'modal-back', onclick: e => { if (e.target === back) close(); } },
      h('div', { class: 'modal', role: 'dialog', 'aria-modal': 'true' }, h('h3', null, title), body,
        h('div', { class: 'buttons' }, buttons.map(([label, fn], k) => h('button', {
          class: 'btn' + (k === buttons.length - 1 && fn ? ' primary' : ''), type: 'button',
          onclick: async () => { close(); if (fn) await fn(); }
        }, label)))));
    root.replaceChildren(back);
    const last = back.querySelector('.buttons button:last-child');
    if (last) last.focus();
    back.addEventListener('keydown', e => { if (e.key === 'Escape') close(); });
  }
  function setSub() {
    const sub = $('#app-sub');
    if (!S.connected) { sub.textContent = 'Disconnected -- the review window has stopped'; return; }
    if (!S.rv) { sub.textContent = 'Choose a project'; return; }
    sub.textContent = S.rv.busy ? S.rv.status : `${S.rv.project} · ${plural(S.rv.entries.filter(e => e.selected).length, 'dataset')}`;
  }

  // the activity drawer
  function lineClass(t) {
    if (/^\s*[=─]{12,}\s*$/.test(t)) return 'rule';
    if (/traceback|\berror\b|exception|✗|\bFAIL\b|failed|could not|cannot /i.test(t)) return 'err';
    if (/warning|⚠|\bstale\b|not found|^\s*! /i.test(t)) return 'warn';
    if (/✓|\bOK\b/.test(t)) return 'ok';
    return '';
  }
  const logLine = e => h('div', { class: lineClass(e.t) || null }, e.t || ' ');
  function appendLog(from, lines) {
    const start = S.log.length ? S.log[S.log.length - 1].i + 1 : from;
    lines.forEach((t, k) => { const i = from + k; if (i >= start) S.log.push({ i, t }); });
    if (S.log.length > 10000) S.log.splice(0, S.log.length - 10000);
    if (!$('#drawer').hidden) {
      const box = $('#drawer-log');
      S.log.filter(e => e.i >= start).forEach(e => box.appendChild(logLine(e)));
      box.scrollTop = box.scrollHeight;
    }
  }
  $('#log-toggle').addEventListener('click', () => {
    const d = $('#drawer');
    d.hidden = !d.hidden;
    if (!d.hidden) {
      const box = $('#drawer-log');
      box.replaceChildren(...S.log.slice(-4000).map(logLine));
      if (!S.log.length) box.appendChild(h('div', { class: 'muted' }, 'Nothing printed yet.'));
      box.scrollTop = box.scrollHeight;
    }
  });
  $('#drawer-close').addEventListener('click', () => { $('#drawer').hidden = true; });

  // theme
  const savedTheme = store.get('review-theme');
  if (savedTheme) document.documentElement.setAttribute('data-theme', savedTheme);
  $('#theme').addEventListener('click', () => {
    const cur = document.documentElement.getAttribute('data-theme');
    const dark = cur === 'dark' || (!cur && matchMedia('(prefers-color-scheme: dark)').matches);
    const next = dark ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', next);
    store.set('review-theme', next);
  });

  // keyboard, in the review
  document.addEventListener('keydown', e => {
    const typing = /^(input|textarea|select)$/i.test(document.activeElement.tagName);
    if ((e.ctrlKey || e.metaKey) && e.key && e.key.toLowerCase() === 's') {
      if (S.view === 'review') { e.preventDefault(); if (S.rvTab === 'edit') confirmEdits(); else confirmSave(); }
      return;
    }
    if (S.view !== 'review' || !S.rv || typing || $('#modal-root').childNodes.length) return;
    if (e.key === '/') { e.preventDefault(); const s = $('#rv-search'); if (s) s.focus(); return; }
    const down = e.key === 'ArrowDown' || e.key === 'j', up = e.key === 'ArrowUp' || e.key === 'k';
    if (down || up) {
      e.preventDefault();
      const items = S.rvTab === 'needs' ? needItems().map(g => g.id) : S.rvTab === 'corrections' ? corrItems().map(c => c.key) : [];
      if (!items.length) return;
      const cur = S.rvTab === 'needs' ? S.selNeed : S.selCorr;
      const at = Math.max(0, Math.min(items.length - 1, items.indexOf(cur) + (down ? 1 : -1)));
      if (S.rvTab === 'needs') S.selNeed = items[at];
      else { S.selCorr = items[at]; const c = S.rv.corrections.find(x => x.key === items[at]); if (c) S.folded['corrections' + caseKey(c)] = false; }
      renderItems(); renderDetail();
      const row = $(`#rv-items [data-id="${CSS.escape(items[at])}"]`);
      if (row) row.scrollIntoView({ block: 'nearest' });
      return;
    }
    if (S.rvTab === 'corrections' && e.key === ' ') {
      e.preventDefault();
      const c = S.rv.corrections.find(x => x.key === S.selCorr);
      if (c) toggleCorr(c);
      return;
    }
    if (S.rvTab === 'needs' && /^[1-9]$/.test(e.key)) {
      const g = S.rv.groups.find(x => x.id === S.selNeed);
      if (!g) return;
      const options = g.options.length ? g.options : (g.proposal ? [{ value: g.proposal }] : []);
      const o = options[Number(e.key) - 1];
      if (o) { e.preventDefault(); pickOption(g, o.value, Number(e.key) - 1); }
    }
  });

  // leaving
  window.addEventListener('beforeunload', e => {
    if (window.pywebview) return;          // its own window asks, on closing
    if (S.busyReason) { e.preventDefault(); e.returnValue = ''; }
  });
  window.addEventListener('pagehide', () => {
    try { navigator.sendBeacon(`/api/bye?t=${enc(TOKEN)}`, ''); } catch (err) { /* closing */ }
  });

  // ═══ the long polls ═══════════════════════════════════════════════════
  async function logLoop() {
    let fails = 0;
    for (;;) {
      try {
        const r = await api(`/api/log?since=${S.logNext}`);
        if (!S.connected) { S.connected = true; setSub(); }
        fails = 0;
        if (r.lines && r.lines.length) appendLog(r.from, r.lines);
        S.logNext = r.next; S.busyReason = r.busy;
      } catch (e) {
        fails++;
        if (fails >= 3 && S.connected) { S.connected = false; setSub(); }
        await sleep(Math.min(5000, 400 * fails));
      }
    }
  }
  async function reviewLoop() {
    for (;;) {
      try {
        const r = await api(`/api/review/state?v=${S.rvV}`);
        if (r.none || r.same) continue;
        const prev = S.rv;
        S.rv = r; S.rvV = r.version;
        onReview(prev, r);
      } catch (e) { await sleep(1500); }
    }
  }

  async function boot() {
    try {
      S.boot = await api('/api/boot');
    } catch (e) {
      $('#app-sub').textContent = 'Could not reach the review: ' + e.message;
      return;
    }
    document.title = S.boot.title;
    $('#app-title').textContent = S.boot.title;
    S.logNext = Math.max(0, S.boot.log_end - 3000);
    show((location.hash || '').slice(1) === 'report' ? 'report' : 'review');
    setSub();
    logLoop();
    reviewLoop();
  }
  boot();
})();
