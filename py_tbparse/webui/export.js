// The Export page: the open workbook as one zip (tables as CSV and JSON, a data dictionary, the audit findings and
// a manifest; see export.py). The server builds the zip into a temporary file and streams it; this page points
// a hidden frame at it after the person has ticked the confirm box and shows "Building ..." while it waits; the
// browser itself saves the stream. Nothing is stored in the browser. Everything is inside one function so no name here can clash
// with app.js, which passes in its helpers (init) and calls render and reset.
(function () {
  'use strict';

  const DOCS = 'https://github.com/DDSNA/py-tbparse/blob/main/docs/gui.md#export';
  const CAVEATS = [
    'Titles, field and table names, formulas and the user names inside them, parameter values and text boxes are kept as they are.',
    'Custom and initial SQL becomes SELECT 1, so the audit in the zip differs from the audit of the original workbook (for example, SQL rules no longer fire).',
    'Sanitizing is a clean-up, not a guarantee: review the files before you share them.',
  ];

  let D = null;                      // helpers from app.js: $, el, setStatus, fetchJSON, fail, plural
  let info = null;                   // {name, zip_name, tables, rows, approx_bytes} for the open workbook
  let confirmed = false;
  let sanitize = false;
  let phase = 'idle';                // idle | building | started | error
  let message = '';                  // the text of the error, or of the success line
  let req = 0;                       // the newest render
  let gen = 0;                       // changes when another workbook is opened: an old download then says nothing

  function init(helpers) { D = helpers; }
  function reset() { stop(); info = null; confirmed = false; sanitize = false; phase = 'idle'; message = ''; req++; gen++; }

  // "about 12 KB", "about 3.4 MB": a rough size, so one significant digit more than a round number is plenty.
  function about(bytes) {
    if (bytes < 1024 * 100) return 'about ' + Math.max(1, Math.round(bytes / 1024)) + ' KB';
    if (bytes < 1024 * 1024 * 10) return 'about ' + (bytes / 1048576).toFixed(1) + ' MB';
    return 'about ' + Math.round(bytes / 1048576) + ' MB';
  }

  function checkbox(id, text, checked, onChange) {
    const label = D.el('label', 'check');
    const box = D.el('input');
    box.type = 'checkbox'; box.id = id; box.checked = checked;
    box.addEventListener('change', () => onChange(box.checked));
    label.append(box, D.el('span', '', text));
    return label;
  }

  function list(items) {
    const ul = D.el('ul', 'export-list');
    items.forEach((t) => ul.appendChild(D.el('li', '', t)));
    return ul;
  }

  function card(title, id) {
    const c = D.el('section', 'lib-card');
    c.setAttribute('aria-labelledby', id);
    const h = D.el('h2', '', title);
    h.id = id;
    c.appendChild(h);
    return c;
  }

  function paint() {
    const wrap = D.$('tableWrap');
    const root = D.el('div', 'lib export');
    root.id = 'exportPage';

    const what = card('What is in the zip', 'exportWhatTitle');
    what.appendChild(D.el('p', 'note', 'One zip file with everything in this workbook that the other views show, as plain files you can open in Excel or load into another tool.'));
    what.appendChild(list([
      'tables/: every table of this workbook, one CSV file (UTF-8 with a BOM, so Excel reads it right) and one JSON file each. Empty tables are included.',
      'audit/: every audit finding, as CSV and JSON. The Audit view’s skipped rules do not apply here.',
      'dictionary.md: a data dictionary of the workbook, and README.md: what the files are.',
      'manifest.json: the tool version, the source file’s name, size and SHA-256, and the row count, columns and SHA-256 of every file.',
    ]));
    root.appendChild(what);

    const warn = card('Read this before you share it', 'exportWarnTitle');
    warn.classList.add('export-warn');
    const notice = D.el('p', '', 'The zip holds formulas, SQL, connection details, server names and file paths exactly as they are in the workbook. None of it is masked. Treat the zip like the workbook itself, and review it before it leaves your hands.');
    notice.id = 'exportNotice';
    warn.appendChild(notice);
    const go = D.el('div', 'export-go');
    go.appendChild(checkbox('exportConfirm', 'I understand that the zip is not masked and I will review it before I share it.', confirmed, (on) => {
      confirmed = on; sync();
    }));
    warn.appendChild(go);
    root.appendChild(warn);

    const make = card('Download', 'exportMakeTitle');
    const nm = D.el('p', '', '');
    nm.id = 'exportFor';
    nm.append('Workbook: ', D.el('strong', '', info.name));
    make.appendChild(nm);
    const size = D.el('p', 'note', 'Size of the zip: ' + about(info.approx_bytes) + ' (' + D.plural(info.tables, 'table') + ', ' +
                      Number(info.rows).toLocaleString('en-US') + ' rows in all). It is a guess made before the zip is built.');
    size.id = 'exportSize';
    make.appendChild(size);
    make.appendChild(D.el('p', 'note', 'File name: ' + info.zip_name));
    make.appendChild(checkbox('exportSanitize', 'Sanitize first', sanitize, (on) => { sanitize = on; sync(); }));
    const cav = D.el('div', 'export-caveats');
    cav.id = 'exportCaveats';
    cav.appendChild(D.el('p', 'note', 'Sanitize first writes the zip from a cleaned copy of the workbook: user names and passwords, server, database and schema names, absolute folders, custom and initial SQL, extracts, comments and similar are taken out. What it does not do:'));
    cav.appendChild(list(CAVEATS));
    make.appendChild(cav);
    const row = D.el('div', 'lib-go');
    const btn = D.el('button', 'btn primary', 'Download zip');
    btn.type = 'button'; btn.id = 'exportGo';
    btn.addEventListener('click', download);
    row.appendChild(btn);
    const state = D.el('span', 'lib-count', '');
    state.id = 'exportState';
    state.setAttribute('role', 'status');
    row.appendChild(state);
    make.appendChild(row);
    const err = D.el('p', 'export-error', '');
    err.id = 'exportError';
    err.setAttribute('role', 'alert');
    make.appendChild(err);
    root.appendChild(make);

    const more = D.el('p', 'note');
    const a = D.el('a', '', 'What is in the export, in the docs');
    a.href = DOCS; a.target = '_blank'; a.rel = 'noopener noreferrer';
    more.append(a, '. The same zip comes from the command line later; this page is the only way for now.');
    root.appendChild(more);

    wrap.replaceChildren(root);
    sync();
  }

  // Set the parts that depend on the choices and the phase, without rebuilding the page (so focus stays).
  function sync() {
    const go = D.$('exportGo');
    if (!go) return;
    const building = phase === 'building';
    go.disabled = !confirmed || building;
    go.textContent = building ? 'Building ...' : 'Download zip';
    go.setAttribute('aria-busy', building ? 'true' : 'false');
    D.$('exportCaveats').hidden = !sanitize;
    D.$('exportState').textContent = building ? 'Building the zip. This can take a little while for a big workbook.'
      : phase === 'started' ? message : !confirmed ? 'Tick the box above to enable the download.' : '';
    const err = D.$('exportError');
    err.textContent = phase === 'error' ? message : '';
    err.hidden = phase !== 'error';
  }

  // The browser saves the zip itself: the page points a hidden frame at /export.zip, so the file streams to disk
  // and the page never holds it (it used to fetch the whole zip into memory as a blob). A navigation gives the page
  // no status, so two signals are used. The server sets a cookie holding the random token below when it starts
  // sending the zip: that is "the browser has the zip coming". An error answer (409, 400, 5xx) is not a download,
  // so it loads as a page in the frame, and the page reads its JSON and shows it. Nothing says when the saving
  // ends (the browser's own download list does), so the page never claims "done".
  const POLL_MS = 400;
  const GIVE_UP_MS = 15 * 60 * 1000;
  let frame = null;
  let timer = null;

  function newToken() {
    const bytes = new Uint8Array(12);
    (window.crypto || window.msCrypto).getRandomValues(bytes);
    return Array.from(bytes, (b) => (b % 36).toString(36)).join('');
  }

  function cookieHas(token) {
    return document.cookie.split(';').some((c) => c.trim() === 'tbparse-export-started=' + token);
  }

  function stop() {
    if (timer) { clearInterval(timer); timer = null; }
    if (frame) { frame.remove(); frame = null; }
    document.cookie = 'tbparse-export-started=; Path=/; Max-Age=0; SameSite=Strict';
  }

  function finish(mine, ok, text) {
    stop();
    if (mine !== gen) return;
    phase = ok ? 'started' : 'error';
    message = text;
    sync();
  }

  function download() {
    if (!confirmed || phase === 'building') return;
    stop();
    const mine = gen;
    const token = newToken();
    phase = 'building'; message = '';
    sync();
    const q = new URLSearchParams({confirm: '1', token: token});
    if (sanitize) q.set('sanitize', '1');
    const f = document.createElement('iframe');
    f.id = 'exportFrame';
    f.hidden = true;
    f.tabIndex = -1;
    f.setAttribute('aria-hidden', 'true');
    f.title = 'Export download';
    f.addEventListener('load', () => {
      if (f !== frame || cookieHas(token)) return;
      let text = '';
      try { text = f.contentDocument.body.innerText || ''; } catch (e) { /* not readable: wait for the cookie */ }
      if (!text.trim()) return;                  // a download opens no page: keep waiting for the cookie
      let msg = text.trim();
      try { msg = JSON.parse(text).error || msg; } catch (e) { /* not JSON: show the text */ }
      finish(mine, false, 'The export did not work: ' + msg);
    });
    frame = f;
    document.body.appendChild(f);
    const began = Date.now();
    timer = setInterval(() => {
      if (f !== frame) return;
      if (cookieHas(token)) {
        finish(mine, true, 'The zip is ready and your browser is saving ' + info.zip_name + '. Look in your downloads for it.');
      } else if (Date.now() - began > GIVE_UP_MS) {
        finish(mine, false, 'The export did not answer in time. Try again.');
      }
    }, POLL_MS);
    f.src = '/export.zip?' + q.toString();
  }

  async function render() {
    D.$('exportLink').hidden = true;
    const mine = ++req;
    if (!info) {
      try {
        const got = await D.fetchJSON('/export/info');
        if (mine !== req) return;
        info = got;
      } catch (e) {
        if (mine !== req) return;
        D.$('tableWrap').replaceChildren(D.el('p', 'export-error', 'The export page could not be opened: ' + e.message));
        D.$('meta').textContent = '';
        return;
      }
    }
    D.$('meta').textContent = 'Export of ' + info.name;
    paint();
  }

  window.ExportView = {init: init, render: render, reset: reset};
})();
