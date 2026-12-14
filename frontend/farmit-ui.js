/* Farm-it workspace UI. Load after the existing inline application script. */
(() => {
'use strict';
if(document.getElementById('farm-sidebar')) return;
const by=id=>document.getElementById(id);
const el=(tag,cls,txt)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(txt!==undefined)n.textContent=txt;return n;};
const read=(key,fallback)=>{try{return localStorage.getItem(key)||fallback;}catch{return fallback;}};
const save=(key,v)=>{try{localStorage.setItem(key,v);}catch{}};
const ids=['grid','fgrid','v-printers','v-files','folderbar','chips'];
if(ids.some(id=>!by(id))||typeof render!=='function'||typeof renderFiles!=='function'||typeof setView!=='function') {console.error('Farm-it workspace: unsupported base UI');return;}
const css=el('link');css.rel='stylesheet';css.href='/static/farmit-ui.css';document.head.append(css);
document.body.classList.add('farm-workspace');document.title='Farm-it';
const bar=document.querySelector('header .bar');const nav=bar.querySelector('nav');const heading=bar.querySelector('h1');
heading.textContent='Printers';
const sidebar=el('aside');sidebar.id='farm-sidebar';
const collapse=el('button','btn farm-collapse','☰');collapse.type='button';collapse.title='Collapse navigation';collapse.setAttribute('aria-label','Toggle navigation');
const brand=el('div','farm-brand');brand.append(el('span','farm-logo','F'),el('span','farm-brand-text','Farm-it'));
sidebar.append(collapse,brand,el('div','sub farm-side-note','Local print farm manager'),nav);
const taskTab=el('button','tab');taskTab.type='button';taskTab.dataset.view='tasks';taskTab.setAttribute('role','tab');nav.append(taskTab);
const icons={printers:'▣',files:'▤',tasks:'☷'};
for(const b of nav.querySelectorAll('.tab')){const v=b.dataset.view;const name=v[0].toUpperCase()+v.slice(1);b.replaceChildren(el('span','farm-nav-icon',icons[v]||'•'),el('span','farm-nav-label',name));b.title=name;b.setAttribute('aria-label',name);}
const bottom=el('div','farm-bottom');bottom.append(el('div','sub farm-side-note','LAN workspace'));sidebar.append(bottom);document.body.prepend(sidebar);
const collapsed=()=>document.body.classList.contains('farm-collapsed');
if(read('farmit.sidebar','expanded')==='collapsed')document.body.classList.add('farm-collapsed');
collapse.onclick=()=>{document.body.classList.toggle('farm-collapsed');save('farmit.sidebar',collapsed()?'collapsed':'expanded');};
const main=document.querySelector('main');
const tasks=el('section');tasks.id='v-tasks';tasks.hidden=true;
const taskTitle=el('h2',null,'Live printer tasks');taskTitle.style.margin='0 0 6px';tasks.append(taskTitle,el('p','sub','Current printer-reported jobs only. Persistent task history and automatic queue scheduling are not available.'));
const search=el('input');search.type='search';search.placeholder='Search live tasks or printer';search.setAttribute('aria-label','Search live tasks');search.style.maxWidth='350px';tasks.append(search);
const taskWrap=el('div','farm-table-scroll');taskWrap.style.marginTop='14px';tasks.append(taskWrap);main.append(tasks);
const fsec=by('v-files'),foldersPane=el('aside','farm-folder-pane'),fileWorkspace=el('div','farm-file-workspace');
foldersPane.append(el('h2',null,'Folders'),by('folderbar'));const fileHeading=el('h2',null,'All files');fileWorkspace.append(fileHeading);
for(const child of [...fsec.children])fileWorkspace.append(child);fsec.append(foldersPane,fileWorkspace);
function makeList(grid,kind,cols){const wrap=el('div','farm-table-scroll farm-'+kind+'-wrap');const header=el('div','farm-list-head');for(const c of cols)header.append(el('span',null,c));grid.before(wrap);wrap.append(header,grid);return wrap;}
const pw=makeList(by('grid'),'printers',['Printer / Status','Task / File','Progress','Temperature','Filament','Actions']);
const fw=makeList(by('fgrid'),'files',['Preview','File / Compatibility / Filament','Actions']);
function switcher(section,grid,wrap,key){const w=el('div','farm-view-switch');w.setAttribute('role','group');w.setAttribute('aria-label','View mode');const buttons={};
for(const [mode,txt] of [['list','☷ List'],['cards','▦ Cards']]){const b=el('button',null,txt);b.type='button';buttons[mode]=b;w.append(b);b.onclick=()=>apply(mode);}
function apply(mode){if(mode!=='cards')mode='list';grid.classList.remove('list-mode');grid.classList.toggle('farm-list-mode',mode==='list');wrap.classList.toggle('farm-list',mode==='list');for(const [k,b] of Object.entries(buttons))b.setAttribute('aria-pressed',String(k===mode));save('farmit.workspace.view.'+key,mode);}
section.querySelector('.tools').append(w);apply(read('farmit.workspace.view.'+key,'list'));}
switcher(by('v-printers'),by('grid'),pw,'printers');switcher(fsec,by('fgrid'),fw,'files');
const brandFilter=el('select','f');brandFilter.setAttribute('aria-label','Printer brand');brandFilter.id='farm-brand-filter';brandFilter.add(new Option('All brands',''));by('pmodel').before(brandFilter);
const getBrand=p=>p.brand||(p.adapter==='bambu_lan'||!p.adapter?'Bambu Lab':p.adapter)||'Unknown';
const getPrinter=id=>list.find(p=>Number(p.id)===Number(id));
const dialog=el('dialog');dialog.id='farm-detail';const detailTop=el('div','farm-detail-top');const detailTitle=el('h2');const close=el('button','btn','✕');close.type='button';close.setAttribute('aria-label','Close printer details');close.onclick=()=>dialog.close();detailTop.append(detailTitle,close);const detailContent=el('div');dialog.append(detailTop,detailContent);document.body.append(dialog);let detailId=null;
const state=p=>!p.online?'Offline':(STATES[p.print?.gcode_state]?.[0]||p.print?.gcode_state||'Unknown');
function findTile(id){return [...by('grid').querySelectorAll('.tile')].find(n=>Number(n.dataset.farmPid)===Number(id));}
function sourceAction(id, selector){const tile=findTile(id);return tile?.querySelector(selector);}
function openDetails(id){detailId=id;updateDetail();if(!dialog.open)dialog.showModal();}
function section(title){const h=el('h3',null,title),b=el('div','farm-detail-box');detailContent.append(h,b);return b;}
function updateDetail(){const p=getPrinter(detailId);if(!p){if(dialog.open)dialog.close();return;}const d=p.print||{};detailTitle.textContent=p.name+' · '+state(p);detailContent.replaceChildren();
const inf=section('Device information');inf.classList.add('farm-detail-info');
for(const [key,val] of [['Brand',getBrand(p)],['Model',p.model_short||p.model||'Unknown'],['Network',`${p.online?'Connected':'Disconnected'} (${p.ip||'—'})`],['Serial number',p.hardware_serial||(p.adapter==='creality'?'Not reported':p.serial)||'—'],['Nozzle',d.nozzle_diameter?d.nozzle_diameter+' mm':p.adapter==='creality'&&d.nozzle_source!=='unverified'?'Not reported (0.4 mm default if not configured)':'Not reported'],['Model source',p.model_source||'Serial prefix'],['Filament system',p.filament_system||((d.ams?.ams||[]).length?'AMS':p.online?'External spool':'Not reported')],['Tags',(p.tags||[]).join(', ')||'—']])inf.append(el('span','sub',key),el('span',null,val));
const edit=el('button','btn sm','Edit tags');edit.onclick=()=>{dialog.close();openEdit('p',p.id);};inf.append(edit,el('span'));
const temp=section('Temperatures');for(const [key,cur,tgt] of [['Nozzle','nozzle_temper','nozzle_target_temper'],['Heatbed','bed_temper','bed_target_temper'],['Chamber','chamber_temper',null]]){const line=el('div',null,`${key}: ${t(d[cur])}${tgt&&d[tgt]!=null?' / '+t(d[tgt]):''}`);line.style.padding='4px';temp.append(line);}
if(window.farmitEnvironmentPanel){window.farmitEnvironmentPanel(p,detailContent);}else{const env=section('Lights & Fan Controls');env.textContent='Controls module failed to load. Check server static files.';}
window.farmitAnycubicPanel?.(p,detailContent);
const filament=section('Filament');if(p.online){filament.innerHTML=fil(p);for(const b of filament.querySelectorAll('[data-slot]'))b.onclick=()=>{dialog.close();openFil(p.id,Number(b.dataset.slot));};}else filament.append(el('div','sub','Printer is offline.'));
const job=section('Current task');job.append(el('div',null,d.subtask_name||d.gcode_file||'No active job'),el('div','sub',`${d.mc_percent??0}% · ${d.total_layer_num?`${d.layer_num||0}/${d.total_layer_num} layers · `:''}${d.mc_remaining_time!=null?eta(d.mc_remaining_time)+' remaining':''}`));
const actions=section('Actions');actions.classList.add('farm-detail-actions');if(p.adapter==='snapmaker_u1'&&typeof u1SendReason==='function'&&u1SendReason(p)){const why=el('div','sub','Send print unavailable: '+u1SendReason(p));why.style.flexBasis='100%';actions.append(why);}const tile=findTile(p.id);
if(tile){for(const original of tile.querySelectorAll('.foot button:not(.farm-row-action)')){const b=el('button',original.className,original.textContent);b.type='button';b.disabled=original.disabled;b.title=original.title;const attrs=[...original.attributes].filter(a=>a.name.startsWith('data-'));b.onclick=()=>{const current=findTile(p.id);const target=[...current?.querySelectorAll('.foot button')||[]].find(x=>attrs.length&&attrs.every(a=>x.getAttribute(a.name)===a.value));if(!target||target.disabled){say('Action no longer available');return;}dialog.close();target.click();};actions.append(b);}}
else {const b=el('button','btn','Return to printers');b.onclick=()=>{dialog.close();setView('printers');};actions.append(b);}
if(!p.capabilities?.camera){const c=section('Camera');c.append(el('div','sub','Camera streaming is not implemented in the current backend.'));}}
function decoratePrinters(){const values=[...new Set(list.map(getBrand))].sort();const old=brandFilter.value;const key=values.join('|');if(brandFilter.dataset.key!==key){brandFilter.replaceChildren(new Option('All brands',''),...values.map(v=>new Option(v,v)));brandFilter.dataset.key=key;brandFilter.value=values.includes(old)?old:'';}
for(const tile of by('grid').querySelectorAll('.tile')){const marker=tile.querySelector('[data-cal],[data-print],[data-rm],[data-collected],[data-id]');const id=marker?.dataset.cal||marker?.dataset.print||marker?.dataset.rm||marker?.dataset.collected||marker?.dataset.id;if(!id)continue;const p=getPrinter(id);if(!p)continue;tile.dataset.farmPid=id;tile.hidden=!!brandFilter.value&&getBrand(p)!==brandFilter.value;
const n=tile.querySelector('.head .name');if(n&&!n.querySelector('button')){const b=el('button','farm-printer-link',p.name);b.type='button';b.onclick=()=>openDetails(p.id);n.replaceChildren(b);}
const foot=tile.querySelector('.foot');if(foot&&!foot.querySelector('.farm-row-action')){const b=el('button','btn sm farm-row-action','Actions ▾');b.type='button';b.onclick=()=>openDetails(p.id);foot.append(b);}}
if(dialog.open)updateDetail();if(view==='tasks')renderTasks();}
function renderTasks(){const q=search.value.toLowerCase().trim();const visible=list.filter(p=>p.online&&['RUNNING','PREPARE','PAUSE','FAILED','FINISH'].includes(p.print?.gcode_state)&&(p.print?.subtask_name||p.print?.gcode_file)&&[p.name,p.print.subtask_name,p.print.gcode_file].join(' ').toLowerCase().includes(q));
const table=el('table','farm-task-table'),head=el('thead'),hr=el('tr');for(const label of ['Task / File','Printer','Status','Progress','Remaining','Actions'])hr.append(el('th',null,label));head.append(hr);table.append(head);const body=el('tbody');
for(const p of visible){const d=p.print||{},tr=el('tr');const title=el('td',null,d.subtask_name||d.gcode_file);const printer=el('td');const pb=el('button','farm-printer-link',p.name);pb.onclick=()=>openDetails(p.id);printer.append(pb,el('span','sub',p.model||'Unknown model'));const progress=el('td',null,`${d.mc_percent??0}%`);const ac=el('td');const ab=el('button','btn sm','Details ▾');ab.onclick=()=>openDetails(p.id);ac.append(ab);tr.append(title,printer,el('td',null,state(p)),progress,el('td',null,d.mc_remaining_time!=null?eta(d.mc_remaining_time):'—'),ac);body.append(tr);}
if(!visible.length){const row=el('tr'),td=el('td','sub','No live tasks match this view.');td.colSpan=6;row.append(td);body.append(row);}table.append(body);taskWrap.replaceChildren(table);}
search.oninput=renderTasks;brandFilter.onchange=decoratePrinters;
const oldRender=render;render=function(){oldRender();decoratePrinters();};
const oldFiles=renderFiles;renderFiles=function(){oldFiles();const selected=by('folderbar').querySelector('[aria-pressed=true]');fileHeading.textContent=selected?selected.childNodes[0]?.textContent||'Files':'Files';};
// Original listeners that captured render functions still update the actual DOM.
// Observe only grid replacement (not subtree edits made by this extension).
new MutationObserver(()=>decoratePrinters()).observe(by('grid'),{childList:true});
new MutationObserver(()=>{const selected=by('folderbar').querySelector('[aria-pressed=true]');fileHeading.textContent=selected?selected.childNodes[0]?.textContent||'Files':'Files';}).observe(by('folderbar'),{childList:true});
const originalSetView=setView;setView=function(v){if(v==='tasks'){originalSetView('tasks');tasks.hidden=false;heading.textContent='Tasks';renderTasks();}else{tasks.hidden=true;originalSetView(v);heading.textContent=v==='files'?'Files':'Printers';}for(const b of nav.querySelectorAll('.tab'))b.setAttribute('aria-selected',String(b.dataset.view===v));};
// Existing print dialogs are restyled as full-height setup workspaces.
const originalMulti=openMulti;openMulti=async function(fid){const f=files.find(x=>Number(x.id)===Number(fid));const form=by('mform');form.querySelector('.farm-setup-file')?.remove();if(f){const summary=el('div','farm-setup-file');if(f.meta?.thumb){const img=el('img');img.src='/api/files/'+f.id+'/thumb';img.alt='File preview';summary.append(img);}const text=el('div');text.append(el('strong',null,f.name),el('div','sub',[f.meta?.model,f.meta?.nozzle?f.meta.nozzle+' mm':null,bytes(f.size)].filter(Boolean).join(' · ')),el('div','sub',(f.meta?.filaments||[]).map(x=>x.type).join(' / ')||'Filament unknown'));summary.append(text);form.querySelector('h2').after(summary);}return originalMulti(fid);};
// A brand-aware registration control is supplied only if the adapter endpoint exists.
if(!by('printerAdapter')){fetch('/api/printer-adapters').then(r=>r.ok?r.json():null).then(catalog=>{if(!Array.isArray(catalog)||by('printerAdapter'))return;const form=by('form'),label=el('label',null,'Printer brand / connection'),s=el('select');s.id='printerAdapter';s.name='adapter';for(const a of catalog){const o=new Option(a.brand+(a.available?'':' — planned'),a.id);o.disabled=!a.available;s.add(o);}label.append(s);form.querySelector('label')?.before(label);}).catch(()=>{});}
render();renderFiles();setView(view==='files'?'files':'printers');
})();
