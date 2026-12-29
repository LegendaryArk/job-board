import {showBuilder} from './builder.js';

// ---------------------------------------------------------------- helpers
const $ = s => document.querySelector(s);
function h(tag, props = {}, ...kids) {
  const [name, ...cls] = tag.split('.');
  const el = document.createElement(name || 'div');
  if (cls.length) el.className = cls.join(' ');
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k in el && !k.startsWith('aria') && k !== 'list') el[k] = v;
    else el.setAttribute(k, v);
  }
  el.append(...clean(kids));
  return el;
}
const clean = kids => kids.flat(9).filter(k => k != null && k !== false && k !== '');
/** Replace an element's children, accepting nested lists and skipping blanks. */
function put(el, ...kids) { el.replaceChildren(...clean(kids)); }
async function api(path, method = 'GET', body) {
  const opt = {method};
  if (body instanceof FormData) opt.body = body;
  else if (body !== undefined) { opt.body = JSON.stringify(body); opt.headers = {'Content-Type': 'application/json'}; }
  let r;
  try { r = await fetch('/api/' + path, opt); } catch { throw new Error("The app isn't responding. Check that it's still running in your terminal."); }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : 'Something went wrong.');
  return d;
}
let toastTimer;
function toast(text, action) {
  const t = $('#toast');
  put(t, text, ...(action ? [h('button', {onclick: () => { action[1](); t.className = ''; }}, action[0])] : []));
  if (t.matches(':popover-open')) t.hidePopover();
  t.showPopover();        // puts it above any open dialog
  t.className = 'on'; clearTimeout(toastTimer); toastTimer = setTimeout(() => t.className = '', action ? 7000 : 4000);
}
const attempt = fn => async (...a) => { try { return await fn(...a); } catch (e) { toast(e.message); } };
/** Disable a button and show progress while fn runs. */
const busy = (label, fn) => async e => {
  const b = e.currentTarget, old = [...b.childNodes];
  b.disabled = true; put(b, h('span.spin'), label);
  try { await fn(); } catch (err) { toast(err.message); } finally { b.disabled = false; put(b, ...old); }
};
const ago = t => { if (!t) return ''; const d = Math.floor((Date.now() / 1000 - t) / 86400); return d < 0 ? 'today' : d === 0 ? 'today' : d === 1 ? 'yesterday' : d < 45 ? `${d} days ago` : d < 365 ? `${Math.round(d / 30)} months ago` : `${Math.round(d / 365)} yr ago`; };
const since = t => { const m = Math.round((Date.now() / 1000 - t) / 60); return m < 1 ? 'just now' : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : ago(t); };
const day = t => new Date(t * 1000).toLocaleDateString(undefined, {month: 'short', day: 'numeric', year: 'numeric'});
const money = n => n < 0.01 ? 'under 1¢' : `$${n.toFixed(2)}`;
const today = () => { const d = new Date(); return new Date(d - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 10); };
const SIZES = {startup: 'Startup', mid: 'Mid-size', large: 'Large', unknown: 'Unknown'};
const LEVELS = {undergrad: "Bachelor's", masters: "Master's", phd: 'PhD', mba: 'MBA'};
if (localStorage.getItem('theme')) document.documentElement.dataset.theme = localStorage.getItem('theme');
const STATUS = {saved: 'Saved', applied: 'Applied', assessment: 'Assessment', interview: 'Interview', offer: 'Offer', rejected: 'Rejected'};
const COUNTRY = {US: 'United States', CA: 'Canada', GB: 'United Kingdom', DE: 'Germany', FR: 'France', NL: 'Netherlands', IE: 'Ireland', CH: 'Switzerland', SG: 'Singapore', IN: 'India', JP: 'Japan', AU: 'Australia'};
const SOURCES = {amazon: 'Amazon', hn: 'Hacker News', greenhouse: 'Greenhouse boards', lever: 'Lever boards', ashby: 'Ashby boards', smartrecruiters: 'SmartRecruiters boards', workable: 'Workable boards', browser: 'Browser', clip: 'Clipped', shared: 'Shared daily update', yc: 'Y Combinator', funding: 'Funding news', 'startup-sites': 'Startup websites'};
const AUTH = {us_person: 'US persons only', no_sponsor: 'No visa sponsorship', sponsors: 'Sponsors visas'};
const srcName = s => { const [k, slug] = s.split(':'); return k === 'browser' ? 'Career site' : slug ? `Company board (${k})` : SOURCES[k] || k; };

let S = null;   // server state
const loadState = async () => { S = await api('state'); Object.assign(SOURCES, S.source_labels); return S; };

// ----------------------------------------------------------------- router
const TABS = {home: 'Home', jobs: 'Jobs', startups: 'Startups', applications: 'Applications', resume: 'Resume', settings: 'Settings'};
let shown = '';
function route() {
  let [tab, qs = ''] = location.hash.slice(1).split('?');
  if (!TABS[tab]) tab = 'home';
  if (!S.profile.setup_done && tab !== 'settings') { location.hash = 'settings'; return; }
  put($('#tabs'), ...Object.entries(TABS).map(([k, v]) => h('a', {href: '#' + k + (k === 'jobs' && F ? '?' + encode(F) : ''), 'aria-current': k === tab ? 'page' : null}, v)));
  const p = new URLSearchParams(qs);
  if (tab === 'jobs') { if (shown !== 'jobs' || encode(decodeQ(p)) !== encode(F || {}) || p.get('id')) showJobs(decodeQ(p), +p.get('id') || null); }
  else ({home: showHome, startups: showStartups, applications: showApplications, resume: showBuilder, settings: showSettings})[tab]();
  if (shown !== tab) $('#main').scrollTop = 0;
  shown = tab;
}

// ----------------------------------------------------------- refresh status
let polling = false;
function drawSync(p = S.progress) {
  const el = $('#sync');
  if (p.running) {
    put(el, h('span.spin'), h('span', {}, p.total ? `${p.step} ${p.done}/${p.total}` : p.step || 'Refreshing'), p.new ? h('span', {}, `${p.new} new`) : '');
    if (!polling) poll();
  } else put(el, p.error ? h('span.bad', {title: p.error}, 'Refresh failed') : h('span', {}, S.last_refresh ? `Updated ${since(S.last_refresh)}` : 'Not collected yet'),
    h('button.small', {onclick: attempt(startRefresh)}, 'Refresh'));
}
async function startRefresh() { await api('refresh', 'POST'); S.progress = {running: true, step: 'Starting', new: 0}; drawSync(); }
async function poll() {
  polling = true;
  let p = {running: true};
  while (p.running) {
    await new Promise(r => setTimeout(r, 1500));
    try { p = await api('progress'); } catch { continue; }
    if (p.running) drawSync(p);
  }
  polling = false; await loadState(); drawSync();
  toast(p.error ? 'Refresh failed: ' + p.error : `Refresh finished: ${p.new} new, ${p.closed} closed.`, p.new && shown === 'jobs' ? ['Show', () => runQuery()] : null);
  if (shown === 'home') showHome();
}

