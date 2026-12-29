// The Resume tab: a library of everything you could put on a resume, and saved resumes that pick from it.
import {$, h, put, api, toast, attempt, busy, popup, rich, S, loadState} from './app.js';

let B = null, R = null;     // library, and the open resume
const NOUN = {contact: 'contact detail', education: 'school', entries: 'entry', skills: 'skill group', text: 'paragraph'};
const KIND = {entries: 'Entries with bullets, such as leadership or awards', text: 'Plain text, such as a summary', skills: 'Labelled lists, such as languages'};
const section = id => B.sections.find(s => s.id === id);
const version = (i, id) => i.versions.find(v => v.id === id) || i.versions[0];
const live = () => location.hash.startsWith('#resume') && $('#build');

// A function, not a constant built with attempt(): app.js loads this file before its own helpers exist.
export function showBuilder() { return attempt(show)(); }
async function show() {
  await load(+localStorage.getItem('resume'));
  if (!location.hash.startsWith('#resume')) return;
  if (!B.resumes.length) return welcome();
  put($('#main'), h('div.build', {id: 'build'}, h('div.bl', {id: 'bl'}), h('div.bp', {}, h('div.row.bstat', {id: 'bstat', 'aria-live': 'polite'}), h('div.pv', {id: 'pv'}, h('div.empty', {style: 'margin:auto'}, 'The PDF preview appears here.')))));
  draw(); build();
}
async function load(id) {
  B = await api('builder');
  R = B.resumes.find(r => r.id === id) || B.resumes[0] || null;
}

// ------------------------------------------------------------- first visit and import
function welcome() {
  put($('#main'), h('div.page', {style: 'max-width:720px'}, h('h1', {}, 'Resume builder'),
    h('p', {}, 'Keep every experience, project and skill in one place, each with as many versions as you like. Then check what goes on each resume and watch the PDF update.'),
    h('section.panel', {style: 'margin-top:18px'}, h('h2', {}, 'Start from resumes you have'), importForm()),
    h('section.panel', {}, h('h2', {}, 'Start from scratch'), h('p.dim', {}, 'Begins with contact, education, experience, projects and skills sections for you to fill in.'),
      h('button', {onclick: attempt(async () => open((await api('builder/resumes', 'POST', {name: 'General'})).id))}, 'Start empty'))));
}
function importForm(done = () => {}) {
  const picked = new Set(B.imports.filter(r => r.kind === 'tex').map(r => r.id)), path = h('input', {placeholder: '~/github/resume', 'aria-label': 'Folder or .tex file'});
  const box = h('div');
  const drawBox = () => put(box, h('p.dim', {}, 'Each resume becomes a saved resume here. Entries they share are merged, and different wording is kept as versions. Your files are only read, never changed.'),
    B.imports.map(r => h('div.row', {style: 'padding:3px 0'}, h('label.check.grow', {}, h('input', {type: 'checkbox', disabled: r.kind !== 'tex', checked: picked.has(r.id), onchange: e => e.target.checked ? picked.add(r.id) : picked.delete(r.id)}), r.name),
      r.kind === 'tex' ? '' : [h('span.dim.sm', {}, 'Read as plain text'), h('button.small', {disabled: !S.tools.ai, title: S.tools.ai ? 'Sends this resume to Claude' : 'Needs a Claude API key', onclick: busy('Converting', async () => { await api(`resumes/${r.id}/convert`, 'POST'); r.kind = 'tex'; picked.add(r.id); await loadState(); setTimeout(drawBox); })}, 'Convert with Claude')])),
    h('p', {}, h('label.lab', {}, B.imports.length ? 'Or read LaTeX files from a folder' : 'Folder or .tex file', path)),
    B.imports.length ? '' : h('p.dim.sm', {}, 'For a PDF or Word resume, add it in ', h('a', {href: '#settings'}, 'Settings'), ' first, then come back.'),
    h('button.primary', {onclick: busy('Importing', async () => {
      const r = await api('builder/import', 'POST', {resumes: path.value.trim() ? [] : [...picked], path: path.value});
      done(); await open(r.resumes[0]);
      toast(`Added ${r.items} items and ${r.versions} extra versions. ${r.resumes.length} resume${r.resumes.length > 1 ? 's' : ''} ready.${r.skipped.length ? ` Skipped ${r.skipped.join(', ')}.` : ''}`);
    })}, 'Import'));
  drawBox();
  return box;
}
async function open(id) { localStorage.setItem('resume', id); await showBuilder(); }

