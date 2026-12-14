/* Anycubic controls stay isolated from Bambu/Creality and existing U1 tools. */
(() => {
 const make=(tag,text,cls)=>{const e=document.createElement(tag);if(text!=null)e.textContent=text;if(cls)e.className=cls;return e;};
 const btn=(text,fn)=>{const b=make('button',text,'btn sm');b.type='button';b.onclick=fn;return b;};
 const field=(form,label,value,type='number')=>{const l=make('label',label),i=make('input');i.type=type;i.value=value;l.append(i);form.append(l);return i;};
 const dlg=make('dialog');dlg.style.maxWidth='680px';dlg.style.width='min(680px,95vw)';document.body.append(dlg);
 const request=async(url,body)=>{const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const j=await r.json().catch(()=>({}));if(!r.ok)throw Error(typeof j.detail==='string'?j.detail:'HTTP '+r.status);return j;};
 const resolveBusy=new Set();
 window.farmitAnycubicPanel=(p,parent)=>{
  if(p.adapter!=='anycubic')return;
  const h=make('h3','Anycubic native controls'),box=make('div',null,'farm-detail-box');parent.append(h,box);
  const held=!!(p.anycubic_uncertain||p.anycubic_feed_hold);
  const reason=[p.anycubic_uncertain?'Uncertain print start':null,p.anycubic_feed_hold?'Unverified ACE feed/retract':null].filter(Boolean).join('; ');
  const status=make('div',held?'Operation hold: '+reason:'LAN controls · experimental firmware support','sub');box.append(status);
  if(held){
   const resolve=btn('Resolve operation hold',async()=>{
    if(resolveBusy.has(p.id)||!confirm('At '+p.name+': confirm no print or preparation is running or queued, no filament movement is pending, and the bed is physically empty and toolhead safe. Clear the hold and acknowledge collection?'))return;
    resolveBusy.add(p.id);resolve.disabled=true;status.textContent='Checking fresh printer state…';
    try{
     // ANYCUBIC_RECOVERY_02141: separate feeder safety from print recovery.
     const j=p.anycubic_feed_hold ? await request(`/api/anycubic/${p.id}/operation`,{action:'resolve',confirm:true}) : await request(`/api/anycubic/${p.id}/recover-collected`,{confirm_clear:true});
     status.textContent=j.message||'Hold cleared';
     if(window.farmitRefreshCollection)await window.farmitRefreshCollection();
     const r=await fetch('/api/printers',{cache:'no-store'});if(!r.ok)throw Error('Status refresh HTTP '+r.status);
     const fresh=(await r.json()).find(x=>Number(x.id)===Number(p.id));
     if(!fresh||fresh.anycubic_uncertain||fresh.anycubic_feed_hold)throw Error('Hold status still unconfirmed');
     status.textContent=fresh.awaiting_collection?'Hold cleared. Remove the finished print and confirm collection.':'Hold cleared. Reopen printer details if actions have not refreshed.';
     resolve.hidden=true;
     if(!fresh.awaiting_collection&&!fresh.anycubic_uncertain&&!fresh.anycubic_feed_hold)location.reload();
    }catch(e){status.textContent='Hold resolution: '+e.message+' — inspect printer before retrying.';}
    finally{resolveBusy.delete(p.id);resolve.disabled=false;}
   });resolve.disabled=!p.online||resolveBusy.has(p.id);box.append(resolve);
  }
  const b=btn('Open ACE / printer controls',()=>open(p.id));b.disabled=!p.online;box.append(b);
  box.append(btn('Calibration setup / trace',()=>openCalibration(p.id)));
  box.append(btn('View native diagnostic',async()=>{try{const r=await fetch(`/api/anycubic/${p.id}/diagnostic`,{cache:'no-store'});if(!r.ok)throw Error('HTTP '+r.status);const data=await r.json();dlg.replaceChildren(make('h2','Native Anycubic diagnostic'),make('pre',JSON.stringify(data,null,2)),btn('Close',()=>dlg.close()));if(!dlg.open)dlg.showModal();}catch(e){status.textContent=e.message;}}));
 };
 // FARMIT_ANYCUBIC_CAL_SETUP_02155: per-printer pre-print preferences, not standalone commands.
 async function openCalibration(id){
  if(dlg.open)dlg.close();dlg.replaceChildren(make('h2','Anycubic calibration setup'),make('p','Loading native capabilitiesâ€¦'));dlg.showModal();
  try{
   const base=`/api/anycubic/${id}`;
   const read=async()=>{const r=await fetch(base+'/calibration-setup',{cache:'no-store'});const j=await r.json();if(!r.ok)throw Error(j.detail||'HTTP '+r.status);return j;};
   const state=await read();
   dlg.replaceChildren(make('h2','Calibration setup â€” '+(state.model||'Anycubic')),make('p','Firmware '+(state.firmware||'unknown')+' Â· standalone LAN command not verified','sub'));
   dlg.append(make('p','Bed leveling follows the existing Send Print checkbox. The options below apply to the next individual or batch print on this Kobra X, not to a standalone calibration. Experimental: supervise the first test.','sub'));
   const form=make('div',null,'farm-detail-box'),opts={};
   for(const [key,label] of Object.entries({vibration_compensation:'Vibration compensation before print',flow_calibration:'Flow calibration before print'})){
    const l=make('label'),c=make('input');c.type='checkbox';c.checked=!!state.preferences[key];c.disabled=!state.supported[key];opts[key]=c;l.append(c,document.createTextNode(' '+label+(c.disabled?' (not reported by firmware)':'')));form.append(l,make('div'));
   }
   const result=make('pre','No calibration command has been sent.');result.style.whiteSpace='pre-wrap';result.setAttribute('aria-live','polite');
   const save=btn('Save pre-print options',async()=>{save.disabled=true;try{const body={confirm:true};for(const [k,c] of Object.entries(opts))body[k]=!c.disabled&&c.checked;await request(base+'/calibration-setup',body);result.textContent='Saved. Applies to future individual and batch prints; no motion started.';}catch(e){result.textContent=e.message;}finally{save.disabled=false;}});
   save.disabled=!Object.values(state.supported).some(Boolean);form.append(save);dlg.append(form);
   const tracebox=make('div',null,'farm-detail-box');tracebox.append(make('h3','Native calibration trace'),make('p','Start the recorder, then perform normal bed leveling from the printer touchscreen. When the printer finishes, stop and download the trace. No printer commands are sent by this recorder.','sub'));
   const show=t=>{result.textContent=(t.active?'Recording â€” up to 15 minutes':'Recording stopped')+' Â· '+t.total+' reports captured';};show(state.trace);
   const start=btn('Start recording',async()=>{if(!confirm('Start a passive native report recording? Existing unsaved recording will be replaced.'))return;try{show(await request(base+'/calibration-trace',{action:'start'}));}catch(e){result.textContent=e.message;}});
   const stop=btn('Stop recording',async()=>{try{show(await request(base+'/calibration-trace',{action:'stop'}));}catch(e){result.textContent=e.message;}});
   const download=btn('Download JSON trace',async()=>{try{const j=await read();const blob=new Blob([JSON.stringify({model:j.model,firmware:j.firmware,trace:j.trace},null,2)],{type:'application/json'});const url=URL.createObjectURL(blob),a=make('a');a.href=url;a.download='Anycubic-calibration-trace-'+id+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);show(j.trace);}catch(e){result.textContent=e.message;}});
   tracebox.append(start,stop,download,btn('Refresh recording status',async()=>{try{show((await read()).trace);}catch(e){result.textContent=e.message;}}));dlg.append(tracebox,result,btn('Close',()=>dlg.close()));
  }catch(e){dlg.replaceChildren(make('p',e.message),btn('Close',()=>dlg.close()));}
 }
 window.farmitAnycubicCalibration=openCalibration;

 async function open(id){
  dlg.replaceChildren(make('h2','Anycubic LAN controls'),make('p','Loading live printer data...'),btn('Close',()=>dlg.close()));if(!dlg.open)dlg.showModal();
  try{
   const r=await fetch('/api/printers');if(!r.ok)throw Error('Cannot read printers');const printers=await r.json();const p=printers.find(x=>x.id===id&&x.adapter==='anycubic');if(!p||!p.online)throw Error('Printer offline');
   const d=p.print||{},slots=d.anycubic_slots||[],boxIds=d.anycubic_box_ids||[];dlg.replaceChildren(make('h2',p.name+' · native LAN'),make('p',`${p.model} · ${p.printer_firmware||'Unknown firmware'} · ${d.gcode_state}`,'sub'));
   const result=make('pre','Ready');result.style.whiteSpace='pre-wrap';result.setAttribute('aria-live','polite');
   const group=make('fieldset'),legend=make('legend','Group targets (optional)');group.append(legend);const targets=[];
   for(const t of printers.filter(x=>x.adapter==='anycubic'&&x.online)){const l=make('label'),c=make('input');c.type='checkbox';c.value=t.id;c.checked=t.id===p.id;l.append(c,document.createTextNode(' '+t.name));group.append(l);targets.push(c);}
   const go=async(body,many=false)=>{if(!confirm('Confirm the selected printer(s) are safe for this operation and you have inspected them. Continue?'))return;const buttons=[...dlg.querySelectorAll('button')];buttons.forEach(b=>b.disabled=true);result.textContent='Sending native command...';try{body.confirm=true;const ids=targets.filter(x=>x.checked).map(x=>Number(x.value));const j=await request(many?'/api/anycubic/group-operation':`/api/anycubic/${id}/operation`,many?{printers:ids,operation:body}:body);result.textContent=j.rows?j.rows.map(x=>`${printers.find(t=>t.id===x.id)?.name||x.id}: ${x.ok?'Acknowledged':'Failed'} · ${x.message}`).join('\n'):j.message||'Acknowledged';}catch(e){result.textContent=e.message;}finally{buttons.forEach(b=>b.disabled=false);}};
   const section=(title)=>{const e=make('div',null,'farm-detail-box');dlg.append(make('h3',title),e);return e;};
   const status=section('Operation status');status.append(make('p',p.anycubic_uncertain||p.anycubic_feed_hold?'Operation hold is active. Verify at printer before clearing.':'No local operation hold.','sub'),btn('Resolve hold after inspection',()=>go({action:'resolve'})));
   const env=section('Lights and fans');for(const l of d.anycubic_lights||[]){const x=field(env,'Light '+l.type+' brightness (0–100)',l.brightness||0);env.append(btn('Set light',()=>go({action:'light',type:l.type,value:Number(x.value)})));}for(const [k,v] of Object.entries(d.anycubic_fans||{})){if(k==='box_fan_level')continue;const x=field(env,k==='fan_speed_pct'?'Part fan (%)':'Auxiliary fan (%)',v);env.append(btn('Set fan',()=>go({action:'fan',fan:k,value:Number(x.value)})));}
   const job=section('Print and camera controls');if(d.anycubic_speed_mode!=null){const speed=field(job,'Native speed mode (1–3; confirm meaning on printer)',d.anycubic_speed_mode);job.append(btn('Set speed mode',()=>go({action:'speed',value:Number(speed.value)})));}if(d.anycubic_peripherals?.camera===1){job.append(btn('Start camera stream',()=>go({action:'camera_start'})),btn('Stop camera stream',()=>go({action:'camera_stop'})));job.append(make('p','Stream playback is not integrated in Farm-it yet.','sub'));}
   const heat=section('Temperature control');for(const k of ['nozzle','bed']){if(d[k+'_temper']==null)continue;const x=field(heat,k+' target °C',d[k+'_target_temper']||0);heat.append(btn('Set '+k,()=>go({action:'temperature',heater:k,value:Number(x.value)})));}
   const ace=section('ACE / ACE Pro');for(const t of slots){const line=make('div',`${t.box}:${t.index+1} · ${t.material||'Unknown'} · ${t.present?'Configured / present':'Empty or unverified'} · ${t.loaded?'Loaded':t.rfid?'RFID metadata':'Manual metadata'}`);ace.append(line);}
   if(boxIds.length){const box=field(ace,'ACE box ID',boxIds[0]),slot=field(ace,'Slot (1–4)',1),mat=field(ace,'Material','PLA','text'),col=field(ace,'Color','#FFFFFF','color');const loc=()=>({box:Number(box.value),slot:Number(slot.value)-1});for(const a of ['load','unload'])ace.append(btn(a+' selected slot',()=>go({action:a,...loc()})),btn('Group '+a,()=>go({action:a,...loc()},true)));ace.append(btn('Set material / color',()=>go({action:'edit',...loc(),material:mat.value,color:col.value})));const temp=field(ace,'Drying temperature °C',45),dur=field(ace,'Drying duration (min)',120);ace.append(btn('Start drying',()=>go({action:'dry',box:Number(box.value),temperature:Number(temp.value),duration:Number(dur.value)})),btn('Stop drying',()=>go({action:'dry_stop',box:Number(box.value)})),btn('Enable auto-refill',()=>go({action:'autofeed',box:Number(box.value),value:1})),btn('Disable auto-refill',()=>go({action:'autofeed',box:Number(box.value),value:0})));}
   else ace.append(make('p','No fresh ACE telemetry.','sub'));
   dlg.append(group,make('p','Standalone LAN calibration is unverified. Open Calibration setup for optional pre-print calibration and passive diagnostics. Multi-box mapping is not enabled.','sub'),result,btn('Refresh',()=>open(id)),btn('Close',()=>dlg.close()));
  }catch(e){dlg.replaceChildren(make('p',e.message),btn('Close',()=>dlg.close()));}
 }
})();
