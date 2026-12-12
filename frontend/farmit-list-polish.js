(() => {
  'use strict';
  const grid = document.getElementById('grid');
  const wrap = grid?.closest('.farm-printers-wrap');
  const header = wrap?.querySelector('.farm-list-head');
  if (!grid || !header) return;
  const known = {bambu_lan:'Bambu Lab',bambu:'Bambu Lab',creality:'Creality',snapmaker_u1:'Snapmaker',anycubic:'Anycubic'};
  function decorate() {
    header.querySelector('.farm-brand-heading')?.remove();
    for (const tile of grid.querySelectorAll(':scope > .tile')) {
      tile.querySelector(':scope > .farm-brand-cell')?.remove();
      const marker = tile.querySelector('[data-cal],[data-print],[data-rm],[data-collected],[data-id]');
      const id = tile.dataset.farmPid || marker?.dataset.cal || marker?.dataset.print || marker?.dataset.rm || marker?.dataset.collected || marker?.dataset.id;
      const p = typeof list !== 'undefined' && Array.isArray(list) ? list.find(x => String(x.id) === String(id)) : null;
      const name = tile.querySelector('.head .name');
      if (!name || !p) continue;
      const brand = p.brand || known[p.adapter] || p.vendor || 'Unknown';
      let label = name.parentElement.querySelector('.farm-brand-label');
      if (!label) { label = document.createElement('div'); label.className='farm-brand-label'; name.before(label); }
      if (label.textContent !== brand) label.textContent=brand;
    }
    wrap.classList.add('farm-brand-list');
  }
  decorate();
  new MutationObserver(decorate).observe(grid,{childList:true});
})();
