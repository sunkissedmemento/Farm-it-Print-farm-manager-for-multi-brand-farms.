// Add a diagnostic export action to the existing card renderer (also used by List view).
(()=>{
 const original=tile;
 tile=function(p){
   let html=original(p);
   if(p.adapter!=='creality')return html;
   const button=`<button class="btn sm" data-creality-diagnostic="${p.id}">Diagnostics JSON</button>`;
   return html.replace('<div class="btns">','<div class="btns">'+button+'<span class="sub">Monitoring only</span>');
 };
 document.addEventListener('click',async e=>{
   const b=e.target.closest('[data-creality-diagnostic]');if(!b)return;
   e.preventDefault();
   try{const r=await fetch('/api/printers/'+Number(b.dataset.crealityDiagnostic)+'/creality-diagnostics');if(!r.ok)throw Error('Diagnostic export failed');const url=URL.createObjectURL(new Blob([JSON.stringify(await r.json(),null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download='creality-'+Number(b.dataset.crealityDiagnostic)+'-diagnostics.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}catch(err){say(err.message);}
 });
})();

/* automatic identity v0.2.1 */
(()=>{
 const form=document.getElementById('form'), adapter=document.getElementById('printerAdapter');
 if(!form||!adapter||!form.elements.configured_model)return;
 const f=form.elements, model=f.configured_model, ipLabel=f.ip.closest('label'), brandLabel=adapter.closest('label');
 const panel=document.createElement('div');panel.style.margin='8px 0';
 const button=document.createElement('button');button.type='button';button.className='btn';button.textContent='Detect printer';
 const result=document.createElement('p');result.className='sub';result.setAttribute('role','status');result.style.whiteSpace='pre-wrap';
 brandLabel.before(ipLabel);ipLabel.after(panel);panel.append(button,result);
 let generation=0, detected=null, autoName=null, applying=false;
 function clear(){generation++;result.textContent='';button.disabled=false;detected=null;}
 adapter.addEventListener('change',()=>{if(!applying)clear();});
 f.ip.addEventListener('input',()=>{clear();if(adapter.value==='creality'){model.value='';if(f.name.value===autoName)f.name.value='';}autoName=null;});
 document.getElementById('add').addEventListener('click',()=>{clear();autoName=null;});
 document.getElementById('dlg').addEventListener('close',clear);
 button.onclick=async()=>{
   const ip=f.ip.value.trim(), token=++generation;
   if(!ip){result.textContent='Enter the printer IP address.';return;}
   button.disabled=true;result.textContent='Detecting printer...';
   try{
    const r=await fetch('/api/creality/detect',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({ip})});const d=await r.json();
    if(token!==generation||f.ip.value.trim()!==ip)return;
    if(!r.ok)throw Error(typeof d.detail==='string'?d.detail:'Detection failed');
    if(!d.connected){/* bambu discovery v023 */
      result.textContent='Listening for Bambu LAN announcements...';
      const br=await fetch('/api/bambu/detect',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({ip})});const b=await br.json();
      if(token!==generation||f.ip.value.trim()!==ip)return;
      if(!br.ok||!b.connected){result.textContent=(b.message||'No printer identified')+' - use manual registration.';return;}
      applying=true;try{adapter.value='bambu_lan';adapter.dispatchEvent(new Event('change',{bubbles:true}));}finally{applying=false;}
      f.serial.value=b.serial||'';if(!f.name.value.trim()||f.name.value===autoName){autoName=(b.hostname||b.model||'Bambu Lab printer').slice(0,40);f.name.value=autoName;}
      result.textContent=[b.message,b.model&&'Model: '+b.model,b.serial&&'Serial: '+b.serial,b.firmware&&'Firmware: '+b.firmware].filter(Boolean).join('\n');return;
    }
    const option=[...adapter.options].find(o=>o.value==='creality'&&!o.disabled);
    if(!option)throw Error('Creality adapter is unavailable.');
    applying=true;try{adapter.value='creality';adapter.dispatchEvent(new Event('change',{bubbles:true}));}finally{applying=false;}
    f.vendor.value='Creality';f.api_port.value='9999';model.value=d.model||'';
    if(!f.name.value.trim()||f.name.value===autoName){autoName=(d.hostname||d.model||'Creality printer').slice(0,40);f.name.value=autoName;}
    detected=d;
    result.textContent=[d.message,d.model?'Detected: Creality '+d.model+(d.identity_source==='hostname'?' (hostname inference; verify model)':''):'Model unverified - choose manually',d.model_conflict&&'Conflicting identity - verify manually',d.reported_model&&'Reported model: '+d.reported_model,d.printer_firmware&&'Printer firmware: '+d.printer_firmware,d.display_firmware&&'Display firmware: '+d.display_firmware,d.hardware_serial&&'Serial: '+d.hardware_serial,d.mac&&'MAC: '+d.mac,d.hostname&&'Hostname: '+d.hostname,d.nozzle_diameter&&'Nozzle: '+d.nozzle_diameter,d.cfs_present===true?'CFS detected':null].filter(Boolean).join('\n');
   }catch(e){if(token===generation)result.textContent=e.message;}
   finally{if(token===generation)button.disabled=false;}
 };
 const prev=tile;tile=function(p){let h=prev(p);if(p.adapter!=='creality')return h;const rows=[p.printer_firmware&&'Printer firmware: '+p.printer_firmware,p.display_firmware&&'Display firmware: '+p.display_firmware,p.hardware_serial&&'Serial: '+p.hardware_serial,p.mac&&'MAC: '+p.mac,p.hostname&&'Hostname: '+p.hostname,p.model_source==='hostname'&&'Model inferred from hostname',p.model_source==='operator'&&'Model: manually selected',p.model_conflict&&'Warning: conflicting reported model'];return h.replace('<div class="btns">','<div class="btns">'+rows.filter(Boolean).map(x=>'<span class="sub">'+esc(x)+'</span>').join(''));};
})();