// -------------------------------------------------------------------- home
const showHome = attempt(async () => {
  const d = await api('home'), c = d.counts, p = S.profile, run = d.history[0];
  if (shown !== 'home') return;
  const mine = {category: p.categories, country: p.countries}, to = f => '#jobs?' + encode(f);
  const tile = (n, label, href, note) => h('a.tile', {href}, h('span.n', {}, n.toLocaleString()), h('span', {}, label), note ? h('span.dim.sm', {}, note) : '');
  const bars = (counts, label, key, keep, limit = 9) => {
    const rows = Object.entries(counts).filter(([k]) => label(k)).sort((a, b) => b[1] - a[1]).slice(0, limit), max = Math.max(1, ...rows.map(r => r[1]));
    return h('div.bars', {}, rows.map(([k, n]) => h('a', {href: to({...keep, [key]: [k]}), title: `Show ${n.toLocaleString()} postings`}, h('span', {}, label(k)), h('span.track', {}, h('i', {style: `width:${Math.max(1, n / max * 100)}%`})), h('span.num', {}, n.toLocaleString()))));
  };
  const panel = (title, href, link, ...kids) => h('section.panel', {}, h('div.row', {}, h('h2', {}, title), href ? h('a.right.sm', {href}, link) : ''), kids);
  const jobs = d.is_fresh ? d.fresh : d.top, tracked = Object.values(d.tracked).reduce((a, b) => a + b, 0), hour = new Date().getHours();
  put($('#main'), h('div.page.wide', {},
    h('h1', {}, `Good ${hour < 12 ? 'morning' : hour < 18 ? 'afternoon' : 'evening'}${p.first_name ? ', ' + p.first_name : ''}`),
    h('p.dim', {}, !S.open ? 'Collecting postings now. Results appear as they arrive.' : [run ? `Last update ${since(run.at)}: ${run.new.toLocaleString()} new, ${run.closed.toLocaleString()} closed. ` : '', `Watching ${c.open.toLocaleString()} open internships in total.`]),
    S.resumes.length ? '' : h('div.note', {}, h('strong', {}, 'Add your resume to improve your matches. '), 'Scores then use the skills on it. ', h('a', {href: '#settings'}, 'Add a resume')),
    d.follow_up.length ? h('div.note', {}, h('strong', {}, `Follow up today: `), d.follow_up.map((a, i) => [i ? ', ' : '', h('a', {href: '#jobs?id=' + a.job_id}, `${a.company}, ${a.title}`)])) : '',
    d.closed.length ? h('div.note', {}, h('strong', {}, 'Saved, but now closed: '), d.closed.slice(0, 5).map((a, i) => [i ? ', ' : '', h('a', {href: '#jobs?id=' + a.job_id}, `${a.company}, ${a.title}`)])) : '',
    h('div.tiles', {}, tile(c.strong, 'Strong matches', to({...mine, min_score: '80'}), 'Score of 80 or more'),
      c.new == null ? tile(c.week, 'Posted this week', to({...mine, posted: '7'}), 'In your fields and countries') : tile(c.new, 'New since last visit', to({...mine, new: true}), ago(d.previous_visit)),
      tile(c.yours, 'In your fields', to(mine), 'And your countries'), tile(tracked, 'Tracked', '#applications', d.tracked.applied ? `${d.tracked.applied} applied` : 'Saved and applied')),
    h('div.cols', {}, h('div', {},
      panel(d.is_fresh ? 'Best new matches' : 'Your best matches', to({...mine, ...(d.is_fresh ? {posted: '7'} : {})}), 'See all', jobs.length ? jobs.map(j => mini(j)) : h('p.dim', {}, 'Nothing here yet. Try adding fields or countries in Settings.')),
      panel('Closing soon', to({...mine, due: true, sort: 'deadline'}), 'See all', d.deadlines.length ? d.deadlines.map(j => mini(j, h('span.due', {}, dueText(j.deadline)))) : h('p.dim', {}, 'No stated deadlines in the next three weeks. Most postings don\'t give one, so apply early.'))),
      h('div', {}, panel('Open by field', null, null, bars(d.fields, k => S.categories[k], 'category', {country: p.countries})),
        panel('Your fields by term', null, null, bars(Object.fromEntries(Object.entries(d.terms).filter(([k]) => k === 'none' || S.terms.includes(k))), k => k === 'none' ? 'Not stated' : k, 'term', mine, 7)),
        panel('Most openings in your fields', null, null, h('div.bars', {}, d.companies.map(x => h('a', {href: '#jobs?' + encode({...mine, company: x.key})}, h('span', {}, x.name), h('span.track', {}, h('i', {style: `width:${x.n / d.companies[0].n * 100}%`})), h('span.num', {}, x.n)))))))));
});

// -------------------------------------------------------------------- jobs
const MULTI = ['category', 'term', 'country', 'size', 'level', 'source', 'status'];
let F = null, J = {items: [], total: 0, id: null}, qSeq = 0;
const encode = f => new URLSearchParams(Object.entries(f).filter(([, v]) => v && (!Array.isArray(v) || v.length)).map(([k, v]) => [k, Array.isArray(v) ? v.join(',') : v === true ? 'true' : v])).toString();
function decodeQ(p) {
  const f = {};
  for (const [k, v] of p) if (k !== 'id') f[k] = MULTI.includes(k) ? v.split(',').filter(Boolean) : v === 'true' ? true : v;
  return f;
}
function defaults() { const p = S.profile; return {category: [...p.categories], country: p.countries.length ? [...p.countries] : []}; }
function setF(patch) { Object.assign(F, patch); history.replaceState(null, '', '#jobs?' + encode(F)); drawActive(); runQuery(); }
const resetF = f => { F = f; setF({}); drawFilters(); drawBar(); };
let facets = {}, fSeq = 0;
const query = () => encode(F).replace('posted=+', 'posted=');
/** Fill in the counts beside each filter without redrawing the controls. */
async function loadFacets() {
  const n = ++fSeq;
  try { const d = await api('facets?' + query()); if (n === fSeq) { facets = d; paintFacets(); } } catch { /* counts are optional */ }
}
function paintFacets() {
  document.querySelectorAll('[data-facet]').forEach(e => { const [k, v] = e.dataset.facet.split('|'); if (!facets[k] && facets[k] !== 0) return; const n = v ? facets[k][v] || 0 : facets[k]; e.textContent = n.toLocaleString(); e.parentElement.classList.toggle('zero', !n); });
}
const FLAGS = {remote: 'Remote', funded: 'Recently funded', pay: 'Pay listed', due: 'Has a deadline', new: 'New since last visit', closed: 'Including closed', hidden: 'Hidden jobs', past: 'Including past terms'};
function drawActive() {
  const el = $('#active'); if (!el) return;
  const name = {category: v => S.categories[v], term: v => v === 'none' ? 'Term not stated' : v, country: v => v === 'none' ? 'Location not stated' : COUNTRY[v] || v, size: v => SIZES[v] + ' company', level: v => LEVELS[v], source: v => SOURCES[v] || v, status: v => v === 'none' ? 'Not started' : STATUS[v]};
  const off = patch => () => { setF(patch); drawFilters(); drawBar(); }, chip = (t, patch) => h('button.chip', {onclick: off(patch), 'aria-label': `Remove filter ${t}`}, t, h('span', {'aria-hidden': 'true'}, '×'));
  const chips = [F.company ? chip(J.items.find(j => j.company_key === F.company)?.company || 'One company', {company: ''}) : '', F.q ? chip(`“${F.q}”`, {q: ''}) : '', ...MULTI.flatMap(k => (F[k] || []).map(v => chip(name[k](v), {[k]: F[k].filter(x => x !== v)}))),
    F.place ? chip(F.place, {place: ''}) : '', F.posted ? chip(`Last ${String(F.posted).trim() === '1' ? 'day' : String(F.posted).trim() + ' days'}`, {posted: ''}) : '', +F.min_score ? chip(`Match ${F.min_score}+`, {min_score: ''}) : '', F.auth ? chip(F.auth === 'hide_us' ? 'No US-persons roles' : 'No US-persons or no-sponsorship roles', {auth: ''}) : '', ...Object.entries(FLAGS).filter(([k]) => F[k]).map(([k, t]) => chip(t, {[k]: false}))].filter(Boolean);
  put(el, chips, chips.length > 1 ? h('button.plain.small', {onclick: () => resetF({})}, 'Clear all') : '');
}

