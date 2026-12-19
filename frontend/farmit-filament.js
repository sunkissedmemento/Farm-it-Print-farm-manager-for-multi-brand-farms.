/* Creality filament display v0.2.2; no motion or printer settings commands. */
(()=>{
 const original=fil;
 fil=function(p){
  if(p.adapter!=='creality')return original(p);
  if(!p.online)return '<span class="sub">Filament unavailable (offline)</span>';
  const f=p.print?.creality_filament;
  if(!f)return '<span class="sub">Waiting for filament telemetry</span>';
  const cards=(f.slots||[]).map(s=>{
   const local=s.local||{}, useLocal=s.presence!=='empty'&&s.presence!=='runout', material=s.material||(useLocal?local.material:null), color=s.color||(useLocal?local.color:null), brand=s.brand||(useLocal?local.brand:null), annotated=useLocal&&((!s.material&&local.material)||(!s.color&&local.color)||(!s.brand&&local.brand));
   const c=/^#[0-9a-f]{6}$/i.test(color||'')?color:'transparent';
   const status=s.presence==='empty'?'Empty':s.presence==='runout'?'Runout':s.presence==='loaded'?(material||'Loaded'):(material||'Unknown');
   const detail=[s.active?'In use':s.presence==='loaded'?'Loaded':s.presence==='unknown'?'Presence unknown':'',s.remaining!=null?Math.round(s.remaining)+'%':'',brand||'',p.slot_weights?.[s.key]?.enabled?Number(p.slot_weights[s.key].safe_g).toFixed(1)+' g safe':'',annotated?'Local info':''].filter(Boolean).join(' | ');
   return `<button type="button" class="slot${s.active?' use':''}${s.presence==='empty'?' empty':''}" data-creality-slot="${esc(s.key)}" data-creality-pid="${Number(p.id)}" title="${esc(detail||'Edit local filament information')}"><i style="--c:${esc(c)}"></i><span>${esc(s.label)}</span><b>${esc(status)}</b><small>${esc(detail||'Click to edit')}</small></button>`;
  }).join('');
  return `<div><div class="sub">${f.units?.length?esc('CFS x'+f.units.length):f.cfs_present?'CFS detected - waiting for slots':'External spool'}</div><div class="fil">${cards}</div></div>`;
 };
 const dlg=document.createElement('dialog');dlg.innerHTML='<form method="dialog"><h2 class="t">Filament information</h2><p class="sub" data-info></p><label>Material<input name="material" maxlength="40" placeholder="PLA / PETG / ABS"></label><label>Brand<input name="brand" maxlength="80"></label><label>Color (hex)<input name="color" maxlength="7" placeholder="#FFFFFF"></label><div data-slot-weight></div><p class="sub">Local Farm-it metadata only. Printer-reported information takes priority. Does not confirm filament presence.</p><p class="err" data-error></p><div class="acts"><button type="button" class="btn" data-close>Cancel</button><button type="button" class="btn" data-clear>Clear local info</button><button class="btn primary" type="submit">Save</button></div></form>';document.body.append(dlg);
 const form=dlg.querySelector('form');let target=null,weightEditor=null;
 dlg.querySelector('[data-close]').onclick=()=>dlg.close();
 document.addEventListener('click',e=>{const b=e.target.closest('[data-creality-slot]');if(!b)return;e.preventDefault();e.stopPropagation();const p=list.find(x=>x.id===Number(b.dataset.crealityPid));const s=p?.print?.creality_filament?.slots?.find(x=>x.key===b.dataset.crealitySlot);if(!s)return;target={pid:p.id,key:s.key};const l=s.local||{};form.elements.material.value=l.material||'';form.elements.brand.value=l.brand||'';form.elements.color.value=l.color||'';dlg.querySelector('[data-info]').textContent=p.name+' / '+s.label+' | Reported: '+(s.material||'Unknown')+' | '+s.presence;dlg.querySelector('[data-error]').textContent='';weightEditor=FarmSlotWeight.mount(dlg.querySelector('[data-slot-weight]'),p,s.key,l.brand||'');dlg.showModal();},true);
 async function save(clear){if(!target)return;const t=target;const data=clear?{material:'',brand:'',color:''}:{material:form.elements.material.value.trim(),brand:form.elements.brand.value.trim(),color:form.elements.color.value.trim()};try{if(!clear)data.slot_weight=weightEditor.read();const r=await fetch(`/api/printers/${t.pid}/creality-filament/${encodeURIComponent(t.key)}`,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});if(!r.ok){const d=await r.json();throw Error(typeof d.detail==='string'?d.detail:'Could not save local information');}dlg.close();say('Local filament information saved');}catch(e){dlg.querySelector('[data-error]').textContent=e.message;}}
 form.onsubmit=e=>{e.preventDefault();save(false);};dlg.querySelector('[data-clear]').onclick=()=>save(true);
 if(typeof render==='function')render();
})();