// ------------------------------------------------------------- saving and preview
let saving = Promise.resolve(), timer, building = false, again = false;
/** Save the choices at once, and rebuild the PDF after a short pause. */
function changed(redraw = true) {
  const id = R.id, layout = structuredClone(R.layout);
  saving = saving.then(() => api('builder/resumes/' + id, 'PUT', {layout})).catch(e => toast(e.message));
  if (redraw) draw();
  clearTimeout(timer); timer = setTimeout(build, 500);
}
async function build() {
  if (building) { again = true; return; }
  building = true;
  const id = R.id;
  status(h('span.spin'), 'Building');
  try {
    await saving;
    const r = await api(`builder/resumes/${id}/build`, 'POST');
    if (live() && R.id === id && !again) {
      if (r.pdf) put($('#pv'), h('iframe', {src: `/api/builder/resumes/${id}/file.pdf?v=${Date.now()}#toolbar=0&navpanes=0&view=FitH`, title: 'Resume preview'}));
      else put($('#pv'), h('div.empty', {style: 'margin:auto'}, "LaTeX isn't installed, so there is no preview. Download the .tex file and open it in Overleaf, or run ", h('code', {}, 'jobboard doctor'), ' to see how to install it.'));
      const file = (ext, label) => h('a.btn', {href: `/api/builder/resumes/${id}/file.${ext}?download=true`}, label);
      status(r.pages > 1 ? h('span.bad', {}, `${r.pages} pages. Uncheck a few bullets.`) : r.pages ? h('span.dim', {title: r.tightened ? 'Your spacing or text size was reduced for this build' : ''}, r.tightened ? '1 page, tightened to fit' : '1 page') : '',
        h('span.right'), r.pdf ? file('pdf', 'Download PDF') : '', file('tex', '.tex'));
    }
  } catch (e) { if (live() && R.id === id) status(h('span.bad', {}, e.message)); }
  building = false;
  if (again) { again = false; if (live()) build(); }
}
const status = (...x) => { if ($('#bstat')) put($('#bstat'), ...x); };