function showJobs(f, id) {
  F = Object.keys(f).length || shown === 'jobs' ? f : defaults();
  if (id && !Object.keys(f).length) F = defaults();
  history.replaceState(null, '', '#jobs?' + encode(F));
  put($('#main'), h('div.jobs', {id: 'jobs'}, h('aside.filters', {id: 'filters', 'aria-label': 'Filters'}), h('section.list', {id: 'list', 'aria-label': 'Postings'}), h('article.detail', {id: 'detail'})));
  drawFilters(); drawBar(); runQuery(id);
}
function checks(key, options) {
  return Object.entries(options).map(([v, label]) => h('label.check', {}, h('input', {type: 'checkbox', checked: (F[key] || []).includes(v), onchange: e => {
    const s = new Set(F[key] || []); e.target.checked ? s.add(v) : s.delete(v); setF({[key]: [...s]}); }}), h('span.grow', {}, label), key === 'source' ? '' : h('span.cnt', {'data-facet': `${key}|${v}`})));
}
const group = (name, ...kids) => h('fieldset', {}, h('legend', {}, name), kids);
const flag = (key, label) => h('label.check', {}, h('input', {type: 'checkbox', checked: !!F[key], onchange: e => setF({[key]: e.target.checked})}), h('span.grow', {}, label), ['remote', 'funded', 'pay', 'due', 'new'].includes(key) ? h('span.cnt', {'data-facet': key}) : '');
const pick = (key, opts, label) => h('select', {'aria-label': label, onchange: e => setF({[key]: e.target.value})}, Object.entries(opts).map(([v, t]) => [v === '_' ? '' : v.trim(), t]).map(([v, t]) => h('option', {value: v, selected: String(F[key] || '').trim() === v}, t)));
function drawFilters() {
  const extra = S.profile.countries.filter(c => !COUNTRY[c]);
  const more = (name, open, kids) => h('details', {open}, h('summary.lab', {style: 'cursor:pointer'}, name), kids);
  put($('#filters'), 
    h('div.row', {style: 'margin-bottom:10px'}, h('button.small.fbtn.primary', {onclick: () => $('#jobs').classList.remove('showf')}, 'Show jobs'),
      h('button.small', {onclick: () => resetF(defaults())}, 'My defaults'), h('button.small.plain', {onclick: () => resetF({})}, 'Clear all')),
    S.searches.length ? group('Saved searches', S.searches.map((s, i) => h('div.row', {}, h('a.grow', {href: '#jobs?' + s.query}, s.name), h('button.plain.small', {'aria-label': `Delete ${s.name}`, onclick: attempt(async () => { S.searches.splice(i, 1); await api('searches', 'PUT', S.searches); drawFilters(); })}, '×')))) : '',
    group('Match', pick('min_score', {_: 'Any score', ' 80': 'Strong, 80 or more', ' 60': 'Good, 60 or more'}, 'Match score')),
    group('Field', checks('category', S.categories)),
    group('Term', h('div.hidezero', {}, checks('term', {...Object.fromEntries(S.terms.map(t => [t, t])), none: 'Not stated'}))),
    group('Location', checks('country', {CA: 'Canada', US: 'United States', none: 'Not stated'}),
      more('Other countries', (F.country || []).some(c => !['CA', 'US', 'none'].includes(c)), checks('country', Object.fromEntries([...Object.entries(COUNTRY).filter(([c]) => !['CA', 'US'].includes(c)), ...extra.map(c => [c, c])]))),
      h('input', {placeholder: 'City or region', 'aria-label': 'City or region', value: F.place || '', style: 'margin:5px 0', onchange: e => setF({place: e.target.value.trim()})}), flag('remote', 'Remote')),
    group('Company', checks('size', SIZES), flag('funded', 'Funded in last 6 months')),
    group('Posted', pick('posted', {_: 'Any time', ' 1': 'Last day', ' 3': 'Last 3 days', ' 7': 'Last week', ' 30': 'Last month'}, 'Posted'), S.previous_visit ? flag('new', 'New since last visit') : ''),
    group('Details', flag('pay', 'Pay listed'), flag('due', 'Has a deadline')),
    group('Eligibility', pick('auth', {_: 'Show all', hide_us: 'Hide US persons only', hide_both: 'Also hide no sponsorship'}, 'Eligibility'), h('div', {style: 'height:6px'}), checks('level', LEVELS)),
    group('Application', checks('status', {none: 'Not started', ...STATUS})),
    more('Source', !!(F.source || []).length, checks('source', Object.fromEntries(Object.entries(SOURCES).filter(([k]) => !['yc', 'funding', 'startup-sites'].includes(k))))),
    more('More', !!(F.closed || F.hidden || F.past), [flag('past', 'Include past terms'), flag('closed', 'Include closed'), flag('hidden', 'Show hidden jobs')]));
  paintFacets();
}
function drawBar() {
  let t;
  const search = h('input', {type: 'search', id: 'q', placeholder: 'Search titles, companies, descriptions', 'aria-label': 'Search', value: F.q || '', oninput: e => { clearTimeout(t); t = setTimeout(() => setF({q: e.target.value}), 220); }});
  put($('#list'), h('div.bar', {}, h('div.row', {}, h('button.fbtn', {onclick: () => $('#jobs').classList.add('showf')}, 'Filters'), h('div.grow', {}, search)),
    h('div.row', {style: 'margin-top:7px'}, h('span.dim.sm', {id: 'count', 'aria-live': 'polite'}), h('span.right'), h('button.plain.small', {onclick: saveSearch}, 'Save search'), pick('sort', {_: 'Best match', newest: 'Newest', company: 'Company', deadline: 'Deadline', funded: 'Recently funded'}, 'Sort by')), h('div.chips', {id: 'active'})), h('div', {id: 'rows'}));
  drawActive();
}
function saveSearch() {
  const name = h('input', {required: true, value: F.q || '', maxLength: 80});
  popup('Save this search', h('form', {onsubmit: attempt(async e => { e.preventDefault(); S.searches.push({name: name.value, query: encode(F)}); await api('searches', 'PUT', S.searches); e.target.closest('dialog').close(); drawFilters(); toast('Search saved.'); })}, h('label.lab', {}, 'Name', name), h('p', {}, h('button.primary', {}, 'Save search'))));
}
function popup(title, ...kids) {
  const d = h('dialog.pop', {onclose: () => d.remove()}, h('div.row', {}, h('h2', {}, title), h('button.plain.right', {'aria-label': 'Close', onclick: () => d.close()}, '×')), kids);
  document.body.append(d); d.showModal(); return d;
}
async function runQuery(openId, append) {
  const seq = ++qSeq;
  if (!append) loadFacets();
  try {
    const d = await api(`jobs?${query()}&offset=${append ? J.items.length : 0}`);
    if (seq !== qSeq || !$('#rows')) return;
    J.items = append ? J.items.concat(d.jobs) : d.jobs; J.total = d.total;
    drawRows(); if (F.company) drawActive();
    if (!append) { $('#list').scrollTop = 0; const id = openId || (matchMedia('(min-width:761px)').matches ? (J.items.some(j => j.id === J.id) ? J.id : J.items[0]?.id) : null); if (id) openJob(id, !!openId); else { J.id = null; put($('#detail'), J.items.length ? '' : h('div.empty', {}, 'Choose a posting to see its details.')); } }
  } catch (e) { if ($('#rows')) put($('#rows'), h('div.empty', {}, e.message)); }
}
const place = j => { const l = j.locations; return l.length ? l.slice(0, 2).join(' · ') + (l.length > 2 ? ` +${l.length - 2}` : '') : j.remote ? 'Remote' : 'Location not stated'; };
function drawRows() {
  $('#count').textContent = `${J.total.toLocaleString()} posting${J.total === 1 ? '' : 's'}`;
  if (!J.items.length) {
    put($('#rows'), h('div.empty', {}, S.progress.running || !S.open ? 'Collecting postings. The first run takes a few minutes, and results appear as they arrive.' : 'No postings match these filters.', h('p', {}, h('button', {onclick: () => S.open ? resetF({}) : runQuery()}, S.open ? 'Clear filters' : 'Check again'))));
    return;
  }
  put($('#rows'), ...J.items.map(j => { const [word, cls] = fit(j.score), late = j.deadline && daysTo(j.deadline) >= 0 && daysTo(j.deadline) <= 21;
    return h('div.job', {id: 'j' + j.id, 'aria-current': String(j.id === J.id)}, logo(j.company),
      h('div', {}, h('button.open.t', {onclick: () => openJob(j.id, true)}, j.title), h('div.m', {}, h('strong', {}, j.company), ` · ${place(j)}`), h('div.chips', {},
        j.status ? h('span.tag.a', {}, STATUS[j.status]) : '', j.new ? h('span.tag.a', {}, 'New') : '', !j.active ? h('span.tag.r', {}, 'Closed') : '', late ? h('span.tag.c', {}, dueText(j.deadline)) : '', j.terms.slice(0, 2).map(t => h('span.tag', {}, t)), j.remote ? h('span.tag', {}, 'Remote') : '',
        j.salary ? h('span.tag', {}, j.salary.length > 26 ? 'Pay listed' : j.salary) : '', recent(j) ? h('span.tag.c', {}, `Raised ${j.funding}`) : '', j.size === 'startup' ? h('span.tag', {}, 'Startup') : '', j.auth === 'us_person' ? h('span.tag.r', {}, 'US persons only') : '')),
      h('div.side', {}, h('div.row.tight', {}, h('button.star' + (j.status ? '.on' : ''), {'aria-label': j.status ? `${STATUS[j.status]}: ${j.title}` : `Save ${j.title}`, title: j.status ? STATUS[j.status] : 'Save', disabled: !!j.status && j.status !== 'saved', onclick: attempt(() => star(j))}, j.status ? '★' : '☆'), h('span.pill.' + cls, {title: `${word} match${j.has_desc ? '' : ', based on the title only'}`}, j.score, j.has_desc ? '' : '*')), h('span.m', {}, ago(j.posted_at || j.first_seen)),
        S.resumes.length && j.skills_all >= 3 ? h('span.m', {title: 'Listed skills that are on your resume'}, `${j.skills_have}/${j.skills_all} skills`) : '')); }),
    J.items.length < J.total ? h('p', {style: 'text-align:center'}, h('button', {onclick: busy('Loading', () => runQuery(null, true))}, 'Show more')) : '');
}
async function star(j) {
  const url = `jobs/${j.id}/application`;
  const show = async status => { j.status = status; const row = J.items.find(x => x.id === j.id); if (row) row.status = status; if ($('#rows')) drawRows(); if (J.id === j.id && $('#detail')) { D = await api('jobs/' + j.id); drawDetail(); } };
  if (!j.status) { await api(url, 'PUT', {status: 'saved'}); toast('Saved to Applications.'); return show('saved'); }
  const old = (await api('jobs/' + j.id)).application;       // keeps notes and dates for Undo
  await api(url, 'DELETE');
  toast('Removed from Applications.', ['Undo', attempt(async () => { await api(url, 'PUT', old); await show(old.status); })]);
  await show(null);
}
const recent = c => c.funded_at && Date.now() / 1000 - c.funded_at < 183 * 86400;

