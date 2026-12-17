(() => {
  async function init() {
    const bar = document.querySelector('header .bar');
    if (!bar || document.getElementById('farmit-network')) return;
    const box = document.createElement('span');
    box.id = 'farmit-network';
    box.style.cssText = 'display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap;font-size:12px';
    bar.append(box);
    try {
      const response = await fetch('/api/network-access', {cache:'no-store'});
      if (!response.ok) throw Error('Network status unavailable');
      const data = await response.json();
      const url = data.hostname_url || data.ip_url;
      if (!url) { box.textContent = 'LAN address unavailable'; return; }
      const link = document.createElement('a');
      link.href = url; link.textContent = url; link.style.color = 'inherit';
      link.title = data.ip_url ? 'IP fallback: ' + data.ip_url : url;
      const copy = document.createElement('button');
      copy.className = 'btn'; copy.type = 'button'; copy.textContent = 'Copy LAN URL';
      copy.onclick = async () => {
        try {
          if (navigator.clipboard && window.isSecureContext) await navigator.clipboard.writeText(url);
          else {
            const field = document.createElement('textarea');
            field.value = url; field.style.position = 'fixed'; field.style.opacity = '0';
            document.body.append(field); field.select();
            let ok; try { ok = document.execCommand('copy'); } finally { field.remove(); }
            if (!ok) throw Error('Copy unavailable');
          }
          copy.textContent = 'Copied';
        } catch (_) { window.prompt('Copy network URL:', url); }
      };
      box.append(link, copy);
      if (data.hostname_url && data.ip_url) {
        const fallback = document.createElement('a');
        fallback.href = data.ip_url; fallback.textContent = 'IP fallback'; fallback.style.color = 'inherit'; box.append(fallback);
      }
    } catch (_) { box.textContent = 'LAN status unavailable'; }
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init, {once:true});
  else init();
})();
