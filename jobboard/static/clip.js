const f = document.getElementById('f'), msg = document.getElementById('msg');
try {
  const d = JSON.parse(decodeURIComponent(location.hash.slice(1)));
  for (const k of ['title', 'company', 'location', 'url', 'description']) f.elements[k].value = String(d[k] || '');
} catch { msg.textContent = 'Nothing was passed in. Fill in the details yourself.'; }
history.replaceState(null, '', '/clip');
f.addEventListener('submit', async e => {
  e.preventDefault();
  const r = await fetch('/api/clip', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(Object.fromEntries(new FormData(f)))});
  const d = await r.json();
  if (!r.ok) { msg.textContent = typeof d.detail === 'string' ? d.detail : 'Check the link, title and company.'; return; }
  msg.replaceChildren(d.added ? 'Saved. ' : 'Already on your board, now marked saved. ', Object.assign(document.createElement('a'), {href: '/#jobs?id=' + d.id, textContent: 'Open it'}));
});