// ------------------------------------------------------------- the checklist
function draw() {
  const el = $('#bl');
  if (!el) return;
  const top = el.scrollTop, key = document.activeElement?.dataset?.k;
  const st = R.layout.style, set = (k, v) => { st[k] = v; changed(); };
  const pick = (k, label, options) => h('label.row.tight.sm', {}, label, h('select', {'data-k': 'st' + k, onchange: e => set(k, k === 'size' ? +e.target.value : e.target.value)}, options.map(([v, t]) => h('option', {value: v, selected: st[k] === v}, t))));
  put(el, h('div.bbar', {},
      h('div.row', {}, h('select.rsel', {'aria-label': 'Resume', 'data-k': 'rsel', onchange: e => { localStorage.setItem('resume', e.target.value); R = B.resumes.find(r => r.id === +e.target.value); draw(); build(); }}, B.resumes.map(r => h('option', {value: r.id, selected: r === R}, r.name))),
        h('button', {onclick: newResume}, 'New'), h('button.plain', {onclick: renameResume}, 'Rename'), h('button.plain', {onclick: deleteResume}, 'Delete'), h('button.plain', {onclick: () => { const d = popup('Import resumes', importForm(() => d.close())); }}, 'Import')),
      h('div.row.styles', {}, pick('font', 'Font', [['sans', 'Source Sans'], ['classic', 'Computer Modern']]), pick('size', 'Size', [[10, '10 pt'], [11, '11 pt'], [12, '12 pt']]), pick('spacing', 'Spacing', [['compact', 'Compact'], ['normal', 'Normal'], ['roomy', 'Roomy']]),
        h('label.check.sm', {title: 'Tightens spacing, then text size. Never removes content.'}, h('input', {type: 'checkbox', 'data-k': 'stfit', checked: st.fit, onchange: e => set('fit', e.target.checked)}), 'Fit to one page'),
        h('label.check.sm', {title: 'Job scores use its skills, and tailoring can start from it and draw on your whole library'}, h('input', {type: 'checkbox', 'data-k': 'use', checked: R.used, onchange: attempt(useResume)}), 'Use for job matching and tailoring'))),
    R.layout.sections.map((sp, n) => drawSection(sp, n)),
    h('p', {}, h('button', {onclick: () => editSection()}, 'Add a section')));
  el.scrollTop = top;
  if (key) el.querySelector(`[data-k="${key}"]`)?.focus();
}
function mover(list, n, name, key, done = changed) {
  const go = d => { [list[n], list[n + d]] = [list[n + d], list[n]]; done(); };
  return h('span.mv', {}, h('button.plain', {'aria-label': `Move ${name} up`, 'data-k': key + 'u', disabled: !n, onclick: () => go(-1)}, '↑'), h('button.plain', {'aria-label': `Move ${name} down`, 'data-k': key + 'd', disabled: n === list.length - 1, onclick: () => go(1)}, '↓'));
}
function drawSection(sp, n) {
  const s = section(sp.id), on = sp.items.filter(p => p.on), off = sp.items.filter(p => !p.on);
  const move = {onMoved: () => { sp.items = [...on, ...off]; changed(); }};
  return h('section.bsec' + (sp.on ? '' : '.off'), {}, h('div.row', {}, h('input', {type: 'checkbox', checked: sp.on, 'data-k': 's' + s.id, 'aria-label': `Include ${s.name}`, onchange: e => { sp.on = e.target.checked; changed(); }}),
      h('h2.grow', {}, s.name, h('span.dim.sm.cnt', {}, s.items.length ? `${on.length} of ${s.items.length}` : '')),
      h('button.small', {onclick: () => editItem(s, null)}, `Add ${NOUN[s.kind]}`), h('button.small.plain', {'aria-label': `Edit section ${s.name}`, onclick: () => editSection(s)}, 'Edit section'), mover(R.layout.sections, n, s.name, 'sm' + s.id)),
    s.kind === 'contact' ? h('label.row', {style: 'margin:6px 0'}, h('span.dim.sm', {}, 'Name'), h('input.grow', {value: s.data.name || '', 'data-k': 'name', onchange: attempt(async e => { s.data.name = e.target.value.trim(); await saveSection(s); changed(false); })})) : '',
    on.map((p, k) => drawItem(s, sp, p, mover(on, k, title(s, item(s, p)), 'i' + p.id, move.onMoved))),
    off.length ? [on.length ? h('div.dim.sm.unused', {}, 'Not on this resume') : '', off.map(p => drawItem(s, sp, p, ''))] : '',
    s.items.length ? '' : h('p.dim.sm', {}, 'Nothing here yet.'));
}
const item = (s, p) => s.items.find(i => i.id === p.id);
const title = (s, i, v = i.versions[0]) => v.title || i.title || (s.kind === 'text' ? (v.bullets[0]?.text || 'Text').slice(0, 60) : s.kind === 'skills' ? 'Skills' : 'Untitled');
const saveSection = s => api('builder/sections/' + s.id, 'PUT', {name: s.name, kind: s.kind, data: s.data});

