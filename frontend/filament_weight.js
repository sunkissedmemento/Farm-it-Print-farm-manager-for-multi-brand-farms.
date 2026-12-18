/* Optional, per-operation scale input. No browser storage or spool registration. */
window.FarmWeight = (() => {
  const make=(tag,txt)=>{const n=document.createElement(tag);if(txt!==undefined)n.textContent=txt;return n;};
  const dialog=make('dialog');dialog.id='weightdlg';dialog.className='wide';
  dialog.style.maxWidth='min(720px, 95vw)';
  const form=make('form'),heading=make('h2','Manual filament weight'),body=make('div'),message=make('p');
  message.className='err';message.setAttribute('role','alert');
  const actions=make('div');actions.className='acts';
  const cancel=make('button','Cancel'),go=make('button','Confirm weights');
  cancel.type='button';cancel.className='btn';go.type='submit';go.className='btn primary';
  actions.append(cancel,go);form.append(heading,make('p','Weigh each loaded spool including its core. Empty spool weights are approximate references: verify your variant or enter the measured tare. A 15 g reserve is held per spool.'),body,message,actions);
  dialog.append(form);document.body.append(dialog);
  let finish=null,busy=false;
  function close(value){const done=finish;finish=null;dialog.close();body.replaceChildren();if(done)done(value);}
  cancel.onclick=()=>close(null);dialog.addEventListener('cancel',e=>{e.preventDefault();close(null);});
  function option(select,value,label=value){const o=make('option',label);o.value=value;select.append(o);}
  function field(parent,title,control){const l=make('label',title);l.append(control);parent.append(l);}
  function grams(){const n=make('input');n.type='number';n.min='0.01';n.max='100000';n.step='any';n.required=true;n.inputMode='decimal';return n;}
  function rowCard(row,presets){
    const box=make('fieldset');box.style.cssText='border:1px solid var(--line, #8885);border-radius:8px;padding:12px;margin:8px 0;min-width:0';
    box.append(make('legend',row.label+' · '+row.material));
    const material=make('input');material.value=row.material;material.readOnly=true;field(box,'Filament type (resolved by printer/file)',material);
    const brand=make('select'),variant=make('select'),gross=grams(),tare=grams(),status=make('p');
    status.setAttribute('aria-live','polite');
    option(brand,'','Choose brand');Object.keys(presets).forEach(b=>option(brand,b));brand.required=true;variant.required=true;
    function update(){
      const a=Number(gross.value)-Number(tare.value)-15,ok=gross.value!==''&&tare.value!==''&&gross.checkValidity()&&tare.checkValidity()&&a>0&&a+1e-8>=row.required_g;
      status.className=ok?'okmsg':'warn';
      status.textContent=gross.value&&tare.value?('Safe available: '+Math.max(0,a).toFixed(1)+' g · '+(row.required_g?'Required: '+row.required_g.toFixed(1)+' g':'Loading only (no print estimate)')+(ok?' · Enough':' · Insufficient')):'Enter gross and empty spool weights'+(row.required_g?' · Required: '+row.required_g.toFixed(1)+' g':'');
      return ok;
    }
    brand.onchange=()=>{variant.replaceChildren();option(variant,'','Choose variant');Object.keys(presets[brand.value]||{}).forEach(v=>option(variant,v));tare.value='';update();};
    variant.onchange=()=>{tare.value=presets[brand.value]?.[variant.value]??'';update();};
    gross.oninput=tare.oninput=update;
    field(box,'Spool brand',brand);field(box,'Spool variant',variant);field(box,'Gross spool + filament (g)',gross);field(box,'Empty spool tare (g)',tare);box.append(status);update();
    return {box,read(){if(!update()||!brand.value||!variant.value)throw Error(row.label+': enter valid weights with enough filament.');return {slot:row.slot,material:row.material,color:row.color,brand:brand.value,variant:variant.value,gross_g:Number(gross.value),tare_g:Number(tare.value)};}};
  }
  async function collect(enabled,targets,fid=null){
    if(!enabled)return targets;
    if(busy||dialog.open)throw Error('Weight check already open.');
    busy=true;
    try{
      const config=await fetch('/api/filament-weight/presets',{cache:'no-store'});if(!config.ok)throw Error('Could not load spool weights.');
      const presets=(await config.json()).presets;
      const plans=await Promise.all(targets.map(async t=>{
        const r=await fetch('/api/filament-weight/plan',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({printer:t.printer,slot:t.slot,file_id:fid})});
        const j=await r.json();if(!r.ok)throw Error((list.find(p=>p.id===t.printer)?.name||t.printer)+': '+(typeof j.detail==='string'?j.detail:'Weight check unavailable.'));
        return j;
      }));
      body.replaceChildren();message.textContent='';
      const groups=targets.map((t,i)=>{
        const h=make('h3',list.find(p=>p.id===t.printer)?.name||('Printer '+t.printer));body.append(h);
        const cards=plans[i].rows.map(r=>rowCard(r,presets));cards.forEach(c=>body.append(c.box));return cards;
      });
      return await new Promise(resolve=>{
        finish=resolve;form.onsubmit=e=>{e.preventDefault();try{close(targets.map((t,i)=>({...t,filament_weights:groups[i].map(c=>c.read())})));}catch(e){message.textContent=e.message;}};
        dialog.showModal();
      });
    }finally{busy=false;}
  }
  return {collect};
})();
