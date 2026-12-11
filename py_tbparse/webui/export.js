// The Export page: the open workbook as one zip (tables as CSV and JSON, a data dictionary, the audit findings and
// a manifest; see export.py). The server builds the zip into a temporary file and streams it; this page asks for
// it with a plain GET after the person has ticked the confirm box, shows "Building ..." while it waits, and
// saves the answer. Nothing is stored in the browser. Everything is inside one function so no name here can clash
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
  let phase = 'idle';                // idle | building | done | error
  let message = '';                  // the text of the error, or of the success line
  let req = 0;                       // the newest render
  let gen = 0;                       // changes when another workbook is opened: an old download then says nothing

  function init(helpers) { D = helpers; }
  function reset() { info = null; confirmed = false; sanitize = false; phase = 'idle'; message = ''; req++; gen++; }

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
      : phase === 'done' ? message : !confirmed ? 'Tick the box above to enable the download.' : '';
    const err = D.$('exportError');
    err.textContent = phase === 'error' ? message : '';
    err.hidden = phase !== 'error';
  }

  async function download() {
    if (!confirmed || phase === 'building') return;
    const mine = gen;
    phase = 'building'; message = '';
    sync();
    const q = new URLSearchParams({confirm: '1'});
    if (sanitize) q.set('sanitize', '1');
    try {
      const res = await fetch('/export.zip?' + q.toString());
      if (!res.ok) {
        let text = res.statusText;
        try { text = (await res.json()).error || text; } catch (e) { /* not JSON: keep the status text */ }
        throw new Error(text);
      }
      const blob = await res.blob();
      const named = /filename\*=UTF-8''([^;]+)/.exec(res.headers.get('Content-Disposition') || '');
      const link = document.createElement('a');
      link.href = URL.createObjectURL(blob);
      link.download = named ? decodeURIComponent(named[1]) : info.zip_name;
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(link.href), 10000);
      if (mine !== gen) return;
      phase = 'done';
      message = 'Downloaded ' + link.download + ' (' + Math.max(1, Math.round(blob.size / 1024)).toLocaleString('en-US') + ' KB).';
    } catch (e) {
      if (mine !== gen) return;
      phase = 'error';
      message = 'The export did not work: ' + e.message;
    }
    sync();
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