function drawItem(s, sp, p, mv) {
  const i = item(s, p), v = version(i, p.version), name = title(s, i, v);
  const flip = e => { p.on = e.target.checked; if (p.on) { sp.on = true; const rest = sp.items.filter(x => x !== p), at = rest.findLastIndex(x => x.on) + 1; rest.splice(at, 0, p); sp.items = rest; } changed(); };
  const toggle = b => e => { p.off = e.target.checked ? p.off.filter(x => x !== b.id) : [...p.off, b.id]; changed(); };
  const box = b => h('input', {type: 'checkbox', checked: !p.off.includes(b.id), 'data-k': 'b' + p.id + b.id, 'aria-label': 'Include ' + b.text.replaceAll('**', ''), onchange: toggle(b)});
  const left = v.bullets.filter(b => p.off.includes(b.id)).length;
  return h('div.entry' + (p.on ? '' : '.rest') + (s.kind === 'contact' ? '.slim' : ''), {}, h('div.row', {}, h('input', {type: 'checkbox', checked: p.on, 'data-k': 'i' + p.id, 'aria-label': `Include ${name}`, onchange: flip}),
      h('div.grow', {}, h('strong', {}, name), v.org || i.org ? ` ${s.kind === 'education' ? '·' : '–'} ${v.org || i.org}` : '', i.dates ? h('span.dim.sm', {}, ' · ' + i.dates) : ''),
      p.on && i.versions.length > 1 ? h('select.vsel', {'aria-label': `Version of ${name}`, 'data-k': 'v' + p.id, onchange: e => { p.version = e.target.value; changed(); }}, i.versions.map(x => h('option', {value: x.id, selected: x === v}, x.name))) : i.versions.length > 1 ? h('span.tag', {}, `${i.versions.length} versions`) : '',
      h('button.small.plain', {'aria-label': `Edit ${name}`, 'data-k': 'e' + p.id, onclick: () => editItem(s, i, v.id)}, 'Edit'), mv),
    !p.on || !v.bullets.length ? '' : s.kind === 'skills' ? h('div.opt.skills', {}, v.bullets.map(b => h('label', {}, box(b), b.text)))
      : v.bullets.map(b => h('label.bul' + (p.off.includes(b.id) ? '.off' : ''), {}, box(b), h('span', {}, rich(b.text), b.right ? h('span.dim', {}, ' · ' + b.right) : ''), '')),
    p.on && v.bullets.length && left === v.bullets.length && s.kind !== 'education' ? h('div.dim.sm', {}, s.kind === 'entries' ? 'Only the heading will show.' : 'Nothing is checked, so this is left out.') : '');
}

// ------------------------------------------------------------- resumes
function ask(heading, label, value, button, run, ...extra) {
  const box = h('input', {value, maxLength: 80, 'aria-label': label});
  const d = popup(heading, h('form', {onsubmit: attempt(async e => { e.preventDefault(); await run(box.value.trim()); d.close(); })}, h('label.lab', {}, label, box), extra, h('p.row', {}, h('button.primary', {}, button), h('button', {type: 'button', onclick: () => d.close()}, 'Cancel'))));
  box.focus(); box.select();
}
function newResume() {
  const copy = h('input', {type: 'checkbox', checked: true});
  ask('New resume', 'Name', '', 'Create', async name => { await saving; await open((await api('builder/resumes', 'POST', {name, copy_of: copy.checked ? R.id : null})).id); }, h('label.check', {style: 'margin-top:8px'}, copy, `Start with the choices from ${R.name}`));
}
const renameResume = () => ask('Rename resume', 'Name', R.name, 'Rename', async name => { await api('builder/resumes/' + R.id, 'PUT', {name}); R.name = name; draw(); });
function deleteResume() {
  const d = popup(`Delete ${R.name}?`, h('p', {}, 'This removes the saved choices and its PDF preview. Everything in your library stays. This cannot be undone.'),
    h('p.row', {}, h('button.danger', {onclick: attempt(async () => { await saving; await api('builder/resumes/' + R.id, 'DELETE'); d.close(); localStorage.removeItem('resume'); await loadState(); await showBuilder(); })}, 'Delete resume'), h('button', {onclick: () => d.close()}, 'Cancel')));
}
async function useResume(e) {
  const on = e.target.checked, r = R;
  e.target.disabled = true;
  try { await saving; await api(`builder/resumes/${r.id}/use`, 'PUT', {on}); r.used = on; await loadState(); toast(on ? 'Job scores now use this resume, and you can tailor from it.' : 'Job matching no longer uses this resume.'); } finally { draw(); }
}

