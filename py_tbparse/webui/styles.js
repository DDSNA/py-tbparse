// The Styles view: the custom colour palettes of the open workbook as a paged list with colour chips, the
// `style check` results, an export of the ticked palettes (a style file, or a Preferences.tps to download), and
// adding the palettes of an uploaded file to the workbook with a clash policy. The server sends at most PAGE rows
// at a time. Nothing here sends a path: the palette file goes up as bytes, everything else comes back as a
// download, and neither the open workbook nor any Preferences.tps is ever written. Adding palettes only makes them
// selectable in the colour picker; it recolours nothing. Everything is inside one function so no name here can
// clash with app.js, which passes in its helpers (init) and calls render and reset.
(function () {
  'use strict';

  const PAGE = 100;
  const MAX_FILE_MB = 2;
  const CHIPS = 20;                  // Edit Colors in Tableau shows at most 20 colours per palette
  const TYPE_TEXT = { 'regular': 'Regular', 'ordered-sequential': 'Ordered sequential', 'ordered-diverging': 'Ordered diverging' };
  const POLICIES = [
    ['fail', 'Stop (default)', 'Nothing is added if a palette with the same name but other colours is already in the workbook. The clashes are listed so you can choose another policy.'],
    ['skip', 'Skip', 'Keep the workbook’s palette and do not add the new one.'],
    ['rename', 'Rename', 'Add the new palette as Name (2), or the next free number, and keep both.'],
    ['replace', 'Replace', 'Put the new palette in the place of the workbook’s palette. Use this for a new version of your palette.'],
  ];
  const ACTION_TEXT = {
    'add': 'Add', 'skip-identical': 'Skip, already there', 'skip': 'Skip, keep existing', 'rename': 'Add, renamed',
    'replace': 'Replace existing', 'fail': 'Clash, stops the import', 'invalid': 'Cannot use',
  };

  let D = null;                      // helpers from app.js: $, el, fetchJSON, fail, setStatus, plural, labelCells
  let q = fresh();
  let req = 0;
  let planReq = 0;
  let timer = null;
  let picked = new Set();            // palette names ticked, kept across pages and filters
  let file = null;                   // summary of the uploaded palette file, or null
  let policy = 'fail';
  let planOffset = 0;
  let plan = null;
  let page = null;
  let exportName = '';
  let busy = false;
  let fmt = null;                    // page of /style/formats
  let fmtQ = { text: '', offset: 0 };
  let fmtReq = 0;
  let fmtScopes = { workbook: true, dashboards: true, sheets: false, titles: false };
  let fmtForce = false;
  let fmtClash = 'skip';
  let fplan = null;                  // answer of /style/format-plan, or { error }
  let fplanOffset = 0;
  let fplanReq = 0;
  let fmtName = '';
  let showInline = false;            // the checkbox: also list the colour ramps inside sheets
  let inlineFound = null;            // how many such ramps the workbook has (/style/state), or null when unknown

  function fresh() { return { text: '', offset: 0 }; }
  function init(helpers) { D = helpers; }
  function reset() {
    q = fresh(); picked = new Set(); file = null; policy = 'fail'; planOffset = 0; plan = null; page = null;
    exportName = ''; busy = false; clearTimeout(timer); req++; planReq++;
    fmt = null; fmtQ = { text: '', offset: 0 }; fmtScopes = { workbook: true, dashboards: true, sheets: false, titles: false };
    fmtForce = false; fmtClash = 'skip'; fplan = null; fplanOffset = 0; fmtName = ''; fmtReq++; fplanReq++;
    showInline = false; inlineFound = null;
  }
  function num(n) { return Number(n).toLocaleString('en-US'); }

  function listUrl(names) {
    const p = new URLSearchParams();
    if (q.text) p.set('q', q.text);
    p.set('offset', String(q.offset));
    p.set('limit', String(PAGE));
    if (names) p.set('names', '1');
    if (showInline) p.set('inline', '1');
    return '/style/palettes?' + p.toString();
  }

  // ---- download of a POST answer, as libraries.js does ----
  async function save(url, body, fallbackName) {
    const res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    if (!res.ok) {
      let msg = res.statusText;
      try { msg = (await res.json()).error || msg; } catch (e) { /* not JSON */ }
      throw new Error(msg);
    }
    const named = /filename\*=UTF-8''([^;]+)/.exec(res.headers.get('Content-Disposition') || '');
    const name = named ? decodeURIComponent(named[1]) : fallbackName;
    const link = document.createElement('a');
    link.href = URL.createObjectURL(await res.blob());
    link.download = name;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 10000);
    return name;
  }

  // ---- colour chips: the hex is in the accessible name, never colour alone ----
  function chips(colors, total, labelOf) {
    const box = D.el('span', 'sty-chips');
    box.setAttribute('role', 'list');
    box.setAttribute('aria-label', labelOf + ': ' + D.plural(total, 'colour'));
    colors.slice(0, CHIPS).forEach((c) => {
      const chip = D.el('span', 'sty-chip');
      chip.setAttribute('role', 'listitem');
      chip.setAttribute('aria-label', c);
      chip.title = c;
      chip.style.background = c;     // a #RRGGBB or #RRGGBBAA value checked by the server
      box.appendChild(chip);
    });
    if (total > CHIPS) box.appendChild(D.el('span', 'sty-more', '+' + num(total - CHIPS)));
    return box;
  }

  function hexText(colors, total) {
    const d = D.el('details', 'sty-hex');
    d.appendChild(D.el('summary', '', 'Hex codes'));
    d.appendChild(D.el('code', '', colors.join(' ') + (total > colors.length ? ' ... (' + num(total - colors.length) + ' more)' : '')));
    return d;
  }

  function statusText(r) {
    if (r.status === 'invalid') return 'Not usable: ' + r.reason;
    if (r.status === 'warning') return 'Warning: ' + r.reason;
    return '';
  }

  // ---- section 1: the palettes of the workbook ----
  function checkBlock() {
    const box = D.el('div', 'sty-check'); box.id = 'styCheck';
    if (!page.problem_count) {
      box.appendChild(D.el('p', 'sty-ok', page.total ? 'Check: no problems found in the ' + D.plural(page.total, 'palette') + '.' : ''));
      if (!page.total) box.hidden = true;
      return box;
    }
    box.appendChild(D.el('p', 'lib-problem', 'Check: ' + D.plural(page.problem_count, 'problem') + ' found'));
    const ul = D.el('ul', 'sty-problems');
    page.problems.forEach((t) => ul.appendChild(D.el('li', '', t)));
    box.appendChild(ul);
    if (page.problem_count > page.problems.length) box.appendChild(D.el('p', 'note', 'The first ' + page.problems.length + ' are shown.'));
    return box;
  }

  function inlineCount() {
    if (!showInline) return inlineFound ? 'This workbook has ' + D.plural(inlineFound, 'colour ramp') + ' inside its sheets. Tick the box to list them as palettes.' : '';
    const n = page ? page.inline_found : null;
    if (n === 0) return 'This workbook has no colour ramps inside its sheets.';
    return n ? D.plural(n, 'colour ramp') + ' inside sheets listed below, with a generated palette name. They are exported as named palettes; the sheets keep their own ramps.' : '';
  }

  // Ticking the box lists the ramps too; unticking it drops any ticked ramp (it is no longer in the list, and the
  // server would not find its name), and keeps the named palettes that were ticked.
  async function toggleInline(on) {
    showInline = on; q.offset = 0;
    if (!on && picked.size) {
      try {
        const keep = new Set((await D.fetchJSON(listUrl(true))).names);
        picked = new Set(Array.from(picked).filter((n) => keep.has(n)));
      } catch (e) { picked = new Set(); }
    }
    await load();
    const box = document.getElementById('styInline');
    if (box) box.focus();
  }

  function selectionBar() {
    const bar = D.el('div', 'lib-selbar');
    bar.setAttribute('role', 'group');
    bar.setAttribute('aria-label', 'Selection and export');
    const count = D.el('span', 'lib-count', picked.size ? num(picked.size) + ' selected' : 'Nothing selected');
    count.id = 'stySelected'; count.setAttribute('role', 'status');
    const all = D.el('button', 'btn small', 'Select all ' + num(page.matching) + (page.matching !== page.total ? ' matching' : ''));
    all.type = 'button'; all.id = 'stySelectAll'; all.disabled = !page.matching;
    all.addEventListener('click', async () => {
      try {
        const data = await D.fetchJSON(listUrl(true));
        data.names.forEach((n) => picked.add(n));
        draw();
      } catch (e) { D.fail(e); }
    });
    const none = D.el('button', 'btn small', 'Clear selection');
    none.type = 'button'; none.id = 'styClear'; none.disabled = !picked.size;
    none.addEventListener('click', () => { picked = new Set(); draw(); });
    bar.append(count, all, none);
    return bar;
  }

  function palettesTable() {
    if (!page.rows.length) {
      return D.el('p', 'lib-empty', page.total ? 'No palette matches this search.'
        : 'This workbook has no custom colour palettes. Add some from a file below, or open a workbook that has them.');
    }
    const wrap = D.el('div', 'lib-table-wrap');
    const t = D.el('table', 'lib-table'); t.id = 'styTable';
    t.appendChild(D.el('caption', 'sr-only', 'Custom colour palettes of the open workbook'));
    const head = D.el('thead'); const hr = D.el('tr');
    const th0 = D.el('th'); th0.scope = 'col';
    const usable = page.rows.filter((r) => r.status === 'ok' || r.status === 'warning');
    const allBox = D.el('input'); allBox.type = 'checkbox'; allBox.id = 'styPageBox';
    allBox.setAttribute('aria-label', 'Select every usable palette on this page');
    const onPage = usable.filter((r) => picked.has(r.name)).length;
    allBox.checked = usable.length > 0 && onPage === usable.length;
    allBox.indeterminate = onPage > 0 && onPage < usable.length;
    allBox.disabled = !usable.length;
    allBox.addEventListener('change', () => {
      usable.forEach((r) => { if (allBox.checked) picked.add(r.name); else picked.delete(r.name); });
      draw(allBox.id);
    });
    th0.appendChild(allBox); hr.appendChild(th0);
    ['Name', 'Type', 'Colours', 'Count'].forEach((h) => { const th = D.el('th', '', h); th.scope = 'col'; hr.appendChild(th); });
    head.appendChild(hr);
    const body = D.el('tbody');
    page.rows.forEach((r, i) => {
      const tr = D.el('tr'); tr.dataset.name = r.name; tr.dataset.status = r.status;
      const c0 = D.el('td', 'lib-check');
      const cb = D.el('input'); cb.type = 'checkbox'; cb.id = 'styRow' + i; cb.checked = picked.has(r.name);
      cb.disabled = r.status === 'invalid';
      cb.setAttribute('aria-label', 'Select ' + (r.name || '(no name)'));
      cb.addEventListener('change', () => {
        if (cb.checked) picked.add(r.name); else picked.delete(r.name);
        draw(cb.id);
      });
      c0.appendChild(cb); tr.appendChild(c0);
      const nm = D.el('td', 'lib-name'); nm.appendChild(D.el('div', '', r.name || '(no name)'));
      if (r.origin === 'inline') nm.appendChild(D.el('div', 'lib-sub sty-origin', r.sheet ? 'ramp on sheet ' + r.sheet : 'ramp in a data source style'));
      const st = statusText(r);
      if (st) nm.appendChild(D.el('div', r.status === 'invalid' ? 'lib-sub sty-bad' : 'lib-sub', st));
      tr.appendChild(nm);
      tr.appendChild(D.el('td', '', TYPE_TEXT[r.type] || r.type || '-'));
      const cc = D.el('td', 'sty-colours');
      cc.appendChild(chips(r.colors, r.n_colors, r.name || 'palette'));
      if (r.colors.length) cc.appendChild(hexText(r.colors, r.n_colors));
      tr.appendChild(cc);
      tr.appendChild(D.el('td', 'sty-n', String(r.n_colors)));
      body.appendChild(tr);
    });
    t.append(head, body); wrap.appendChild(t);
    return wrap;
  }

  function pager(data, idPrefix, text, onPrev, onNext) {
    const box = D.el('div', 'lib-pager');
    const last = data.offset + data.rows.length;
    const label = D.el('span', 'lib-count', text(last)); label.id = idPrefix + 'Count';
    const prev = D.el('button', 'btn small', 'Previous ' + PAGE); prev.type = 'button'; prev.id = idPrefix + 'Prev';
    prev.disabled = data.offset === 0; prev.addEventListener('click', onPrev);
    const next = D.el('button', 'btn small', 'Next ' + PAGE); next.type = 'button'; next.id = idPrefix + 'Next';
    next.disabled = last >= (data.matching !== undefined ? data.matching : data.total); next.addEventListener('click', onNext);
    box.append(label, prev, next);
    return box;
  }

  function entriesPager() {
    if (!page.matching) return D.el('div', 'lib-pager');
    return pager(page, 'sty', (last) => 'Showing ' + num(page.offset + 1) + '–' + num(last) + ' of ' + num(page.matching) +
      (page.matching !== page.total ? ' matching (' + num(page.total) + ' in all)' : ''),
      () => { q.offset = Math.max(0, q.offset - PAGE); load(); }, () => { q.offset += PAGE; load(); });
  }

  async function doExport(fmt, button) {
    busy = true; button.disabled = true;
    D.setStatus('Making the file ...', false, 'busy');
    try {
      const name = await save('/style/export', { select: Array.from(picked), format: fmt, name: exportName.trim() || undefined, include_inline: showInline },
        fmt === 'tps' ? 'Preferences_palettes.tps' : 'palettes.style.json');
      D.setStatus('Saved ' + name + ' with ' + D.plural(picked.size, 'palette') + '.' + (fmt === 'tps'
        ? ' It is a new file: it never replaces your Preferences.tps. Keep a backup of yours, copy this one into My Tableau Repository yourself and restart Tableau Desktop.' : ''), false, 'ok');
    } catch (e) { D.fail(e, 'Nothing was saved'); }
    busy = false; button.disabled = !picked.size;
  }

  function exportBlock() {
    const box = D.el('div', 'lib-export');
    const nameWrap = D.el('label', 'lib-field');
    nameWrap.append(D.el('span', '', 'Style file name (optional)'));
    const nm = D.el('input', 'field'); nm.id = 'styName'; nm.type = 'text'; nm.maxLength = 120; nm.value = exportName;
    nm.addEventListener('input', () => { exportName = nm.value; });
    nameWrap.appendChild(nm);
    const go = D.el('button', 'btn primary', 'Export style file'); go.type = 'button'; go.id = 'styExport';
    go.disabled = !picked.size || busy;
    go.addEventListener('click', () => doExport('style', go));
    const tps = D.el('button', 'btn', 'Export as Preferences.tps'); tps.type = 'button'; tps.id = 'styExportTps';
    tps.disabled = !picked.size || busy;
    tps.addEventListener('click', () => doExport('tps', tps));
    box.append(nameWrap, go, tps);
    if (showInline) box.appendChild(D.el('p', 'note', 'Colour ramps are exported as named palettes. The sheets keep their own ramps and nothing is recoloured; settings of a sheet’s colour legend (reverse, steps, centre) are not part of a palette. Not opened in Tableau.'));
    box.appendChild(D.el('p', 'note', 'Both are saved by the browser and nothing is written on the machine that runs py-tbparse. The .tps is a new file called Preferences_palettes.tps for your Tableau Repository: this page never replaces your own Preferences.tps.'));
    return box;
  }

  function sectionOne() {
    const sec = D.el('section', 'lib-card'); sec.setAttribute('aria-labelledby', 'styH1');
    const h = D.el('h2', '', 'Palettes in this workbook'); h.id = 'styH1';
    sec.append(h, D.el('p', 'note', 'Custom colour palettes stored in the workbook’s preferences. Tick the ones to export. Colour ramps written inside sheets can be listed too (below).'));
    const bar = D.el('div', 'lib-filters');
    bar.setAttribute('role', 'group'); bar.setAttribute('aria-label', 'Filter the list');
    const text = D.el('input', 'field'); text.id = 'styText'; text.type = 'search'; text.value = q.text;
    text.placeholder = 'Search palette names'; text.setAttribute('aria-label', 'Search palette names');
    text.addEventListener('input', () => {
      clearTimeout(timer);
      timer = setTimeout(() => { q.text = text.value.trim(); q.offset = 0; load(); }, 250);
    });
    bar.appendChild(text);
    const inlineWrap = D.el('label', 'sty-inline');
    const inlineBox = D.el('input'); inlineBox.type = 'checkbox'; inlineBox.id = 'styInline'; inlineBox.checked = showInline;
    inlineWrap.append(inlineBox, D.el('span', '', ' Also list the colour ramps inside sheets'));
    inlineBox.addEventListener('change', () => toggleInline(inlineBox.checked));
    bar.appendChild(inlineWrap);
    const count = D.el('p', 'note', inlineCount()); count.id = 'styInlineCount'; count.setAttribute('aria-live', 'polite');
    sec.append(bar, count, checkBlock(), selectionBar(), palettesTable(), entriesPager(), exportBlock());
    return sec;
  }

  // ---- section 2: add palettes from a file ----
  function planSummary() {
    const parts = [];
    [['add', 'to add'], ['rename', 'to add renamed'], ['replace', 'to replace'], ['skip-identical', 'already there'],
     ['skip', 'skipped for a clash'], ['fail', 'in a clash'], ['invalid', 'cannot be used']].forEach(([k, t]) => {
      if (plan.counts[k]) parts.push(num(plan.counts[k]) + ' ' + t);
    });
    return parts.length ? parts.join(', ') : 'Nothing to add.';
  }

  function clashTable() {
    const wrap = D.el('div', 'lib-table-wrap');
    const t = D.el('table', 'lib-table'); t.id = 'styClashes';
    t.appendChild(D.el('caption', 'sr-only', 'Palettes that clash with a palette already in the workbook'));
    const head = D.el('thead'); const hr = D.el('tr');
    ['Palette in the file', 'What happens'].forEach((h) => { const th = D.el('th', '', h); th.scope = 'col'; hr.appendChild(th); });
    head.appendChild(hr);
    const body = D.el('tbody');
    plan.clashes.forEach((r) => {
      const tr = D.el('tr'); tr.dataset.action = r.action;
      tr.appendChild(D.el('td', 'lib-name', r.name));
      let what = ACTION_TEXT[r.action];
      if (r.action === 'rename') what = 'Added as ' + r.target_name;
      else if (r.action === 'fail') what = 'Stops the import: a palette with this name and other colours is already there';
      tr.appendChild(D.el('td', '', what));
      body.appendChild(tr);
    });
    t.append(head, body); wrap.appendChild(t);
    return wrap;
  }

  function planTable() {
    const wrap = D.el('div', 'lib-table-wrap');
    const t = D.el('table', 'lib-table'); t.id = 'styPlan';
    t.appendChild(D.el('caption', 'sr-only', 'What adding the palettes does, palette by palette'));
    const head = D.el('thead'); const hr = D.el('tr');
    ['Palette', 'Colours', 'Action', 'Why'].forEach((h) => { const th = D.el('th', '', h); th.scope = 'col'; hr.appendChild(th); });
    head.appendChild(hr);
    const body = D.el('tbody');
    plan.rows.forEach((r) => {
      const tr = D.el('tr'); tr.dataset.action = r.action;
      const nm = D.el('td', 'lib-name'); nm.appendChild(D.el('div', '', r.name || '(no name)'));
      nm.appendChild(D.el('div', 'lib-sub', TYPE_TEXT[r.type] || r.type || ''));
      tr.appendChild(nm);
      const cc = D.el('td', 'sty-colours');
      if (r.colors.length) cc.appendChild(chips(r.colors, r.n_colors, r.name || 'palette'));
      tr.appendChild(cc);
      const stopped = plan.blocked && (r.action === 'add' || r.action === 'rename' || r.action === 'replace');
      tr.appendChild(D.el('td', 'lib-action', stopped ? 'Not added (import stops)' : (ACTION_TEXT[r.action] || r.action)));
      tr.appendChild(D.el('td', 'lib-why', r.reason || ''));
      body.appendChild(tr);
    });
    t.append(head, body); wrap.appendChild(t);
    return wrap;
  }

  function planPager() {
    return pager(plan, 'styPlan', (last) => 'Plan rows ' + num(plan.offset + 1) + '–' + num(last) + ' of ' + num(plan.total),
      () => { planOffset = Math.max(0, planOffset - PAGE); loadPlan(); }, () => { planOffset += PAGE; loadPlan(); });
  }

  function policyBlock() {
    const fs = D.el('fieldset', 'lib-policy'); fs.id = 'stylePolicy';
    fs.appendChild(D.el('legend', '', 'If a palette with the same name and other colours is already there'));
    POLICIES.forEach(([v, title, text]) => {
      const row = D.el('label', 'lib-radio');
      const r = D.el('input'); r.type = 'radio'; r.name = 'styPolicy'; r.value = v; r.checked = policy === v;
      r.addEventListener('change', () => { policy = v; planOffset = 0; loadPlan(); });
      const t = D.el('span', ''); t.append(D.el('strong', '', title), D.el('span', 'lib-sub', text));
      row.append(r, t); fs.appendChild(row);
    });
    return fs;
  }

  function fileBlock() {
    const box = D.el('div', 'lib-file');
    const pick = D.el('label', 'btn'); pick.setAttribute('for', 'styFile');
    pick.textContent = file ? 'Choose another palette file' : 'Choose a palette file';
    const input = D.el('input'); input.type = 'file'; input.id = 'styFile'; input.accept = '.json,.tps,application/json,text/xml';
    input.className = 'sr-only';
    input.addEventListener('change', () => { if (input.files && input.files[0]) upload(input.files[0]); });
    input.addEventListener('focus', () => pick.classList.add('focus'));
    input.addEventListener('blur', () => pick.classList.remove('focus'));
    box.append(pick, input);
    if (file) {
      const info = D.el('p', 'lib-loaded'); info.id = 'styLoaded';
      info.append(D.el('strong', '', file.file), ': ' + D.plural(file.palettes, 'palette') +
        (file.invalid ? ', ' + file.invalid + ' not usable' : ''));
      box.appendChild(info);
      if (file.problems && file.problems.length) {
        const ul = D.el('ul', 'sty-problems'); ul.id = 'styFileProblems';
        file.problems.slice(0, 10).forEach((t) => ul.appendChild(D.el('li', '', t)));
        box.appendChild(ul);
      }
    } else {
      box.appendChild(D.el('p', 'note', 'A *.style.json file made by Export (or py-tbparse style export), or a Preferences.tps, up to ' + MAX_FILE_MB + ' MB.'));
    }
    return box;
  }

  function sectionTwo() {
    const sec = D.el('section', 'lib-card'); sec.setAttribute('aria-labelledby', 'styH2');
    const h = D.el('h2', '', 'Add palettes from a file'); h.id = 'styH2';
    sec.append(h, D.el('p', 'note', 'You get a new workbook to download. The open workbook is not changed, and no file is written on the machine that runs py-tbparse. Palettes only appear in the colour picker; no mark changes colour.'));
    sec.appendChild(fileBlock());
    if (!file) return sec;
    sec.appendChild(policyBlock());
    const out = D.el('div', 'lib-plan'); out.id = 'styPlanBox'; out.setAttribute('aria-live', 'polite');
    if (plan && plan.error) {
      const e = D.el('p', 'lib-problem', plan.error); e.id = 'styPlanError'; out.appendChild(e);
    } else if (plan) {
      const sum = D.el('p', 'lib-plan-line'); sum.id = 'styPlanSummary';
      sum.append(D.el('strong', '', plan.blocked ? 'Stopped: ' : 'Plan: '),
        plan.blocked ? D.plural(plan.counts.fail, 'palette') + ' with a name already used and other colours. ' + planSummary() : planSummary());
      sum.dataset.blocked = plan.blocked ? 'true' : 'false';
      out.appendChild(sum);
      if (plan.clash_count) {
        out.appendChild(D.el('h3', '', D.plural(plan.clash_count, 'clash') + (plan.clash_count > plan.clashes.length ? ' (first ' + plan.clashes.length + ' shown)' : '')));
        out.appendChild(clashTable());
      } else {
        out.appendChild(D.el('p', 'note', 'No palette in the file clashes with one in the workbook.'));
      }
      out.appendChild(D.el('h3', '', 'All palettes in the file'));
      out.append(planTable(), planPager());
    } else {
      out.appendChild(D.el('p', 'note', 'Checking ...'));
    }
    sec.appendChild(out);
    const go = D.el('button', 'btn primary', 'Download new workbook'); go.type = 'button'; go.id = 'styAdd';
    go.disabled = busy || !plan || !!plan.error || !!plan.blocked || !plan.will_add;
    go.addEventListener('click', async () => {
      busy = true; go.disabled = true;
      D.setStatus('Adding the palettes ...', false, 'busy');
      try {
        const name = await save('/style/add', { on_clash: policy }, 'workbook_palettes.twb');
        D.setStatus('Saved ' + name + ': ' + D.plural(plan.will_add, 'palette') + ' added to the colour picker. The open workbook is unchanged. Open the copy in Tableau before you rely on it.', false, 'ok');
      } catch (e) { D.fail(e, 'Nothing was saved'); }
      busy = false; go.disabled = false;
    });
    const row = D.el('div', 'lib-go');
    row.appendChild(go);
    if (plan && !plan.error && !plan.blocked && !plan.will_add) row.appendChild(D.el('span', 'note', 'There is nothing to add.'));
    if (plan && plan.blocked) row.appendChild(D.el('span', 'note', 'Choose Skip, Rename or Replace above to go on.'));
    sec.appendChild(row);
    return sec;
  }

  // ---- section 3: fonts and dashboard formats ----
  const FORMAT_GROUPS = {
    'fonts': 'Fonts', 'workbook_rules': 'Workbook rules', 'dashboard': 'Dashboard roles',
    'dashboard_rules': 'Dashboard rules', 'sheet_defaults': 'Sheet defaults', 'title_runs': 'Title runs',
  };
  const FORMAT_ACTIONS = {
    'add': 'Add', 'same': 'Same, nothing to do', 'skip': 'Keep what the workbook has', 'force': 'Replace',
    'unsupported': 'Not written, not supported yet', 'no-target': 'No place for it in this workbook', 'fail': 'Clash, stops the download',
  };
  const SCOPE_CHOICES = [['workbook', 'Workbook'], ['dashboards', 'Dashboards'], ['sheets', 'Sheets'], ['titles', 'Titles (fonts of the titles only, never their text)']];
  const HEX = /^#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?$/;

  function valueCell(v) {
    const td = D.el('td', 'fmt-value');
    if (HEX.test(v)) {
      const chip = D.el('span', 'sty-chip fmt-chip'); chip.style.background = v; chip.setAttribute('aria-hidden', 'true');
      td.appendChild(chip);
    }
    td.appendChild(D.el('code', '', v));
    return td;
  }

  function formatsTable() {
    const wrap = D.el('div', 'lib-table-wrap');
    const t = D.el('table', 'lib-table'); t.id = 'fmtTable';
    t.appendChild(D.el('caption', 'sr-only', 'Fonts and formats found in this workbook'));
    const head = D.el('thead'); const hr = D.el('tr');
    ['Where', 'Setting', 'Value', 'Note'].forEach((h) => { const th = D.el('th', '', h); th.scope = 'col'; hr.appendChild(th); });
    head.appendChild(hr);
    const body = D.el('tbody');
    let last = null;
    fmt.rows.forEach((r) => {
      if (r.section !== last) {
        last = r.section;
        const g = D.el('tr', 'fmt-group'); const th = D.el('th', '', FORMAT_GROUPS[r.section] || r.section);
        th.colSpan = 4; th.scope = 'colgroup'; g.appendChild(th); body.appendChild(g);
      }
      const tr = D.el('tr');
      tr.appendChild(D.el('td', 'lib-name', r.where));
      tr.appendChild(D.el('td', '', r.attr + (r.scope ? ' (' + r.scope + ')' : '')));
      tr.appendChild(valueCell(r.value));
      tr.appendChild(D.el('td', 'lib-why', r.note || ''));
      body.appendChild(tr);
    });
    t.append(head, body); wrap.appendChild(t);
    return wrap;
  }

  function formatsPager() {
    if (!fmt.matching) return D.el('div', 'lib-pager');
    return pager(fmt, 'fmt', (last) => 'Showing ' + num(fmt.offset + 1) + '–' + num(last) + ' of ' + num(fmt.matching) +
      (fmt.matching !== fmt.total ? ' matching (' + num(fmt.total) + ' in all)' : ''),
      () => { fmtQ.offset = Math.max(0, fmtQ.offset - PAGE); loadFormats(); }, () => { fmtQ.offset += PAGE; loadFormats(); });
  }

  async function doFormatExport(button) {
    busy = true; button.disabled = true;
    D.setStatus('Making the file ...', false, 'busy');
    try {
      const name = await save('/style/format-export', { name: fmtName.trim() || undefined }, 'formats.style.json');
      D.setStatus('Saved ' + name + '. It holds fonts and formats, not the workbook.', false, 'ok');
    } catch (e) { D.fail(e, 'Nothing was saved'); }
    busy = false; button.disabled = false;
  }

  function formatsList() {
    const box = D.el('div', 'fmt-list');
    const h = D.el('h3', '', 'What this workbook has');
    box.appendChild(h);
    if (!fmt) { box.appendChild(D.el('p', 'note', 'Reading the formats ...')); return box; }
    if (!fmt.total) {
      box.appendChild(D.el('p', 'lib-empty', 'No fonts or formats are stored in this workbook. Tableau keeps its defaults in the application, so there is nothing to read.'));
      return box;
    }
    const bar = D.el('div', 'lib-filters');
    bar.setAttribute('role', 'group'); bar.setAttribute('aria-label', 'Filter the formats');
    const text = D.el('input', 'field'); text.id = 'fmtText'; text.type = 'search'; text.value = fmtQ.text;
    text.placeholder = 'Search formats'; text.setAttribute('aria-label', 'Search formats');
    text.addEventListener('input', () => {
      clearTimeout(timer);
      timer = setTimeout(() => { fmtQ.text = text.value.trim(); fmtQ.offset = 0; loadFormats(); }, 250);
    });
    bar.appendChild(text);
    box.append(bar, formatsTable(), formatsPager());
    if (fmt.mixed.length) {
      const d = D.el('details', 'fmt-mixed'); d.id = 'fmtMixed';
      d.appendChild(D.el('summary', '', D.plural(fmt.mixed.length, 'role') + ' with more than one value (the most frequent is shown)'));
      const ul = D.el('ul', 'sty-problems'); fmt.mixed.forEach((t) => ul.appendChild(D.el('li', '', t)));
      d.appendChild(ul); box.appendChild(d);
    }
    const ex = D.el('div', 'lib-export');
    const nameWrap = D.el('label', 'lib-field');
    nameWrap.append(D.el('span', '', 'Style file name (optional)'));
    const nm = D.el('input', 'field'); nm.id = 'fmtName'; nm.type = 'text'; nm.maxLength = 120; nm.value = fmtName;
    nm.addEventListener('input', () => { fmtName = nm.value; });
    nameWrap.appendChild(nm);
    const go = D.el('button', 'btn', 'Download as style file'); go.type = 'button'; go.id = 'fmtExport'; go.disabled = busy;
    go.addEventListener('click', () => doFormatExport(go));
    ex.append(nameWrap, go);
    box.appendChild(ex);
    return box;
  }

  function formatScopes() {
    return SCOPE_CHOICES.map((c) => c[0]).filter((k) => fmtScopes[k]);
  }

  function formatOptions() {
    const box = D.el('div', 'fmt-options');
    const fs = D.el('fieldset', 'lib-policy'); fs.id = 'fmtScopes';
    fs.appendChild(D.el('legend', '', 'What to apply'));
    SCOPE_CHOICES.forEach(([k, title]) => {
      const row = D.el('label', 'lib-radio');
      const c = D.el('input'); c.type = 'checkbox'; c.id = 'fmtScope-' + k; c.checked = !!fmtScopes[k];
      c.addEventListener('change', () => { fmtScopes[k] = c.checked; fplanOffset = 0; loadFormatPlan(); });
      row.append(c, D.el('span', '', title)); fs.appendChild(row);
    });
    const pol = D.el('fieldset', 'lib-policy'); pol.id = 'fmtPolicy';
    pol.appendChild(D.el('legend', '', 'If the workbook already has a format with another value'));
    const f = D.el('label', 'lib-radio');
    const fc = D.el('input'); fc.type = 'checkbox'; fc.id = 'fmtForce'; fc.checked = fmtForce;
    fc.addEventListener('change', () => {
      fmtForce = fc.checked; if (fmtForce) fmtClash = 'skip';
      fplanOffset = 0; loadFormatPlan();
    });
    const ft = D.el('span', ''); ft.append(D.el('strong', '', 'Replace formats the workbook already has (--force)'),
      D.el('span', 'lib-sub', 'Off by default: a format the workbook already sets is kept, even when it is only Tableau’s default.'));
    f.append(fc, ft); pol.appendChild(f);
    [['skip', 'Keep them and go on (default)'], ['fail', 'Stop and list them']].forEach(([v, title]) => {
      const row = D.el('label', 'lib-radio');
      const r = D.el('input'); r.type = 'radio'; r.name = 'fmtClash'; r.value = v; r.checked = fmtClash === v;
      r.disabled = fmtForce;
      r.addEventListener('change', () => { fmtClash = v; fplanOffset = 0; loadFormatPlan(); });
      row.append(r, D.el('span', '', title)); pol.appendChild(row);
    });
    box.append(fs, pol);
    return box;
  }

  function formatPlanSummary() {
    const parts = [];
    [['add', 'to add'], ['force', 'to replace'], ['same', 'already the same'], ['skip', 'kept as they are'],
     ['fail', 'in a clash'], ['unsupported', 'not supported yet'], ['no-target', 'with no place'],
    ].forEach(([k, t]) => { if (fplan.counts[k]) parts.push(num(fplan.counts[k]) + ' ' + t); });
    return parts.length ? parts.join(', ') : 'Nothing to apply.';
  }

  function formatPlanTable() {
    const wrap = D.el('div', 'lib-table-wrap');
    const t = D.el('table', 'lib-table'); t.id = 'fmtPlan';
    t.appendChild(D.el('caption', 'sr-only', 'What applying the formats does, format by format'));
    const head = D.el('thead'); const hr = D.el('tr');
    ['Where', 'Setting', 'Now', 'New', 'Action', 'Why'].forEach((h) => { const th = D.el('th', '', h); th.scope = 'col'; hr.appendChild(th); });
    head.appendChild(hr);
    const body = D.el('tbody');
    fplan.rows.forEach((r) => {
      const tr = D.el('tr'); tr.dataset.action = r.action;
      const nm = D.el('td', 'lib-name'); nm.appendChild(D.el('div', '', r.where));
      nm.appendChild(D.el('div', 'lib-sub', r.scope + (r.target && r.target !== r.scope ? ': ' + r.target : '')));
      tr.appendChild(nm);
      tr.appendChild(D.el('td', '', r.attr));
      tr.appendChild(valueCell(r.current === '' ? 'none' : String(r.current)));
      tr.appendChild(valueCell(String(r.new)));
      tr.appendChild(D.el('td', 'lib-action', FORMAT_ACTIONS[r.action] || r.action));
      tr.appendChild(D.el('td', 'lib-why', r.reason || ''));
      body.appendChild(tr);
    });
    t.append(head, body); wrap.appendChild(t);
    return wrap;
  }

  function sectionThree() {
    const sec = D.el('section', 'lib-card'); sec.setAttribute('aria-labelledby', 'styH3');
    const h = D.el('h2', '', 'Formatting'); h.id = 'styH3';
    sec.append(h, D.el('p', 'note', 'Fonts, workbook rules and dashboard formats. Adds or changes formats; recolours no marks; not opened in Tableau. You get a new workbook to download: the open workbook is not changed and no file is written on the machine that runs py-tbparse.'));
    sec.appendChild(formatsList());
    sec.appendChild(D.el('h3', '', 'Apply from a file'));
    if (!file) {
      sec.appendChild(D.el('p', 'note', 'Choose a *.style.json file with formatting in the card above (Add palettes from a file); the same file block serves both cards.'));
      return sec;
    }
    if (!file.has_formatting) {
      const n = D.el('p', 'note', file.file + ' holds palettes only, no formatting. Choose a *.style.json made by Download as style file (or py-tbparse style extract).');
      n.id = 'fmtNone'; sec.appendChild(n);
      return sec;
    }
    sec.appendChild(formatOptions());
    const out = D.el('div', 'lib-plan'); out.id = 'fmtPlanBox'; out.setAttribute('aria-live', 'polite');
    if (!formatScopes().length) {
      out.appendChild(D.el('p', 'note', 'Choose at least one thing to apply.'));
    } else if (fplan && fplan.error) {
      const e = D.el('p', 'lib-problem', fplan.error); e.id = 'fmtPlanError'; out.appendChild(e);
    } else if (fplan) {
      const sum = D.el('p', 'lib-plan-line'); sum.id = 'fmtPlanSummary';
      sum.append(D.el('strong', '', fplan.blocked ? 'Stopped: ' : 'Plan: '), formatPlanSummary());
      sum.dataset.blocked = fplan.blocked ? 'true' : 'false';
      out.appendChild(sum);
      if (fplan.blocked) out.appendChild(D.el('p', 'lib-problem', 'The download is off because some formats already have another value. Choose Keep them, or replace them, to go on.'));
      if (fplan.boilerplate_kept) out.appendChild(D.el('p', 'note', fplan.boilerplate_kept + ' of the kept formats are values Tableau writes by default (margin 4, no border); Replace formats the workbook already has replaces them.'));
      fplan.warnings.forEach((w) => out.appendChild(D.el('p', 'note', w)));
      out.append(formatPlanTable(), pager(fplan, 'fmtPlan', (last) => 'Plan rows ' + num(fplan.offset + 1) + '–' + num(last) + ' of ' + num(fplan.total),
        () => { fplanOffset = Math.max(0, fplanOffset - PAGE); loadFormatPlan(); }, () => { fplanOffset += PAGE; loadFormatPlan(); }));
    } else {
      out.appendChild(D.el('p', 'note', 'Checking ...'));
    }
    sec.appendChild(out);
    const go = D.el('button', 'btn primary', 'Download new workbook'); go.type = 'button'; go.id = 'fmtApply';
    go.disabled = busy || !fplan || !!fplan.error || !!fplan.blocked || !fplan.will_apply || !formatScopes().length;
    go.addEventListener('click', async () => {
      busy = true; go.disabled = true;
      D.setStatus('Applying the formats ...', false, 'busy');
      try {
        const name = await save('/style/format-apply', { scopes: formatScopes(), force: fmtForce, on_clash: fmtClash }, 'workbook_styled.twb');
        D.setStatus('Saved ' + name + ': ' + D.plural(fplan.will_apply, 'format') + ' added or changed. The open workbook is unchanged. Schema-valid, not opened in Tableau: open the copy in Tableau before you rely on it.', false, 'ok');
      } catch (e) { D.fail(e, 'Nothing was saved'); }
      busy = false; go.disabled = false;
    });
    const row = D.el('div', 'lib-go');
    row.appendChild(go);
    if (fplan && !fplan.error && !fplan.blocked && !fplan.will_apply) row.appendChild(D.el('span', 'note', 'There is nothing to add or replace.'));
    sec.appendChild(row);
    return sec;
  }

  async function loadFormats() {
    const mine = ++fmtReq;
    const p = new URLSearchParams();
    if (fmtQ.text) p.set('q', fmtQ.text);
    p.set('offset', String(fmtQ.offset)); p.set('limit', String(PAGE));
    try {
      const data = await D.fetchJSON('/style/formats?' + p.toString());
      if (mine !== fmtReq) return;
      fmt = data;
    } catch (e) {
      if (mine !== fmtReq) return;
      fmt = { total: 0, matching: 0, offset: 0, rows: [], mixed: [] };
      D.fail(e);
    }
    draw();
  }

  async function loadFormatPlan() {
    const mine = ++fplanReq;
    fplan = null;
    draw();
    if (!file || !file.has_formatting || !formatScopes().length) return;
    try {
      const res = await fetch('/style/format-plan', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ scopes: formatScopes(), force: fmtForce, on_clash: fmtClash, offset: fplanOffset, limit: PAGE }) });
      const data = await res.json();
      if (mine !== fplanReq) return;
      fplan = res.ok ? data : { error: data.error || res.statusText };
    } catch (e) {
      if (mine !== fplanReq) return;
      fplan = { error: String(e.message || e) };
    }
    draw();
  }

  function draw(focusId) {
    if (!page) return;               // the palette list is the first thing drawn; the other cards wait for it
    const wrap = D.$('tableWrap');
    const active = focusId || (document.activeElement && wrap.contains(document.activeElement) ? document.activeElement.id : '');
    const caret = (active === 'styText' || active === 'fmtText' || active === 'fmtName') ? document.activeElement.selectionStart : null;
    const panel = D.el('div', 'lib');
    panel.append(sectionOne(), sectionTwo(), sectionThree());
    D.labelCells(panel);
    wrap.innerHTML = '';
    wrap.appendChild(panel);
    if (active) {
      const node = document.getElementById(active);
      if (node && !node.disabled) {
        node.focus();
        if (caret !== null && node.setSelectionRange) { try { node.setSelectionRange(caret, caret); } catch (e) { /* not a text box */ } }
      }
    }
  }

  async function load() {
    const mine = ++req;
    try {
      const data = await D.fetchJSON(listUrl(false));
      if (mine !== req) return;
      page = data;
      if (showInline && data.inline_found !== null && data.inline_found !== undefined) inlineFound = data.inline_found;
      D.$('meta').textContent = data.matching === data.total ? D.plural(data.total, 'palette') : num(data.matching) + ' of ' + num(data.total) + ' palettes';
      draw();
      D.$('announce').textContent = 'Styles: ' + D.plural(data.matching, 'palette') + ' listed';
      if (file && !plan) loadPlan();
    } catch (e) {
      if (mine !== req) return;
      q = fresh(); page = null;
      D.fail(e);
    }
  }

  async function loadPlan() {
    const mine = ++planReq;
    plan = null;
    draw();
    try {
      const res = await fetch('/style/plan', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ on_clash: policy, offset: planOffset, limit: PAGE }) });
      const data = await res.json();
      if (mine !== planReq) return;
      plan = res.ok ? data : { error: data.error || res.statusText };
    } catch (e) {
      if (mine !== planReq) return;
      plan = { error: String(e.message || e) };
    }
    draw();
  }

  function upload(f) {
    if (f.size > MAX_FILE_MB * 1024 * 1024) {
      D.setStatus('That didn’t work: ' + f.name + ' is ' + Math.round(f.size / 1024) + ' KB; a palette file can be at most ' + MAX_FILE_MB + ' MB.', true);
      return;
    }
    D.setStatus('Reading ' + f.name + ' ...', false, 'busy');
    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/style/upload');
    xhr.setRequestHeader('Content-Type', 'application/octet-stream');
    xhr.setRequestHeader('X-Filename', encodeURIComponent(f.name));
    xhr.onerror = () => D.fail(new Error('the upload did not go through'), 'Nothing was added');
    xhr.onload = () => {
      let data = {};
      try { data = JSON.parse(xhr.responseText); } catch (e) { /* not JSON */ }
      if (xhr.status >= 200 && xhr.status < 300) {
        file = data.file; plan = null; planOffset = 0; fplan = null; fplanOffset = 0;
        D.setStatus('Read ' + f.name + '. Check the plan before you download.', false, 'ok');
        loadPlan();
        if (file.has_formatting) loadFormatPlan();
      } else {
        D.fail(new Error(data.error || xhr.statusText), 'Nothing was added');
      }
    };
    xhr.send(f);
  }

  // Called by app.js when the Styles view is chosen; resolves once the list is on the page.
  async function render() {
    D.$('exportLink').hidden = true;
    if (!file) {
      try { const st = await D.fetchJSON('/style/state'); file = st.file; inlineFound = st.inline_found; } catch (e) { /* the list reports its own errors */ }
    } else if (inlineFound === null) {
      try { inlineFound = (await D.fetchJSON('/style/state')).inline_found; } catch (e) { /* optional */ }
    }
    await Promise.all([load(), loadFormats()]);
    if (file && !plan) loadPlan();
    if (file && file.has_formatting && !fplan) loadFormatPlan();
  }

  window.StylesView = { init: init, render: render, reset: reset, pageSize: PAGE };
})();
