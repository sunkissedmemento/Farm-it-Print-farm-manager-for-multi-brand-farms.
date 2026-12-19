/* Slot-local weight fields; no separate spool registry or print-time prompt. */
window.FarmSlotWeight=(()=>{
 const el=(tag,text)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;return n;};
 const option=(sel,value,label)=>{const o=el('option',label);o.value=value;sel.append(o);return o;};
 const input=()=>{const n=el('input');n.type='number';n.min='0.01';n.max='100000';n.step='any';n.inputMode='decimal';return n;};
 const config=fetch('/api/filament-weight/presets',{cache:'no-store'}).then(r=>{if(!r.ok)throw Error('Spool presets unavailable.');return r.json();}).then(x=>x.presets).catch(()=>null);
 function mount(container,p,slot,brandHint=''){
  const saved=p.slot_weights?.[String(slot)]||{},enabled=el('input'),choice=el('select'),gross=input(),tare=input(),area=el('div'),status=el('p');
  container.replaceChildren();container.style.cssText='border:1px solid var(--line,#8885);border-radius:8px;padding:10px;margin:10px 0';
  const toggle=el('label','');toggle.className='row';enabled.type='checkbox';enabled.checked=!!saved.enabled;
  toggle.append(enabled,document.createTextNode(' Track filament weight (optional)'));container.append(toggle,area);
  const label=(name,c)=>{const l=el('label',name);l.append(c);area.append(l);};
  label('Gross weight — spool + filament (g)',gross);label('Spool brand / variant',choice);label('Empty spool weight (g)',tare);
  status.className='sub';status.setAttribute('aria-live','polite');area.append(status,el('small','15 g reserve per spool. Prefilled tare is approximate; verify or edit it. Reweigh when replacing the spool.'));
  if(saved.enabled){gross.value=String(Math.round(saved.gross_g*1000)/1000);tare.value=saved.tare_g;}
  let presets=null,values=new Map();
  option(choice,'','Loading spool variants…');
  function update(){
   area.hidden=!enabled.checked;choice.disabled=gross.disabled=tare.disabled=!enabled.checked;
   const a=Number(gross.value)-Number(tare.value);
   status.textContent=gross.value&&tare.value&&a>=0?'Net filament: '+a.toFixed(1)+' g · Safe printable: '+Math.max(0,a-15).toFixed(1)+' g'+(saved.enabled?' (estimated until reweighed)':''):'Enter the measured gross weight and empty spool tare.';
   if(enabled.checked&&!presets)status.textContent='Spool presets loading/unavailable. Retry if they cannot load.';
  }
  enabled.onchange=update;gross.oninput=tare.oninput=update;
  choice.onchange=()=>{const x=values.get(choice.value);tare.value=x?.tare??'';update();};
  config.then(data=>{
   presets=data;if(!data){choice.replaceChildren();option(choice,'','Presets unavailable');update();return;}
   choice.replaceChildren();option(choice,'','Choose spool variant');let selection='';
   Object.entries(data).forEach(([brand,variants])=>{
    const group=el('optgroup');group.label=brand;choice.append(group);
    Object.entries(variants).forEach(([variant,empty])=>{
     const value=String(values.size+1);values.set(value,{brand,variant,tare:empty});option(group,value,variant+(empty===null?'':' · '+empty+' g'));
     if(saved.enabled&&saved.brand===brand&&saved.variant===variant)selection=value;
    });
   });
   // Do not guess a specific spool variant from filament brand.
   if(selection)choice.value=selection;
   update();
  });
  update();
  return {read(){
   const base={enabled:enabled.checked,revision:saved.revision??null};
   if(!enabled.checked)return base;
   const x=values.get(choice.value);
   if(!x||!gross.value||!tare.value||!gross.checkValidity()||!tare.checkValidity()||Number(gross.value)<Number(tare.value))throw Error('Select the spool variant and enter valid gross and empty spool weights (grams).');
   return {...base,brand:x.brand,variant:x.variant,gross_g:Number(gross.value),tare_g:Number(tare.value)};
  }};
 }
 const text=(p,slot)=>{const v=p.slot_weights?.[String(slot)];return v?.enabled?Math.max(0,v.safe_g).toFixed(1)+' g safe':'';};
 // U1 and ACE do not have writable material settings. Their card opens a local weight editor.
 let dialog=null;
 document.addEventListener('click',e=>{
  const b=e.target.closest('[data-weight-native]');if(!b)return;e.preventDefault();e.stopImmediatePropagation();
  const p=list.find(x=>x.id===Number(b.dataset.weightPid));if(!p)return;
  const slot=b.dataset.weightNative;
  if(!dialog){dialog=el('dialog');document.body.append(dialog);}
  dialog.replaceChildren();const form=el('form'),title=el('h2',p.name+' · '+(p.adapter==='snapmaker_u1'?'Toolhead T'+slot:'ACE slot '+(Number(slot)+1))),description=el('p','Material is reported by the printer. Weight is local to this slot.'),weight=el('div'),error=el('p'),actions=el('div'),cancel=el('button','Cancel'),save=el('button','Save weight');
  title.className='t';error.className='err';actions.className='acts';cancel.className='btn';cancel.type='button';save.type='submit';save.className='btn primary';actions.append(cancel,save);
  form.append(title,description,weight,error,actions);dialog.append(form);
  const editor=mount(weight,p,slot);cancel.onclick=()=>dialog.close();
  form.onsubmit=async ev=>{ev.preventDefault();save.disabled=true;error.textContent='';try{
   const data=editor.read(),r=await fetch('/api/printers/'+p.id+'/slot-weight/'+encodeURIComponent(slot),{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
   if(!r.ok)throw Error(await err(r));dialog.close();say('Slot weight saved');
  }catch(ex){error.textContent=ex.message;}finally{save.disabled=false;}};
  dialog.showModal();
 },true);
 return {mount,text};
})();