let D = null;
const openJob = attempt(async (id, reveal) => {
  J.id = id;
  document.querySelectorAll('.job').forEach(e => e.setAttribute('aria-current', String(e.id === 'j' + id)));
  if (reveal) $('#jobs').classList.add('open');
  const j = await api('jobs/' + id);
  if (J.id !== id || !$('#detail')) return;
  D = j; drawDetail(); $('#detail').scrollTop = 0;
  if (!j.description) {
    const r = await api(`jobs/${id}/detail`, 'POST');
    if (J.id !== id || !$('#detail')) return;
    if (r.found) { D = await api('jobs/' + id); drawDetail(); } else { D.note = r.message; drawDetail(); }
  }
});
async function setApp(patch) {
  const a = D.application || {status: 'saved', notes: '', applied_on: null, follow_up: null};
  const next = {...a, ...patch};
  if (patch.status === 'applied' && !next.applied_on) next.applied_on = today();
  await api(`jobs/${D.id}/application`, 'PUT', next);
  D = await api('jobs/' + D.id); drawDetail();
  const row = J.items.find(x => x.id === D.id); if (row) { row.status = next.status; drawRows(); }
}
async function hide(job, val = true) {
  await api(`jobs/${job.id}/hidden`, 'PUT', {hidden: val});
  if (val) toast(`Hid ${job.title}.`, ['Undo', attempt(() => hide(job, false))]);
  runQuery();
}
function drawDetail() {
  const j = D, m = j.match, a = j.application, co = j.company_info || {};
  const fact = (k, v) => v ? [h('div', {}, h('dt', {}, k), h('dd', {}, v))] : [];
  const [word, cls] = fit(j.score), checked = Math.max(0, ...j.links.filter(l => l.active).map(l => l.checked_at || 0)), all = m.matched.length + m.missing.length;
  put($('#detail'),
    h('button.back.small', {onclick: () => $('#jobs').classList.remove('open')}, '← Back to list'),
    h('header.head', {}, logo(j.company), h('div.grow', {}, h('h1', {}, j.title), h('div', {}, h('strong', {}, j.company), ` · ${place(j)}`), h('div.sm.dim', {}, j.active ? checked ? `Open when last checked, ${since(checked)}` : 'Open' : h('span.tag.r', {}, `Closed${j.closed_at ? ' ' + ago(j.closed_at) : ''}`)))),
    h('div.row.actions', {}, h('a.btn.primary', {href: safeUrl(j.url), target: '_blank', rel: 'noopener noreferrer', onclick: () => setTimeout(applyHelp, 300)}, 'Open application ↗'),
      h('button', {onclick: () => resumeEditor(j)}, 'Tailor resume'), h('button', {onclick: () => letterEditor(j)}, 'Cover letter'),
      a ? h('select', {'aria-label': 'Application status', style: 'width:auto', onchange: attempt(e => setApp({status: e.target.value}))}, Object.entries(STATUS).map(([k, v]) => h('option', {value: k, selected: a.status === k}, v))) : h('button', {onclick: attempt(() => setApp({}))}, '☆ Save'),
      h('button.plain', {onclick: attempt(() => hide(j, !j.hidden))}, j.hidden ? 'Unhide' : 'Hide')),
    h('dl.facts', {}, fact('Location', j.locations.join(' · ') || (j.remote ? 'Remote' : 'Not stated')), fact('Term', j.terms.join(', ') || 'Not stated'), fact('Pay', j.salary || 'Not listed'), fact('Deadline', j.deadline ? h('span', {className: daysTo(j.deadline) <= 7 ? 'due' : ''}, dueText(j.deadline)) : 'Not stated'),
      fact('Posted', j.posted_at ? `${day(j.posted_at)} (${ago(j.posted_at)})` : `Found ${ago(j.first_seen)}`), fact('Level', j.levels.map(l => LEVELS[l]).join(', ') || 'Not stated'), fact('Field', j.categories.map(c => S.categories[c]).join(', ')), fact('Eligibility', AUTH[j.auth])),
    h('section.box', {}, h('div.row', {}, h('span.pill.big.' + cls, {}, j.score), h('div', {}, h('h3', {}, `${word} match`), m.confidence === 'title' ? h('div.dim.sm', {}, 'From the title only, because no description is available') : '')),
      h('ul.why', {}, m.good.filter(x => !all || !x.includes('listed skills on your resume')).map(x => h('li', {}, x)), m.bad.map(x => h('li.no', {}, x))),
      all ? [h('div.row.sm', {}, h('span', {}, S.resumes.length ? `${m.matched.length} of ${all} listed skills are on your resume` : 'Skills mentioned')), S.resumes.length ? h('div.meter', {role: 'img', 'aria-label': `${m.matched.length} of ${all} skills`}, h('i', {style: `width:${m.matched.length / all * 100}%`})) : '',
        h('div.chips', {}, m.matched.map(x => h('span.tag.a', {}, '✓ ' + x)), m.missing.map(x => h('span.tag', {title: S.resumes.length ? 'Not on your resume' : ''}, x)))] : ''),
    a ? h('section.box', {}, h('h3', {}, 'Your application'), h('div.row', {style: 'margin:8px 0'}, h('label.sm', {}, 'Applied on', h('input', {type: 'date', value: a.applied_on || '', onchange: attempt(e => setApp({applied_on: e.target.value || null}))})), h('label.sm', {}, 'Follow up', h('input', {type: 'date', value: a.follow_up || '', onchange: attempt(e => setApp({follow_up: e.target.value || null}))}))),
      h('textarea', {placeholder: 'Notes', 'aria-label': 'Notes', value: a.notes, onchange: attempt(e => setApp({notes: e.target.value}))}),
      h('div.row', {}, h('span.dim.sm', {}, j.events.map(e => `${STATUS[e.status]} ${day(e.at)}`).join(' · ')), h('button.plain.small.right', {onclick: attempt(async () => { await api(`jobs/${j.id}/application`, 'DELETE'); D = await api('jobs/' + j.id); drawDetail(); runQuery(j.id); })}, 'Stop tracking'))) : '',
    j.documents.length ? h('section.box', {}, h('h3', {}, 'Documents'), j.documents.map(d => h('div.row', {style: 'margin-top:5px'}, h('span.grow', {}, d.filename || (d.kind === 'resume' ? 'Resume draft' : 'Cover letter draft'), h('span.dim.sm', {}, ` · ${day(d.created_at)}`), d.used ? h('span.tag.a', {style: 'margin-left:6px'}, 'Sent') : ''),
      d.filename ? h('a', {href: `/api/documents/${d.id}/file.pdf`, target: '_blank'}, 'PDF') : '', h('button.small', {onclick: attempt(async () => (d.kind === 'resume' ? resumeEditor : letterEditor)(j, await api('documents/' + d.id)))}, 'Edit')))) : '',
    h('section', {}, h('div.row', {}, h('h2', {}, 'Description'), h('button.plain.small.right', {onclick: attempt(async () => { await api(`companies/${encodeURIComponent(j.company_key)}/hidden`, 'PUT', {hidden: true}); toast(`Hid ${j.company}.`, ['Undo', attempt(async () => { await api(`companies/${encodeURIComponent(j.company_key)}/hidden`, 'PUT', {hidden: false}); runQuery(); })]); runQuery(); })}, `Hide all from ${j.company}`)),
      j.description ? h('div.desc', {innerHTML: j.description}) : j.note ? noDesc(j) : h('p.dim', {}, h('span.spin'), ' Looking for the description')),
    h('section.box', {}, h('h3', {}, `About ${j.company}`), co.about ? h('p', {}, co.about) : '', h('p.dim', {}, [co.size ? SIZES[co.size] : '', co.team_size ? `${co.team_size.toLocaleString()} people` : '', co.yc_batch ? `YC ${co.yc_batch}` : '', co.location].filter(Boolean).join(' · ') || 'No company details yet.'),
      recent(co) ? h('p', {}, h('a', {href: safeUrl(co.funding_url), target: '_blank', rel: 'noopener noreferrer'}, `Raised ${co.funding}, ${ago(co.funded_at)}`)) : '',
      h('div.row.sm', {}, [[co.website, 'Website'], [co.careers_url, 'Careers page'], [co.yc_url, 'YC page']].filter(x => x[0]).map(([u, t]) => h('a', {href: safeUrl(u.includes('//') ? u : 'https://' + u), target: '_blank', rel: 'noopener noreferrer'}, t))),
      j.same_company.length ? [h('div.lab', {style: 'margin-top:12px'}, 'Also open here'), j.same_company.map(x => mini(x)), j.others > j.same_company.length ? h('a.sm', {href: '#jobs?company=' + encodeURIComponent(j.company_key)}, `All ${j.others + 1} postings`) : ''] : ''),
    j.similar.length ? h('section.box', {}, h('h3', {}, 'Similar jobs elsewhere'), j.similar.map(x => mini(x))) : '',
    h('p.dim.sm', {}, 'Found on ', j.links.map((l, i) => [i ? ', ' : '', h('a', {href: safeUrl(l.url), target: '_blank', rel: 'noopener noreferrer'}, srcName(l.source)), l.active ? '' : ' (no longer listed)'])));
  $('#detail').querySelectorAll('.desc a').forEach(x => x.target = '_blank');
}
const fit = n => n >= 80 ? ['Strong', 'hi'] : n >= 60 ? ['Good', 'mid'] : ['Low', 'lo'];
const HUES = [150, 200, 28, 262, 340, 90];
/** A coloured initial, so companies are easy to tell apart while scanning. */
const logo = name => h('span.logo', {'aria-hidden': 'true', style: `--h:${HUES[[...name].reduce((a, c) => a + c.charCodeAt(0), 0) % HUES.length]}`}, (name.match(/[\p{L}\p{N}]/u) || ['?'])[0].toUpperCase());
const daysTo = d => Math.round((new Date(d + 'T00:00') - new Date(today() + 'T00:00')) / 864e5);
const dueText = d => { const n = daysTo(d); return n < 0 ? 'Deadline passed' : n === 0 ? 'Closes today' : n === 1 ? 'Closes tomorrow' : n <= 21 ? `Closes in ${n} days` : `Closes ${new Date(d + 'T00:00').toLocaleDateString(undefined, {month: 'short', day: 'numeric'})}`; };
/** A compact link to a posting, used on Home and beside related jobs. */
const mini = (j, extra) => h('a.mini', {href: '#jobs?id=' + (j.id || j.job_id)}, logo(j.company), h('span.grow', {}, h('span.t', {}, j.title), h('span.m', {}, `${j.company} · ${place(j)}`)), h('span.m.end', {}, extra ?? h('span.pill.' + fit(j.score)[1], {}, j.score)));
const safeUrl = u => /^https?:\/\//i.test(u || '') ? u : '#';
function noDesc(j) {
  const t = h('textarea', {rows: 6, 'aria-label': 'Job description', placeholder: 'Paste the job description here'});
  return h('div', {}, h('p.dim', {}, j.note, ' Open the posting and paste the text here for a better match score and tailoring.'), t, h('p', {}, h('button', {onclick: attempt(async () => { await api(`jobs/${j.id}/description`, 'PUT', {text: t.value}); D = await api('jobs/' + j.id); drawDetail(); })}, 'Save description')));
}
function applyHelp() {
  const ans = S.profile.answers.filter(a => a.value);
  popup('Applying', h('p.dim', {}, 'The posting opened in a new tab. The app never submits anything for you.'), ans.map(a => h('div.row', {style: 'margin:6px 0'}, h('span.grow', {}, h('span.dim.sm', {}, a.label), h('br'), a.value), h('button.small', {onclick: async e => { await navigator.clipboard.writeText(a.value); e.target.textContent = 'Copied'; }}, 'Copy'))),
    ans.length ? '' : h('p.sm.dim', {}, 'Add answers you often retype, such as your LinkedIn link, in Settings.'),
    h('p.row', {}, h('button.primary', {onclick: attempt(async e => { const d = e.target.closest('dialog'); await setApp({status: 'applied'}); d.close(); toast('Marked as applied.'); })}, 'I applied'), h('button', {onclick: e => e.target.closest('dialog').close()}, 'Not yet')));
}
document.addEventListener('keydown', e => {
  if (shown !== 'jobs' || e.ctrlKey || e.metaKey || e.altKey || document.querySelector('dialog[open]') || /INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return;
  const i = J.items.findIndex(j => j.id === J.id);
  const go = n => { const j = J.items[n]; if (j) { openJob(j.id); document.getElementById('j' + j.id)?.scrollIntoView({block: 'nearest'}); } };
  const act = {j: () => go(i + 1), ArrowDown: () => go(i + 1), k: () => go(i - 1), ArrowUp: () => go(i - 1), s: () => D && !D.application && attempt(() => setApp({}))(), x: () => J.items[i] && attempt(hide)(J.items[i]), o: () => D && window.open(safeUrl(D.url), '_blank', 'noopener'), '/': () => $('#q').focus(), '?': showKeys}[e.key];
  if (act) { e.preventDefault(); act(); }
});

const SHORTCUTS = {'j or ↓': 'Next posting', 'k or ↑': 'Previous posting', s: 'Save', x: 'Hide', o: 'Open the application page', '/': 'Search', '?': 'This list'};
const showKeys = () => popup('Keyboard shortcuts', h('p.dim', {}, 'These work on the Jobs tab.'), h('dl.keys', {}, Object.entries(SHORTCUTS).map(([k, v]) => [h('dt', {}, h('kbd', {}, k)), h('dd', {}, v)])));
function drawTools() {
  const now = document.documentElement.dataset.theme || 'auto', next = {auto: 'light', light: 'dark', dark: 'auto'}[now];
  put($('#tools'), h('button.plain.small', {title: `Theme: ${now}. Switch to ${next}.`, 'aria-label': `Theme: ${now}. Switch to ${next}.`, onclick: () => { if (next === 'auto') { delete document.documentElement.dataset.theme; localStorage.removeItem('theme'); } else { document.documentElement.dataset.theme = next; localStorage.setItem('theme', next); } drawTools(); }}, {auto: '◐', light: '☀', dark: '☾'}[now]),
    h('button.plain.small.keysbtn', {title: 'Keyboard shortcuts', 'aria-label': 'Keyboard shortcuts', onclick: showKeys}, '?'));
}

// --------------------------------------------------------- document editors
function editor(title, sub) {
  const left = h('div'), pv = h('div.pv'), actions = h('div.row.right');
  const d = h('dialog', {onclose: async () => { d.remove(); if (D && $('#detail')) { D = await api('jobs/' + D.id); drawDetail(); } }}, h('div.ed', {}, h('header', {}, h('h2', {}, title), h('span.dim', {}, sub), actions, h('button', {onclick: () => d.close()}, 'Close')), h('div', {}, left, pv)));
  document.body.append(d); d.showModal();
  pv.append(h('div.empty', {style: 'margin:auto'}, 'The PDF preview appears here.'));
  return {d, left, pv, actions, preview: id => put(pv, h('iframe', {src: `/api/documents/${id}/file.pdf#toolbar=0&navpanes=0&view=FitH`, title: 'PDF preview'}))};
}
const needAI = () => S.tools.ai ? null : h('div.warn', {}, 'This needs a Claude API key. Add ANTHROPIC_API_KEY to the .env file and restart the app.');
const rich = t => t.split(/\*\*(.+?)\*\*/).map((x, i) => i % 2 ? h('strong', {}, x) : x);

function resumeEditor(j, doc) {
  const E = editor('Tailor resume', `${j.title}, ${j.company}`);
  const usable = S.resumes.filter(r => r.kind === 'tex');
  let sel = doc?.base || '', note = '';
  const start = () => put(E.left, needAI() || '', usable.length ? '' : h('div.warn', {}, 'Add a resume in Settings first.'), j.description ? '' : h('div.warn', {}, "This posting has no description yet, so tailoring would rely on the title. Paste the description on the job page first for a better result."),
    h('p', {}, 'Claude picks and reorders entries from all your resume versions and rewords bullets for this job. You approve every change before a PDF is made.'),
    h('p', {}, h('label.lab', {}, 'Start from', h('select', {onchange: e => sel = +e.target.value || ''}, h('option', {value: ''}, 'Closest version (automatic)'), usable.map(r => h('option', {value: r.id, selected: r.id === sel}, r.name))))),
    h('p', {}, h('label.lab', {}, 'Note for Claude (optional)', h('textarea', {placeholder: 'For example: keep the VEX experience near the top', oninput: e => note = e.target.value}))),
    h('button.primary', {disabled: !S.tools.ai || !usable.length, onclick: busy('Drafting, about 30 seconds', async () => { doc = await api(`jobs/${j.id}/tailor`, 'POST', {resume_id: sel || null, note}); review(); })}, 'Draft tailored resume'), h('p.dim.sm', {}, `Usually costs about 10¢. Sends your resume text and this posting to Claude (${S.model}).`));
  function review() {
    const P = doc.plan, move = (arr, i, n) => { if (i + n >= 0 && i + n < arr.length) { [arr[i], arr[i + n]] = [arr[i + n], arr[i]]; review(); } };
    const mv = (arr, i, name) => h('span.mv', {}, h('button.plain', {'aria-label': `Move ${name} up`, disabled: !i, onclick: () => move(arr, i, -1)}, '↑'), h('button.plain', {'aria-label': `Move ${name} down`, disabled: i === arr.length - 1, onclick: () => move(arr, i, 1)}, '↓'));
    const inBase = new Set(doc.original.map(e => e.id)), baseB = new Set(doc.original.flatMap(e => e.bullets.map(b => b.source)));
    const now = new Set(P.sections.flatMap(s => s.entries.map(e => e.id)));
    const bullet = (e, b, k) => {
      const body = h('div', {}, b.text ? [h('div.old', {}, rich(b.original), (b.merged || []).map(m => [h('br'), rich(m)])), h('div', {}, h('span.new', {}, rich(b.text)))] : h('div', {}, rich(b.original), baseB.has(b.source) ? '' : h('span.tag.a', {style: 'margin-left:6px'}, 'Added')),
        b.reason ? h('div.dim.sm', {}, b.reason) : '', b.blocked ? h('div.bad.sm', {}, b.blocked) : '');
      return h('div.bul' + (b.off ? '.off' : ''), {}, h('input', {type: 'checkbox', checked: !b.off, 'aria-label': 'Include this bullet', onchange: x => { b.off = !x.target.checked; review(); }}), body,
        h('span', {}, b.text ? h('button.small.plain', {onclick: () => { b.alt = b.text; b.text = null; review(); }}, 'Use mine') : b.alt ? h('button.small.plain', {onclick: () => { b.text = b.alt; review(); }}, 'Use new') : '',
          h('button.small.plain', {onclick: () => { const t = h('textarea', {value: b.text || b.original, 'aria-label': 'Bullet text'}); put(body, t, h('div.row', {}, h('button.small.primary', {onclick: () => { b.text = t.value.trim() && t.value.trim() !== b.original ? t.value.trim() : null; b.reason = b.text ? 'Edited by you' : ''; review(); }}, 'Done'), h('span.dim.sm', {}, '**bold**'))); t.focus(); }}, 'Edit'), mv(e.bullets, k, 'bullet')));
    };
    const top = E.left.scrollTop;
    const removed = doc.original.filter(e => !now.has(e.id));
    put(E.left, h('p', {}, doc.summary), h('p.dim.sm', {}, `Started from ${doc.base_name}. ${doc.cost ? `This draft cost ${money(doc.cost)}.` : ''}`),
      doc.gaps.length ? h('div.box', {}, h('h3', {}, 'Asked for, but not on your resume'), h('ul', {style: 'margin:4px 0;padding-left:18px'}, doc.gaps.map(g => h('li', {}, g)))) : '',
      (P.notes || []).map(n => h('div.sm.dim', {}, n)), removed.length ? h('p.sm', {}, h('strong', {}, 'Dropped from your version: '), removed.map(e => e.title).join('; ')) : '',
      P.sections.map(s => [h('h2', {style: 'margin-top:18px'}, s.name), s.entries.map((e, i) => h('div.entry' + (e.off ? '.off' : ''), {}, h('div.row', {}, h('input', {type: 'checkbox', checked: !e.off, 'aria-label': `Include ${e.title}`, onchange: x => { e.off = !x.target.checked; review(); }}), h('strong.grow', {}, e.title, inBase.has(e.id) ? '' : h('span.tag.a', {style: 'margin-left:6px'}, 'Added'), e.commented ? h('span.tag.c', {style: 'margin-left:6px'}, 'You had commented this out') : ''), mv(s.entries, i, e.title)), e.bullets.map((b, k) => bullet(e, b, k)))),
        (() => { const u = doc.unused.filter(e => !now.has(e.id) && e.section === s.name); return u.length ? h('select', {'aria-label': `Add an entry to ${s.name}`, onchange: x => { const e = u.find(y => y.id === x.target.value); s.entries.push({id: e.id, title: e.title, bullets: structuredClone(e.bullets)}); review(); }}, h('option', {}, 'Add another entry…'), u.map(e => h('option', {value: e.id}, e.title))) : ''; })()]),
      P.skills.length ? h('h2', {style: 'margin-top:18px'}, 'Skills') : '', P.skills.map(l => h('p', {}, h('label.lab', {}, l.label, h('input', {value: l.items.join(', '), onchange: x => l.items = x.target.value.split(',').map(y => y.trim()).filter(Boolean)})))));
    E.left.scrollTop = top;
    put(E.actions, h('button', {onclick: start}, 'Start over'), h('button.primary', {onclick: busy('Building', async () => {
      const r = await api('tailor/render', 'POST', {document: doc.document, plan: P}); doc.document = r.document;
      if (r.pdf) E.preview(r.document); else toast("LaTeX isn't installed, so only the .tex file was made.");
      put(files, r.pdf ? h('a.btn', {href: `/api/documents/${r.document}/file.pdf?download=true`}, 'Download PDF') : '', h('a.btn', {href: `/api/documents/${r.document}/file.tex`}, '.tex'));
      if (r.dropped.length) toast(`Cut ${r.dropped.length} to fit one page: ${r.dropped.map(x => x.replaceAll('**', '').slice(0, 60)).join('; ')}`);
      else if (r.pages > 1) toast(`This is ${r.pages} pages. Turn off a few bullets.`);
    })}, 'Build PDF'), files);
  }
  const files = h('span.row');
  if (doc) { review(); if (doc.filename) E.preview(doc.document); } else start();
}

function letterEditor(j, doc) {
  const E = editor('Cover letter', `${j.title}, ${j.company}`), files = h('span.row');
  let note = '';
  const start = () => put(E.left, needAI() || '', j.description ? '' : h('div.warn', {}, 'This posting has no description yet. Paste it on the job page first for a better letter.'),
    h('p', {}, S.custom_template ? 'Uses your template from Settings.' : 'Uses a simple built-in template. Upload your own in Settings to keep your voice.'), h('p', {}, h('label.lab', {}, 'Note for Claude (optional)', h('textarea', {oninput: e => note = e.target.value}))),
    h('button.primary', {disabled: !S.tools.ai, onclick: busy('Researching and writing, about a minute', async () => { doc = await api(`jobs/${j.id}/letter`, 'POST', {note}); review(); })}, 'Draft cover letter'), h('p.dim.sm', {}, 'Claude searches the web for facts about the company, then fills in your template. Usually costs 30 to 60¢ for a new company, and less for more letters to the same one.'));
  function review() {
    const V = doc.values;
    put(E.left, doc.cost ? h('p.dim.sm', {}, `This draft cost ${money(doc.cost)}.`) : '',
      doc.slots.map(s => { const w = s.kind === 'written'; let hint = '';
        const box = h(w ? 'textarea' : 'input', {value: V[s.id] || '', rows: 4, oninput: e => V[s.id] = e.target.value, 'aria-label': w ? s.guidance : s.id});
        return h('div', {style: 'margin-bottom:13px'}, h('div.lab', {}, w ? s.guidance : s.id.replaceAll('_', ' ').replace(/^./, c => c.toUpperCase())), box, w ? h('div.row', {style: 'margin-top:4px'}, h('div.grow', {}, h('input', {placeholder: 'What to change (optional)', 'aria-label': 'What to change', oninput: e => hint = e.target.value})), h('button', {onclick: busy('Rewriting', async () => { const r = await api('letter/rewrite', 'POST', {document: doc.document, slot: s.id, values: V, note: hint}); V[s.id] = box.value = r.text; })}, 'Rewrite')) : ''); }),
      doc.brief ? h('details.box', {}, h('summary', {}, 'Company research used'), h('div', {style: 'white-space:pre-wrap'}, doc.brief)) : '');
    put(E.actions, h('button', {onclick: start}, 'Start over'), h('button.primary', {onclick: busy('Building', async () => { const r = await api('letter/render', 'POST', {document: doc.document, values: V}); doc.document = r.document; if (r.pdf) E.preview(r.document); else toast(r.message);
      put(files, r.pdf ? h('a.btn', {href: `/api/documents/${r.document}/file.pdf?download=true`}, 'Download PDF') : '', h('a.btn', {href: `/api/documents/${r.document}/file.docx`}, '.docx')); })}, 'Build PDF'), files);
  }
  if (doc) { review(); if (doc.filename) E.preview(doc.document); } else start();
}

// ---------------------------------------------------------------- startups
let U = {view: 'funded', q: '', hardware: false, hiring: false};
function showStartups() {
  const box = h('div'), count = h('span.dim.sm');
  let items = [], seq = 0;
  const load = attempt(async more => {
    const n = ++seq, d = await api(`companies?${new URLSearchParams({...U, offset: more ? items.length : 0})}`);
    if (n !== seq) return;
    items = more ? items.concat(d.companies) : d.companies; count.textContent = `${d.total.toLocaleString()} companies`;
    put(box, ...items.map(c => h('div.co', {}, logo(c.name), h('div', {}, h('strong', {}, c.name), ' ', c.yc_batch ? h('span.tag', {}, `YC ${c.yc_batch}`) : '', ' ', recent(c) ? h('span.tag.c', {}, `Raised ${c.funding}`) : '', h('div', {}, c.about), h('div.dim.sm', {}, [c.location, c.team_size ? `${c.team_size} people` : '', c.tags.slice(0, 5).join(', ')].filter(Boolean).join(' · '))),
      h('div', {style: 'text-align:right'}, c.open ? h('a.btn.primary', {href: '#jobs?company=' + encodeURIComponent(c.key)}, `${c.open} internship${c.open > 1 ? 's' : ''}`) : h('span.dim.sm', {}, 'No internships found'), h('div.row.sm', {style: 'justify-content:flex-end;margin-top:5px'}, [[c.website, 'Website'], [c.careers_url, 'Careers'], [c.yc_url, 'YC page'], [c.funding_url, `Funding news, ${ago(c.funded_at)}`]].filter(x => x[0]).map(([u, t]) => h('a', {href: safeUrl(u.includes('//') ? u : 'https://' + u), target: '_blank', rel: 'noopener noreferrer'}, t)))))),
      items.length < d.total ? h('p', {}, h('button', {onclick: () => load(true)}, 'Show more')) : '', items.length ? '' : h('div.empty', {}, 'No companies match. Funding news builds up with each refresh.'));
  });
  let t;
  put($('#main'), h('div.page', {}, h('h1', {}, 'Startups'), h('p.dim', {}, 'Recently funded companies are often hiring before they post a job. The ones without a posting are good candidates for a direct email.'),
    h('div.row', {style: 'margin:14px 0'}, h('select', {style: 'width:auto', 'aria-label': 'Show', onchange: e => { U.view = e.target.value; load(); }}, Object.entries({funded: 'Recently funded', yc: 'Y Combinator, hiring', all: 'All startups'}).map(([k, v]) => h('option', {value: k, selected: U.view === k}, v))),
      h('input', {type: 'search', style: 'width:260px', placeholder: 'Name, topic or city', 'aria-label': 'Search companies', value: U.q, oninput: e => { clearTimeout(t); t = setTimeout(() => { U.q = e.target.value; load(); }, 220); }}), h('label.check', {}, h('input', {type: 'checkbox', checked: U.hardware, onchange: e => { U.hardware = e.target.checked; load(); }}), 'Hardware and robotics'), h('label.check', {}, h('input', {type: 'checkbox', checked: U.hiring, onchange: e => { U.hiring = e.target.checked; load(); }}), 'With internships'), count), box));
  load();
}

// ------------------------------------------------------------ applications
let appView = 'board';
const showApplications = attempt(async () => {
  const rows = await api('applications');
  const setStatus = attempt(async (r, status) => { await api(`jobs/${r.job_id}/application`, 'PUT', {status, notes: r.notes, follow_up: r.follow_up, applied_on: r.applied_on || (status === 'applied' ? today() : null)}); showApplications(); });
  const link = r => h('a', {href: '#jobs?id=' + r.job_id}, r.title);
  const due = rows.filter(r => r.follow_up && r.follow_up <= today() && !['offer', 'rejected'].includes(r.status));
  const statusSel = r => h('select', {'aria-label': `Status of ${r.title}`, onchange: e => setStatus(r, e.target.value)}, Object.entries(STATUS).map(([k, v]) => h('option', {value: k, selected: r.status === k}, v)));
  put($('#main'), h('div.page', {style: 'max-width:1240px'}, h('div.row', {}, h('h1', {}, 'Applications'), h('span.right'), h('button', {onclick: () => { appView = appView === 'board' ? 'table' : 'board'; showApplications(); }}, appView === 'board' ? 'Show as table' : 'Show as board'), rows.length ? h('a.btn', {href: '/api/applications.csv'}, 'Export CSV') : ''),
    rows.length ? (() => { const sent = rows.filter(r => r.status !== 'saved'), talked = sent.filter(r => ['assessment', 'interview', 'offer'].includes(r.status)), t = (n, l) => h('div.tile', {}, h('span.n', {}, n), h('span', {}, l));
      return h('div.tiles', {}, t(rows.length - sent.length, 'Saved to apply'), t(sent.length, 'Applied'), t(talked.length, 'Moved forward'), t(sent.length ? Math.round(talked.length / sent.length * 100) + '%' : 'None yet', 'Reply rate')); })() : '',
    due.length ? h('div.warn', {}, h('strong', {}, 'Follow up: '), due.map((r, i) => [i ? ', ' : '', h('a', {href: '#jobs?id=' + r.job_id}, `${r.company}, ${r.title}`)])) : '',
    !rows.length ? h('div.empty', {}, 'Nothing tracked yet. Press ☆ on any posting to save it here, then move it along as you apply.', h('p', {}, h('a.btn.primary', {href: '#jobs'}, 'Browse jobs'))) : appView === 'board'
      ? h('div.board', {}, Object.entries(STATUS).map(([k, v]) => { const mine = rows.filter(r => r.status === k);
          const col = h('div.col', {ondragover: e => { e.preventDefault(); col.classList.add('over'); }, ondragleave: () => col.classList.remove('over'), ondrop: e => { e.preventDefault(); const r = rows.find(x => x.job_id === +e.dataTransfer.getData('text')); if (r && r.status !== k) setStatus(r, k); else col.classList.remove('over'); }}, h('h3', {}, v, h('span.dim', {}, mine.length)),
            mine.map(r => h('div.card', {draggable: true, ondragstart: e => e.dataTransfer.setData('text', r.job_id)}, link(r), h('div.dim.sm', {}, `${r.company} · ${place(r)}`), r.status === 'saved' && r.deadline && daysTo(r.deadline) >= 0 ? h('div.sm.due', {}, dueText(r.deadline)) : '', r.active ? '' : h('span.tag.r', {}, 'Posting closed'), r.follow_up ? h('div.sm', {}, `Follow up ${r.follow_up}`) : '', statusSel(r)))); return col; }))
      : h('div.scroll', {}, h('table', {}, h('thead', {}, h('tr', {}, ['Company', 'Job', 'Status', 'Applied', 'Follow up', 'Notes'].map(x => h('th', {}, x)))), h('tbody', {}, rows.map(r => h('tr', {}, h('td', {}, r.company), h('td', {}, link(r)), h('td', {}, statusSel(r)), h('td', {}, r.applied_on || ''), h('td', {}, r.follow_up || ''), h('td.sm', {}, r.notes))))))));
});

// ---------------------------------------------------------------- settings
const PRESETS = {
  'Embedded and robotics': ['embedded', 'robotics', 'hardware'], 'Software': ['swe', 'ai'], 'Business': ['business', 'product'],
};
function bookmarklet() {
  const fn = `(()=>{const m=n=>{const e=document.querySelector('meta[property="'+n+'"]');return e?e.content:''};let j={};for(const s of document.querySelectorAll('script[type="application/ld+json"]')){try{const w=[JSON.parse(s.textContent)];while(w.length){const x=w.pop();if(Array.isArray(x))w.push(...x);else if(x&&typeof x=='object'){if(x['@type']=='JobPosting')j=x;w.push(...Object.values(x).filter(v=>v&&typeof v=='object'))}}}catch(e){}}const T=document.createElement('div');const sel=String(getSelection()).trim();const main=document.querySelector('main,[role=main],article')||document.body;const a=[].concat(j.jobLocation||[]).map(l=>l&&l.address||{}).map(a=>[a.addressLocality,a.addressRegion,a.addressCountry&&a.addressCountry.name||a.addressCountry].filter(Boolean).join(', ')).join('; ');const h1=document.querySelector('h1');const d={url:location.href,title:j.title||(h1&&h1.innerText.trim())||m('og:title')||document.title,company:(j.hiringOrganization&&j.hiringOrganization.name)||m('og:site_name')||location.hostname.replace(/^(www|careers|jobs)\\./,'').split('.')[0],location:a,description:(sel||main.innerText||'').slice(0,60000)};window.open('${location.origin}/clip#'+encodeURIComponent(JSON.stringify(d)),'_blank')})()`;
  return 'javascript:' + encodeURIComponent(fn);
}
function showSettings() {
  const p = structuredClone(S.profile), first = !p.setup_done;
  const multi = (key, opts) => h('div.opt', {}, Object.entries(opts).map(([v, t]) => h('label', {}, h('input', {type: 'checkbox', checked: p[key].includes(v), onchange: e => { p[key] = e.target.checked ? [...p[key], v] : p[key].filter(x => x !== v); }}), t)));
  const text = (key, ph) => h('input', {value: p[key], placeholder: ph || '', 'aria-label': ph || key, oninput: e => p[key] = e.target.value});
  const fields = h('div', {}, multi('categories', S.categories));
  const line = (label, ...kids) => [h('div.lab', {}, label), h('div', {}, kids)];
  const terms = S.terms;
  const answers = h('div');
  const drawAnswers = () => put(answers, ...p.answers.map((a, i) => h('div.row', {style: 'margin-bottom:5px'}, h('input', {style: 'width:170px', placeholder: 'Label, e.g. LinkedIn', 'aria-label': 'Label', value: a.label || '', oninput: e => a.label = e.target.value}), h('div.grow', {}, h('input', {placeholder: 'Answer', 'aria-label': 'Answer', value: a.value || '', oninput: e => a.value = e.target.value})), h('button.plain', {'aria-label': 'Remove', onclick: () => { p.answers.splice(i, 1); drawAnswers(); }}, '×'))), h('button.small', {onclick: () => { p.answers.push({label: '', value: ''}); drawAnswers(); }}, 'Add answer'));
  drawAnswers();
  const saveProfile = async () => { p.answers = p.answers.filter(a => a.label || a.value); await api('profile', 'PUT', {...p, setup_done: true}); await loadState(); F = null; };
  const path = h('input', {placeholder: '~/github/resume', 'aria-label': 'Folder or file path'});
  const reload = async () => { await loadState(); showSettings(); };
  const file = (accept, fn) => h('input', {type: 'file', accept, style: 'width:auto', onchange: attempt(async e => { const d = new FormData(); d.append('file', e.target.files[0]); await fn(d); })});
  const addPath = async () => { const r = await api('resumes/path', 'POST', {path: path.value}); toast(`Added ${r.length} resume${r.length > 1 ? 's' : ''}.`); const mine = structuredClone(p); await loadState(); S.profile = {...mine, setup_done: S.profile.setup_done}; showSettings(); };
  const resumes = h('section.sec', {}, h('h2', {}, 'Resumes'), h('p.dim', {}, 'Add every version you have. LaTeX files can be tailored directly. PDF and Word files work for matching, and Claude can convert them for tailoring. Your original files are never changed.'),
    S.resumes.length ? h('table', {}, h('tbody', {}, S.resumes.map(r => h('tr', {}, h('td', {}, h('strong', {}, r.name), h('div.dim.sm', {}, r.source.startsWith('builder:') ? 'From the resume builder' : r.source || 'Uploaded')), h('td', {}, `${r.skills.length} skills recognized`), h('td', {}, r.kind === 'tex' ? 'Ready to tailor' : h('button.small', {disabled: !S.tools.ai, onclick: busy('Converting', async () => { await api(`resumes/${r.id}/convert`, 'POST'); await reload(); })}, 'Convert for tailoring')), h('td', {}, h('button.plain.small', {onclick: attempt(async () => { await api('resumes/' + r.id, 'DELETE'); await reload(); })}, 'Remove')))))) : '',
    h('div.row', {style: 'margin-top:10px'}, h('div.grow', {}, path), h('button', {onclick: busy('Adding', addPath)}, 'Add from folder or file'), h('span.dim', {}, 'or'), file('.tex,.pdf,.docx,.txt,.md', async d => { const r = await api('resumes', 'POST', d); toast(r.message); await reload(); })));
  const profile = h('section.sec', {}, h('h2', {}, first ? 'What are you looking for?' : 'What you are looking for'), h('div.form', {},
    line('Name', h('div.row', {}, h('div.grow', {}, text('first_name', 'First name')), h('div.grow', {}, text('last_name', 'Last name')))),
    line('Fields', h('div.row', {style: 'margin-bottom:7px'}, Object.entries(PRESETS).map(([n, v]) => h('button.small', {onclick: () => { p.categories = [...v]; put(fields, multi('categories', S.categories)); }}, n))), fields),
    line('Terms', multi('terms', Object.fromEntries([...new Set([...terms, ...p.terms])].map(t => [t, t])))),
    line('Countries', multi('countries', COUNTRY)),
    line('Preferred cities', h('input', {value: p.cities.join(', '), placeholder: 'Toronto, Waterloo, San Francisco', 'aria-label': 'Preferred cities', oninput: e => p.cities = e.target.value.split(',').map(x => x.trim()).filter(Boolean)})),
    line('Studying for', h('select', {style: 'width:auto', 'aria-label': 'Studying for', onchange: e => p.level = e.target.value}, Object.entries(LEVELS).map(([k, v]) => h('option', {value: k, selected: p.level === k}, v)))),
    line('Work authorization', multi('authorized', {CA: 'Can work in Canada without a permit', US: "Don't need US visa sponsorship"}), h('label.check', {style: 'margin-top:6px'}, h('input', {type: 'checkbox', checked: p.us_person, onchange: e => p.us_person = e.target.checked}), 'US person (citizen or green card), so ITAR and clearance roles are possible')),
    line('Saved answers', h('p.dim.sm', {style: 'margin-top:0'}, 'Things you retype on every application. Labels also fill matching {{placeholders}} in your cover letter.'), answers),
    first ? '' : line('AI', h('label.check', {}, h('input', {type: 'checkbox', checked: p.ai_funding, onchange: e => p.ai_funding = e.target.checked}), 'Use Claude to read unclear funding headlines during refresh'), h('p.dim.sm', {}, S.tools.ai ? `Using ${S.model}. Spent about ${money(S.spent)} so far.` : 'No API key found.', ' Tailoring sends your resume and the posting to Anthropic, which keeps them for 30 days on this model.'))),
    h('p', {style: 'margin-top:16px'}, h('button.primary', {onclick: busy('Saving', async () => { await saveProfile(); if (first) { if (!S.last_refresh) await startRefresh(); location.hash = 'jobs'; } else { toast('Saved. Match scores updated.'); showSettings(); } })}, first ? 'Save and show jobs' : 'Save')));
  put($('#main'), h('div.page' + (first ? '' : '.withnav'), {}, first ? '' : h('nav.secnav', {id: 'secnav', 'aria-label': 'Settings sections'}), h('h1', {}, first ? 'Set up your board' : 'Settings'), first ? h('p.dim', {}, 'Everything is stored on this computer. You can change any of it later.') : '', resumes, profile, first ? '' : [
    h('section.sec', {}, h('h2', {}, 'Cover letter template'), h('p.dim', {}, 'A Word file with {{placeholders}}. Use {{company}} or {{role}} for facts, and {{? guidance}} where Claude should write a sentence or two.'), h('div.row', {}, h('a.btn', {href: '/api/letter/template'}, S.custom_template ? 'Download current template' : 'Download the built-in template'), file('.docx', async d => { const r = await api('letter/template', 'POST', d); toast(`Template saved with ${r.length} placeholders.`); await reload(); }))),
    h('section.sec', {}, h('h2', {}, 'Clipper'), h('p', {}, 'Drag this link to your bookmarks bar: ', h('a.btn', {href: bookmarklet(), onclick: e => e.preventDefault()}, 'Save to board')), h('p.dim', {}, 'Click it on any job page to save that posting here. It works on LinkedIn, Handshake and company sites that block automated access. Select the description first if the page is cluttered.')),
    h('section.sec', {}, h('h2', {}, 'Watchlist'), h('p.dim', {}, 'Edit config/companies.yaml to change it.'), h('div.row', {}, h('button', {onclick: busy('Checking in Chrome', async () => { const r = await api('browser', 'POST'); await loadState(); showSettings(); toast(r.map(x => `${x.company}: ${x.status === 'ok' ? x.count + ' found' : x.status}`).join(', ')); })}, 'Check browser sites'), h('span.dim.sm', {}, 'Opens a Chrome window and reads the career pages marked below. Sites that refuse are left alone for a day.')),
      h('div.scroll', {}, h('table', {}, h('thead', {}, h('tr', {}, ['Company', 'Open internships', 'Browser check', ''].map(x => h('th', {}, x)))), h('tbody', {}, S.watchlist.map(w => { const b = S.browser_sites[w.name]; return h('tr', {}, h('td', {}, w.name), h('td', {}, w.open || h('span.dim', {}, 'None found')), h('td.sm', {}, !w.browser ? '' : !b ? 'Not checked yet' : `${b.status === 'ok' ? b.count + ' found' : b.status === 'blocked' ? 'Blocked' : 'Failed'}, ${since(b.at)}`), h('td', {}, w.search ? h('a', {href: safeUrl(w.search), target: '_blank', rel: 'noopener noreferrer'}, 'Search their site') : '')); })))),
      h('p', {}, 'Check these yourself and use the clipper: ', S.manual_sites.map((m, i) => [i ? ', ' : '', h('a', {href: safeUrl(m.url.replace('{query}', encodeURIComponent(S.categories[p.categories[0]] ? S.categories[p.categories[0]].split(' & ')[0] : ''))), target: '_blank', rel: 'noopener noreferrer'}, m.name)]))),
    h('section.sec', {}, h('h2', {}, 'Sources'), h('p.dim', {}, S.shared ? `Your board also syncs with a shared daily update, last built ${since(S.shared)}. ` : '', 'A weekly check on GitHub retires dead sources and adds new ones.'), h('div.scroll', {}, h('table', {}, h('thead', {}, h('tr', {}, ['Source', 'Status', 'Found', 'Last run', 'Notes'].map(x => h('th', {}, x)))), h('tbody', {}, S.sources.map(s => h('tr', {}, h('td', {}, SOURCES[s.name] || s.name), h('td', {}, s.ok ? '✓ Working' : h('span.bad', {}, '✕ Failed')), h('td', {}, (s.count || 0).toLocaleString()), h('td', {}, since(s.ran_at)), h('td.sm.dim', {}, s.message)))))), S.retired.length ? h('p.dim.sm', {}, 'Retired: ', S.retired.map(x => `${x.label || x.name} (${x.reason})`).join('; ')) : ''),
    S.hidden_companies.length ? h('section.sec', {}, h('h2', {}, 'Hidden companies'), h('div.chips', {}, S.hidden_companies.map(c => h('button.small', {onclick: attempt(async () => { await api(`companies/${encodeURIComponent(c.key)}/hidden`, 'PUT', {hidden: false}); await reload(); })}, `${c.name} ×`)))) : ''
  ]));
  if (!first) put($('#secnav'), [...document.querySelectorAll('.sec > h2')].map(x => h('button.plain', {onclick: () => x.scrollIntoView({behavior: matchMedia('(prefers-reduced-motion:reduce)').matches ? 'auto' : 'smooth'})}, x.textContent)));
}

export {$, h, put, api, toast, attempt, busy, popup, rich, S, loadState};

// ------------------------------------------------------------------- start
(async () => {
  try { await api('visit', 'POST'); await loadState(); } catch (e) { put($('#main'), h('div.empty', {}, e.message)); return; }
  drawSync(); drawTools(); addEventListener('hashchange', route); route();
})();