// ------------------------------------------------------------- sections
function editSection(s) {
  const kind = h('select', {'aria-label': 'Type'}, Object.entries(KIND).map(([k, v]) => h('option', {value: k}, v)));
  ask(s ? 'Edit section' : 'Add a section', 'Heading', s?.name || '', s ? 'Save' : 'Add', async name => {
    if (s) { await saveSection({...s, name}); s.name = name; changed(); return; }
    const {id} = await api('builder/sections', 'POST', {name, kind: kind.value});
    B.sections.push({id, name, kind: kind.value, data: {}, items: []});
    B.resumes.forEach(r => r.layout.sections.push({id, on: true, items: []}));
    changed();
  }, s ? h('p.dim.sm', {}, s.kind === 'contact' ? 'This heading is not printed.' : 'The heading changes on all your resumes.', ' ', h('button.small.plain.bad', {type: 'button', onclick: attempt(async e => { e.target.closest('dialog').close(); await remove('sections', s.id, s.name); })}, 'Delete section')) : h('label.lab', {style: 'margin-top:8px'}, 'Type', kind));
}
async function remove(what, id, name) {
  const set = async deleted => { await saving; await api(`builder/${what}/${id}/deleted`, 'PUT', {deleted}); await load(R.id); draw(); build(); };
  await set(true);
  toast(`Deleted ${name} from your library.`, ['Undo', attempt(() => set(false))]);
}

