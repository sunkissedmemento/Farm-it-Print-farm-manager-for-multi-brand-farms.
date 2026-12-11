/* Farm-it rename controls */
(() => {
'use strict';
const showError = message => { if (typeof say === 'function') say(message); else alert(message); };
document.addEventListener('click', async e => {
  const button = e.target.closest('[data-farm-rename-file],[data-farm-rename-printer]');
  if (!button) return;
  e.preventDefault(); e.stopImmediatePropagation();
  const isFile = button.hasAttribute('data-farm-rename-file');
  const id = Number(isFile ? button.dataset.farmRenameFile : button.dataset.farmRenamePrinter);
  const item = (isFile ? files : list).find(x => Number(x.id) === id);
  if (!item) { showError('Item no longer exists.'); return; }
  const name = prompt(isFile ? 'Rename file (keep its extension):' : 'Rename printer:', item.name);
  if (name === null || name.trim() === item.name) return;
  if (!name.trim()) { showError('Name cannot be empty.'); return; }
  button.disabled = true;
  try {
    const response = await fetch(`/api/${isFile ? 'files' : 'printers'}/${id}/name`, {
      method: 'PATCH', headers: {'Content-Type':'application/json'}, body: JSON.stringify({name: name.trim()})
    });
    if (!response.ok) { showError(await err(response)); return; }
    const saved = await response.json();
    if (isFile) await loadFiles();
    else { const p = list.find(x => Number(x.id) === id); if (p) p.name = saved.name; render(); }
    showError('Renamed to ' + saved.name);
  } catch (error) { showError('Rename failed or connection lost. Refresh to check the saved name.'); }
  finally { button.disabled = false; }
}, true);
})();
