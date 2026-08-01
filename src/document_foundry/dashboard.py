DASHBOARD_HTML = r'''<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Nerdo's Document Foundry</title>
  <style>
    :root {
      color-scheme: light;
      --bg: #f5f6f8;
      --panel: #ffffff;
      --line: #d8dce3;
      --text: #17191d;
      --muted: #636b77;
      --accent: #20242b;
      --soft: #eef0f4;
      --danger: #a11b1b;
      --warning: #765700;
    }
    * { box-sizing: border-box; }
    body { margin: 0; min-height: 100vh; font: 15px/1.45 system-ui, sans-serif; color: var(--text); background: var(--bg); }
    button, input { font: inherit; }
    button { cursor: pointer; }
    [hidden] { display: none !important; }
    .app { min-height: 100vh; display: grid; grid-template-columns: 290px minmax(0, 1fr); }
    aside { border-right: 1px solid var(--line); background: var(--panel); padding: 1.25rem; }
    .brand { margin-bottom: 1rem; }
    .brand h1 { margin: 0; font-size: 1.15rem; }
    .brand p { margin: .25rem 0 .75rem; color: var(--muted); font-size: .9rem; }
    .session-row, .superuser-tools { display: flex; flex-wrap: wrap; align-items: center; gap: .45rem; }
    .superuser-tools { margin-top: .55rem; padding: .65rem; border: 1px solid var(--line); border-radius: .4rem; background: #fafbfc; }
    .superuser-tools label { display: inline-flex; align-items: center; gap: .35rem; color: var(--muted); font-size: .85rem; }
    .new-folder { display: grid; grid-template-columns: minmax(0,1fr) auto; gap: .5rem; margin-bottom: 1rem; }
    input[type="text"], input[type="file"], input[type="password"] { width: 100%; border: 1px solid var(--line); border-radius: .35rem; padding: .6rem .7rem; background: #fff; }
    button, .button-link { border: 1px solid var(--line); border-radius: .35rem; padding: .55rem .75rem; background: #fff; color: var(--text); }
    .button-link { display: inline-flex; align-items: center; justify-content: center; text-decoration: none; white-space: nowrap; }
    button.primary { background: var(--accent); border-color: var(--accent); color: #fff; }
    button.danger { border-color: #d9a9a9; color: var(--danger); }
    button:disabled { cursor: default; opacity: .55; }
    .folders { display: grid; gap: .35rem; }
    .folder { width: 100%; display: grid; grid-template-columns: minmax(0,1fr) auto; gap: .75rem; text-align: left; padding: .7rem; border-color: transparent; background: transparent; }
    .folder:hover, .folder.active { background: var(--soft); border-color: var(--line); }
    .folder.archived { opacity: .65; }
    .folder-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .folder-name small { display: block; color: var(--warning); font-size: .72rem; text-transform: uppercase; letter-spacing: .04em; }
    .folder-count { color: var(--muted); font-variant-numeric: tabular-nums; }
    main { min-width: 0; padding: 1.5rem 2rem 3rem; }
    .top { display: flex; align-items: flex-start; justify-content: space-between; gap: 1rem; margin-bottom: 1.25rem; }
    .folder-heading { display: flex; align-items: baseline; flex-wrap: wrap; gap: .75rem; }
    .top h2 { margin: 0; font-size: 1.55rem; }
    .download-all { border: 0; padding: 0; color: #a11b1b; background: transparent; }
    .download-all:hover { text-decoration: underline; }
    .top p { margin: .25rem 0 0; color: var(--muted); }
    .top-actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: .5rem; }
    .upload { background: var(--panel); border: 1px solid var(--line); border-radius: .5rem; padding: 1rem; display: grid; grid-template-columns: minmax(0,1fr) auto; gap: .75rem; align-items: end; }
    .upload label { display: grid; gap: .35rem; color: var(--muted); font-size: .9rem; }
    .tabs { display: flex; gap: .25rem; margin: 1.25rem 0 .75rem; border-bottom: 1px solid var(--line); }
    .tab { border: 0; border-bottom: 2px solid transparent; border-radius: 0; background: transparent; padding: .65rem .85rem; }
    .tab.active { border-bottom-color: var(--accent); font-weight: 650; }
    .documents { background: var(--panel); border: 1px solid var(--line); border-radius: .5rem; overflow: hidden; }
    .row { display: grid; grid-template-columns: minmax(220px, 1.8fr) minmax(110px,.7fr) minmax(145px,.8fr) auto; gap: 1rem; align-items: center; padding: .85rem 1rem; border-top: 1px solid var(--line); }
    .row:first-child { border-top: 0; }
    .row.header { color: var(--muted); font-size: .82rem; background: #fafbfc; }
    .filename { min-width: 0; }
    .filename strong { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .filename small { display: block; color: var(--muted); margin-top: .15rem; }
    .status { display: inline-flex; width: max-content; border-radius: 999px; padding: .18rem .5rem; background: var(--soft); font-size: .8rem; }
    .status.complete { background: #e5f4ea; }
    .status.failed, .status.quarantined { background: #f8e5e5; color: var(--danger); }
    .actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: .4rem; }
    .empty { padding: 3rem 1rem; text-align: center; color: var(--muted); }
    .message { min-height: 1.4rem; margin: .65rem 0 0; color: var(--muted); }
    .message.error { color: var(--danger); }
    dialog { width: min(900px, calc(100vw - 2rem)); border: 1px solid var(--line); border-radius: .5rem; padding: 0; }
    dialog header { display:flex; justify-content:space-between; align-items:center; gap: 1rem; padding: .85rem 1rem; border-bottom:1px solid var(--line); }
    dialog pre { margin:0; padding:1rem; max-height:70vh; overflow:auto; white-space:pre-wrap; }
    .trace-list { max-height: 70vh; overflow: auto; }
    .trace-row { display: grid; grid-template-columns: minmax(0,1fr) auto auto; gap: 1rem; align-items: center; padding: .65rem 1rem; border-top: 1px solid var(--line); }
    .trace-row:first-child { border-top: 0; }
    .trace-path { min-width: 0; overflow-wrap: anywhere; font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: .85rem; }
    .trace-meta { color: var(--muted); font-size: .8rem; white-space: nowrap; }
    @media (max-width: 850px) {
      .app { grid-template-columns: 1fr; }
      aside { border-right: 0; border-bottom: 1px solid var(--line); }
      main { padding: 1.25rem; }
      .top { display: grid; }
      .top-actions { justify-content: flex-start; }
      .row { grid-template-columns: minmax(0,1fr); gap: .4rem; }
      .row.header { display: none; }
      .actions { justify-content: flex-start; }
      .upload { grid-template-columns: 1fr; }
      .trace-row { grid-template-columns: minmax(0,1fr); gap: .35rem; }
    }
  </style>
</head>
<body>
<div class="app">
  <aside>
    <div class="brand">
      <h1>Nerdo's Document Foundry</h1>
      <p>Persistent document-processing folders</p>
      <div class="session-row">
        <button id="superuser-login" type="button">Superuser login</button>
        <span id="session-label" class="trace-meta"></span>
      </div>
      <div id="superuser-tools" class="superuser-tools" hidden>
        <label><input id="show-archived" type="checkbox"> Show archived</label>
        <button id="all-traces" type="button">All traces</button>
        <button id="superuser-logout" type="button">Log out</button>
      </div>
    </div>
    <form id="new-folder" class="new-folder">
      <input id="folder-name" type="text" maxlength="120" placeholder="New folder" required>
      <button type="submit">Add</button>
    </form>
    <nav id="folders" class="folders" aria-label="Document folders"></nav>
  </aside>

  <main>
    <div class="top">
      <div>
        <div class="folder-heading">
          <h2 id="selected-name">Loading…</h2>
          <a id="download-all" class="button-link download-all" href="#" hidden>Download all</a>
        </div>
        <p id="selected-summary"></p>
      </div>
      <div class="top-actions">
        <button id="rename-folder" type="button">Rename</button>
        <button id="archive-folder" type="button">Archive</button>
        <button id="delete-folder" class="danger" type="button">Delete</button>
        <button id="process-all" class="primary" type="button">Process all unprocessed</button>
      </div>
    </div>

    <form id="upload" class="upload">
      <label>
        Add documents to this folder
        <input id="files" type="file" multiple required>
      </label>
      <button class="primary" type="submit">Upload as unprocessed</button>
    </form>
    <div id="message" class="message"></div>

    <div class="tabs" role="tablist">
      <button class="tab active" data-state="unprocessed" type="button">Unprocessed <span id="unprocessed-count">0</span></button>
      <button class="tab" data-state="processed" type="button">Processed <span id="processed-count">0</span></button>
      <button id="all-tab" class="tab" data-state="all" type="button" hidden>All <span id="all-count">0</span></button>
    </div>

    <section id="documents" class="documents"></section>
  </main>
</div>

<dialog id="metadata-dialog">
  <header><strong>Document metadata</strong><button id="close-metadata" type="button">Close</button></header>
  <pre id="metadata"></pre>
</dialog>

<dialog id="traces-dialog">
  <header><strong id="traces-title">Traces</strong><button id="close-traces" type="button">Close</button></header>
  <div id="trace-list" class="trace-list"></div>
</dialog>

<script>
const state = {
  folders: [],
  selected: localStorage.getItem('document-foundry-folder') || null,
  bucket: 'unprocessed',
  jobs: [],
  superuser: false,
  superuserConfigured: false,
  showArchived: localStorage.getItem('document-foundry-show-archived') === 'true',
};
const el = id => document.getElementById(id);
const escapeHtml = value => String(value ?? '').replace(/[&<>'"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c]));
const formatBytes = value => {
  if (!Number.isFinite(value)) return '';
  const units = ['B','KB','MB','GB']; let n = value; let i = 0;
  while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
  return `${n.toFixed(i ? 1 : 0)} ${units[i]}`;
};
const formatDate = value => value ? new Date(value).toLocaleString() : '';
const encodePath = value => String(value).split('/').map(encodeURIComponent).join('/');

async function api(url, options = {}) {
  const response = await fetch(url, options);
  if (response.status === 204) return null;
  let payload;
  try { payload = await response.json(); } catch { payload = null; }
  if (!response.ok) throw new Error(payload?.detail || `${response.status} ${response.statusText}`);
  return payload;
}
function message(text = '', error = false) {
  el('message').textContent = text;
  el('message').className = error ? 'message error' : 'message';
}
function selectedFolder() { return state.folders.find(folder => folder.id === state.selected); }

async function loadSession() {
  const session = await api('/v1/session');
  state.superuser = Boolean(session.superuser);
  state.superuserConfigured = Boolean(session.superuser_configured);
  if (!state.superuser) state.showArchived = false;
  el('superuser-login').hidden = state.superuser;
  el('superuser-login').disabled = !state.superuserConfigured;
  el('superuser-login').textContent = state.superuserConfigured ? 'Superuser login' : 'Superuser not configured';
  el('superuser-tools').hidden = !state.superuser;
  el('session-label').textContent = state.superuser ? 'Superuser' : '';
  el('show-archived').checked = state.showArchived;
  el('all-tab').hidden = !state.superuser;
  if (!state.superuser && state.bucket === 'all') state.bucket = 'unprocessed';
}

async function loadFolders(selectNewest = false) {
  const query = state.superuser && state.showArchived ? '?include_archived=true' : '';
  state.folders = await api(`/v1/folders${query}`);
  if (!state.folders.length) {
    state.selected = null;
    renderFolders();
    renderEmptySelection();
    return;
  }
  if (selectNewest || !state.folders.some(folder => folder.id === state.selected)) {
    state.selected = state.folders.find(folder => folder.id === 'inbox')?.id || state.folders[state.folders.length - 1].id;
  }
  localStorage.setItem('document-foundry-folder', state.selected);
  renderFolders();
  await loadJobs();
}
function renderFolders() {
  el('folders').innerHTML = state.folders.map(folder => `
    <button class="folder ${folder.id === state.selected ? 'active' : ''} ${folder.archived ? 'archived' : ''}" data-folder="${escapeHtml(folder.id)}" type="button">
      <span class="folder-name">${escapeHtml(folder.name)}${folder.archived ? '<small>Archived</small>' : ''}</span>
      <span class="folder-count">${folder.unprocessed_count}/${folder.processed_count}</span>
    </button>`).join('');
  document.querySelectorAll('[data-folder]').forEach(button => button.addEventListener('click', async () => {
    state.selected = button.dataset.folder;
    localStorage.setItem('document-foundry-folder', state.selected);
    renderFolders();
    await loadJobs();
  }));
}
function renderEmptySelection() {
  el('selected-name').textContent = 'No folders';
  el('selected-summary').textContent = '';
  el('documents').innerHTML = '<div class="empty">No folders are available.</div>';
  el('upload').hidden = true;
  el('process-all').disabled = true;
  el('rename-folder').disabled = true;
  el('archive-folder').disabled = true;
  el('delete-folder').disabled = true;
}
async function loadJobs() {
  const folder = selectedFolder();
  if (!folder) return renderEmptySelection();
  const archived = Boolean(folder.archived);
  el('selected-name').textContent = folder.name;
  el('selected-summary').textContent = `${folder.unprocessed_count} unprocessed · ${folder.processed_count} processed${archived ? ' · archived' : ''}`;
  el('unprocessed-count').textContent = folder.unprocessed_count;
  el('processed-count').textContent = folder.processed_count;
  el('all-count').textContent = folder.document_count;
  el('download-all').href = `/v1/folders/${encodeURIComponent(folder.id)}/markdown.zip`;
  el('download-all').hidden = folder.processed_count === 0;
  el('upload').hidden = archived;
  el('process-all').hidden = archived;
  el('process-all').disabled = archived || folder.unprocessed_count === 0;
  el('rename-folder').disabled = false;
  el('archive-folder').textContent = archived ? 'Restore' : 'Archive';
  el('archive-folder').disabled = folder.id === 'inbox' || (archived && !state.superuser);
  el('delete-folder').disabled = folder.id === 'inbox';
  state.jobs = await api(`/v1/folders/${encodeURIComponent(folder.id)}/jobs?state=${state.bucket}`);
  renderJobs();
}
function renderJobs() {
  if (!state.jobs.length) {
    el('documents').innerHTML = `<div class="empty">No ${escapeHtml(state.bucket)} documents in this folder.</div>`;
    return;
  }
  const folder = selectedFolder();
  const rows = state.jobs.map(job => {
    const processButton = !folder?.archived && job.status !== 'complete'
      ? `<button data-process="${escapeHtml(job.id)}" type="button">${job.status === 'received' ? 'Process' : 'Retry'}</button>` : '';
    const markdownButtons = job.status === 'complete'
      ? `<a class="button-link" href="/v1/jobs/${encodeURIComponent(job.id)}/markdown/view" target="_blank" rel="noopener">View</a><a class="button-link" href="/v1/jobs/${encodeURIComponent(job.id)}/markdown">Download</a>` : '';
    const traceButton = state.superuser ? `<button data-traces="${escapeHtml(job.id)}" data-name="${escapeHtml(job.original_filename)}" type="button">Traces</button>` : '';
    return `<div class="row">
      <div class="filename"><strong title="${escapeHtml(job.original_filename)}">${escapeHtml(job.original_filename)}</strong><small>${escapeHtml(job.processor || job.extension || 'unknown type')}</small></div>
      <div><span class="status ${escapeHtml(job.status)}">${escapeHtml(job.status)}</span></div>
      <div>${escapeHtml(formatDate(job.created_at))}</div>
      <div class="actions">${processButton}${markdownButtons}<a class="button-link" href="/v1/jobs/${encodeURIComponent(job.id)}/source">Source</a>${traceButton}<button data-meta="${escapeHtml(job.id)}" type="button">Details</button></div>
    </div>`;
  }).join('');
  el('documents').innerHTML = `<div class="row header"><div>Document</div><div>Status</div><div>Added</div><div></div></div>${rows}`;
  document.querySelectorAll('[data-process]').forEach(button => button.addEventListener('click', () => processOne(button.dataset.process)));
  document.querySelectorAll('[data-meta]').forEach(button => button.addEventListener('click', () => showMetadata(button.dataset.meta)));
  document.querySelectorAll('[data-traces]').forEach(button => button.addEventListener('click', () => showJobTraces(button.dataset.traces, button.dataset.name)));
}
async function refresh() { await loadFolders(false); }
async function processOne(jobId) {
  message('Processing document…');
  try {
    await api(`/v1/jobs/${encodeURIComponent(jobId)}/run`, {method:'POST'});
    message('Processing finished.');
    await refresh();
  } catch (error) { message(error.message, true); }
}
async function showMetadata(jobId) {
  try {
    const job = await api(`/v1/jobs/${encodeURIComponent(jobId)}`);
    el('metadata').textContent = JSON.stringify(job, null, 2);
    el('metadata-dialog').showModal();
  } catch (error) { message(error.message, true); }
}
function renderTraceList(records, hrefFor) {
  if (!records.length) {
    el('trace-list').innerHTML = '<div class="empty">No trace files found.</div>';
    return;
  }
  el('trace-list').innerHTML = records.map(record => `<div class="trace-row">
    <div class="trace-path">${escapeHtml(record.path)}</div>
    <div class="trace-meta">${escapeHtml(formatBytes(record.size_bytes))} · ${escapeHtml(formatDate(record.modified_at))}</div>
    <a class="button-link" href="${hrefFor(record.path)}" target="_blank" rel="noopener">Open</a>
  </div>`).join('');
}
async function showJobTraces(jobId, name) {
  try {
    const records = await api(`/v1/jobs/${encodeURIComponent(jobId)}/traces`);
    el('traces-title').textContent = `Traces — ${name}`;
    renderTraceList(records, path => `/v1/jobs/${encodeURIComponent(jobId)}/traces/${encodePath(path)}`);
    el('traces-dialog').showModal();
  } catch (error) { message(error.message, true); }
}
async function showAllTraces() {
  try {
    const records = await api('/v1/superuser/traces');
    el('traces-title').textContent = 'All persistent traces';
    renderTraceList(records, path => `/v1/superuser/traces/${encodePath(path)}`);
    el('traces-dialog').showModal();
  } catch (error) { message(error.message, true); }
}

function setBucket(bucket) {
  state.bucket = bucket;
  document.querySelectorAll('.tab').forEach(tab => tab.classList.toggle('active', tab.dataset.state === bucket));
}
document.querySelectorAll('.tab').forEach(button => button.addEventListener('click', async () => {
  setBucket(button.dataset.state);
  await loadJobs();
}));
el('new-folder').addEventListener('submit', async event => {
  event.preventDefault();
  const name = el('folder-name').value.trim();
  if (!name) return;
  try {
    const folder = await api('/v1/folders', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({name})});
    el('folder-name').value = '';
    state.selected = folder.id;
    await loadFolders(false);
  } catch (error) { message(error.message, true); }
});
el('rename-folder').addEventListener('click', async () => {
  const folder = selectedFolder(); if (!folder) return;
  const name = prompt('Folder name', folder.name);
  if (!name || name.trim() === folder.name) return;
  try {
    await api(`/v1/folders/${encodeURIComponent(folder.id)}`, {method:'PATCH', headers:{'Content-Type':'application/json'}, body:JSON.stringify({name:name.trim()})});
    message('Folder renamed.');
    await refresh();
  } catch (error) { message(error.message, true); }
});
el('archive-folder').addEventListener('click', async () => {
  const folder = selectedFolder(); if (!folder || folder.id === 'inbox') return;
  try {
    if (folder.archived) {
      await api(`/v1/folders/${encodeURIComponent(folder.id)}/restore`, {method:'POST'});
      message('Folder restored.');
    } else {
      if (!confirm(`Archive “${folder.name}”? It will be hidden from the normal folder list.`)) return;
      await api(`/v1/folders/${encodeURIComponent(folder.id)}/archive`, {method:'POST'});
      message('Folder archived.');
    }
    await refresh();
  } catch (error) { message(error.message, true); }
});
el('delete-folder').addEventListener('click', async () => {
  const folder = selectedFolder(); if (!folder || folder.id === 'inbox') return;
  const confirmation = prompt(`Permanently delete “${folder.name}” and all of its documents and traces? Type the folder name to confirm.`);
  if (confirmation !== folder.name) return;
  try {
    await api(`/v1/folders/${encodeURIComponent(folder.id)}`, {method:'DELETE'});
    state.selected = null;
    localStorage.removeItem('document-foundry-folder');
    message('Folder permanently deleted.');
    await loadFolders(false);
  } catch (error) { message(error.message, true); }
});
el('upload').addEventListener('submit', async event => {
  event.preventDefault();
  const folder = selectedFolder();
  const files = Array.from(el('files').files || []);
  if (!folder || folder.archived || !files.length) return;
  message(`Uploading ${files.length} document${files.length === 1 ? '' : 's'}…`);
  try {
    for (const file of files) {
      const body = new FormData(); body.append('file', file);
      await api(`/v1/folders/${encodeURIComponent(folder.id)}/jobs?process=false`, {method:'POST', body});
    }
    el('files').value = '';
    setBucket('unprocessed');
    message('Upload complete.');
    await refresh();
  } catch (error) { message(error.message, true); }
});
el('process-all').addEventListener('click', async () => {
  const folder = selectedFolder(); if (!folder || folder.archived || !folder.unprocessed_count) return;
  message(`Processing ${folder.unprocessed_count} document${folder.unprocessed_count === 1 ? '' : 's'}…`);
  el('process-all').disabled = true;
  try {
    const result = await api(`/v1/folders/${encodeURIComponent(folder.id)}/process-unprocessed`, {method:'POST'});
    message(`Processed ${result.processed_count} document${result.processed_count === 1 ? '' : 's'}.`);
    await refresh();
  } catch (error) { message(error.message, true); }
  finally { el('process-all').disabled = false; }
});
el('superuser-login').addEventListener('click', async () => {
  const password = prompt('Superuser password');
  if (!password) return;
  try {
    await api('/v1/superuser/login', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({password})});
    await loadSession();
    message('Superuser session active.');
    await loadFolders(false);
  } catch (error) { message(error.message, true); }
});
el('superuser-logout').addEventListener('click', async () => {
  try {
    await api('/v1/superuser/logout', {method:'POST'});
    state.showArchived = false;
    localStorage.removeItem('document-foundry-show-archived');
    await loadSession();
    message('Superuser session closed.');
    await loadFolders(false);
  } catch (error) { message(error.message, true); }
});
el('show-archived').addEventListener('change', async event => {
  state.showArchived = event.target.checked;
  localStorage.setItem('document-foundry-show-archived', String(state.showArchived));
  await loadFolders(false);
});
el('all-traces').addEventListener('click', showAllTraces);
el('close-metadata').addEventListener('click', () => el('metadata-dialog').close());
el('close-traces').addEventListener('click', () => el('traces-dialog').close());

(async () => {
  try {
    await loadSession();
    await loadFolders();
  } catch (error) { message(error.message, true); }
})();
</script>
</body>
</html>'''