// ------------------------------------------------------------- item editor
function editItem(s, orig, vid) {
  const fresh = !orig, i = orig ? structuredClone(orig) : {title: '', org: '', location: '', dates: '', url: '', links: [], versions: [{id: 'new', name: 'Main', title: '', org: '', bullets: []}]};
  const before = structuredClone(i), made = new Set(), simple = s.kind === 'contact', skills = s.kind === 'skills';
  let v = version(i, vid);
  const rowName = s.kind === 'text' ? 'Paragraph' : s.kind === 'education' ? 'Line' : 'Bullet';
  const field = (obj, k, label, ph = '') => h('label.lab', {}, label, h('input', {value: obj[k] || '', placeholder: ph, oninput: e => obj[k] = e.target.value}));
  const id = () => crypto.randomUUID().replaceAll('-', '').slice(0, 10);
  if (!i.versions[0].bullets.length && fresh && !simple && !skills) i.versions[0].bullets.push({id: id(), text: '', right: ''});
  const body = h('div'), grow = t => { t.style.height = 'auto'; t.style.height = t.scrollHeight + 2 + 'px'; };
  const links = () => h('div', {}, h('div.lab', {}, 'Links'), i.links.map((l, n) => h('div.row.lk', {}, h('input', {value: l.label, placeholder: 'GitHub', 'aria-label': 'Link text', oninput: e => l.label = e.target.value}), h('input.grow', {value: l.url, placeholder: 'https://', 'aria-label': 'Link address', oninput: e => l.url = e.target.value}), h('button.plain.small', {type: 'button', 'aria-label': 'Remove link', onclick: () => { i.links.splice(n, 1); redraw(); }}, '✕'))),
    h('button.small', {type: 'button', onclick: () => { i.links.push({label: '', url: ''}); redraw(); }}, 'Add link'));
  const shared = () => simple ? h('div.two', {}, field(i, 'title', 'Text', 'github.com/you'), field(i, 'url', 'Link (optional)', 'https://github.com/you'))
    : skills ? field(i, 'title', 'Label', 'Languages') : s.kind === 'text' ? ''
    : h('div', {}, h('div.two', {}, s.kind === 'education' ? [field(i, 'title', 'School'), field(i, 'org', 'Degree')] : [field(i, 'title', 'Role or project name'), field(i, 'org', 'Organization (optional)')], field(i, 'dates', 'Dates', 'May 2026 – August 2026'), field(i, 'location', 'Location (optional)')), links());
  const bullets = () => v.bullets.map((b, n) => h('div.edb', {}, h('textarea', {value: b.text, rows: 1, 'aria-label': `${rowName} ${n + 1}`, oninput: e => { b.text = e.target.value; grow(e.target); }}), s.kind === 'education' ? h('input', {value: b.right || '', placeholder: 'Right side, such as GPA', 'aria-label': 'Text on the right', oninput: e => b.right = e.target.value}) : '',
    h('span', {}, mover(v.bullets, n, rowName.toLowerCase(), 'x' + n, redraw), h('button.plain.small', {type: 'button', 'aria-label': `Remove ${rowName.toLowerCase()}`, onclick: () => { v.bullets.splice(n, 1); redraw(); }}, '✕'))));
  const others = () => {
    const have = new Set(v.bullets.map(b => b.text)), list = i.versions.filter(x => x !== v).flatMap(x => x.bullets.filter(b => !have.has(b.text) && have.add(b.text)).map(b => [x.name, b]));
    return list.length ? h('select.from', {'aria-label': 'Copy from another version', onchange: e => { const b = list[+e.target.value][1]; v.bullets.push({...b, id: id()}); redraw(); }}, h('option', {}, `Copy a ${rowName.toLowerCase()} from another version…`), list.map(([n, b], k) => h('option', {value: k}, `${n}: ${b.text.replaceAll('**', '')}`))) : '';
  };
  const skillBox = () => h('label.lab', {}, 'Skills, separated by commas', h('textarea', {value: v.bullets.map(b => b.text).join(', '), rows: 3, oninput: e => {
    const old = new Map(before.versions.flatMap(x => x.id === v.id ? x.bullets : []).map(b => [b.text, b.id]));      // keeps what each resume has unchecked
    v.bullets = [...new Set(e.target.value.split(/,(?![^(]*\))/).map(x => x.trim()).filter(Boolean))].map(text => ({id: old.get(text) || id(), text, right: ''}));
  }}));
  const versions = () => h('div.vers', {}, h('div.row', {role: 'group', 'aria-label': 'Versions'}, i.versions.map(x => h('button.vtab', {type: 'button', 'aria-pressed': String(x === v), onclick: () => { v = x; redraw(); }}, x.name || 'Untitled')),
      h('button.plain', {type: 'button', onclick: () => { const n = {...structuredClone(v), id: id(), name: `Version ${i.versions.length + 1}`, bullets: v.bullets.map(b => ({...b, id: id()}))}; made.add(n.id); i.versions.push(n); v = n; redraw(); body.querySelector('.vname')?.select(); }}, '+ New version')),
    i.versions.length > 1 ? h('div.row', {style: 'margin:8px 0'}, h('label.row.tight', {}, h('span.lab', {style: 'margin:0'}, 'Version name'), h('input.vname', {value: v.name, maxLength: 80, onchange: e => { v.name = e.target.value.trim() || 'Untitled'; redraw(); }})), h('button.plain.small.bad', {type: 'button', onclick: () => { i.versions = i.versions.filter(x => x !== v); v = i.versions[0]; redraw(); }}, 'Delete version')) : '',
    i.versions.length > 1 && ['entries', 'education'].includes(s.kind) ? h('details', {open: !!(v.title || v.org)}, h('summary.sm.dim', {}, 'Use a different heading in this version'), h('div.two', {}, field(v, 'title', s.kind === 'education' ? 'School' : 'Role or project name', i.title), field(v, 'org', s.kind === 'education' ? 'Degree' : 'Organization', i.org))) : '',
    skills ? skillBox() : [bullets(), h('div.row', {}, h('button.small', {type: 'button', onclick: () => { v.bullets.push({id: id(), text: '', right: ''}); redraw(); [...body.querySelectorAll('.edb textarea')].pop().focus(); }}, `Add ${rowName.toLowerCase()}`), others(), h('span.dim.sm', {}, 'Use **stars** for bold.'))]);
  function redraw() { put(body, shared(), simple ? '' : versions()); body.querySelectorAll('.edb textarea').forEach(grow); }
  const save = async () => {
    for (const x of i.versions) x.bullets = x.bullets.map(b => ({...b, text: b.text.trim()})).filter(b => b.text);
    i.links = i.links.filter(l => l.label.trim() || l.url.trim());
    if (s.kind === 'text' ? !v.bullets.length : skills ? !i.versions.some(x => x.bullets.length) : !i.title.trim()) throw new Error(s.kind === 'text' ? 'Write something first.' : skills ? 'List at least one skill.' : 'Fill in the first field.');
    const {id: _, ...data} = i;
    const out = fresh ? await api('builder/items', 'POST', {section_id: s.id, data}) : await api('builder/items/' + i.id, 'PUT', data);
    if (fresh) { s.items.push(out); B.resumes.forEach(r => r.layout.sections.find(x => x.id === s.id).items.push({id: out.id, on: r === R, version: out.versions[0].id, off: []})); R.layout.sections.find(x => x.id === s.id).on = true; }
    else { s.items[s.items.findIndex(x => x.id === i.id)] = out; const p = R.layout.sections.find(x => x.id === s.id).items.find(x => x.id === i.id); if (made.has(v.id)) p.version = v.id; else p.version = version(out, p.version).id; }
    d.close(); changed();
    if (!fresh && !skills) offerSame(out);
  };
  /** A reworded bullet may also sit in other versions with the old words. */
  const offerSame = out => {
    const was = new Map(before.versions.flatMap(x => x.bullets.map(b => [b.id, b.text]))), hits = [];
    for (const x of out.versions) for (const b of x.bullets) if (was.has(b.id) && was.get(b.id) !== b.text) for (const y of out.versions) for (const c of y.bullets) if (y !== x && c.text === was.get(b.id)) hits.push([c, b.text]);
    if (hits.length) toast(`Saved. ${hits.length} other version${hits.length > 1 ? 's' : ''} still use${hits.length > 1 ? '' : 's'} the old wording.`, ['Update too', attempt(async () => { hits.forEach(([c, t]) => c.text = t); const {id: n, ...data} = out; await api('builder/items/' + n, 'PUT', data); changed(); })]);
  };
  const d = popup(fresh ? `Add ${NOUN[s.kind]}` : `Edit ${NOUN[s.kind]}`, h('form', {onsubmit: e => { e.preventDefault(); attempt(save)(); }}, body,
    h('p.row.foot', {}, h('button.primary', {}, 'Save'), h('button', {type: 'button', onclick: () => d.close()}, 'Cancel'), h('span.dim.sm', {}, fresh ? '' : 'Saving updates every resume that uses this.'), fresh ? '' : h('button.plain.bad.right', {type: 'button', onclick: attempt(async () => { d.close(); await remove('items', i.id, title(s, i, v)); })}, 'Delete'))));
  d.classList.add('big');
  // Escape must not throw away typing.
  d.addEventListener('cancel', e => { if (JSON.stringify(i) !== JSON.stringify(before)) { e.preventDefault(); toast('You have unsaved changes. Choose Save or Cancel.'); } });
  redraw(); body.querySelector('input,textarea')?.focus();
}
