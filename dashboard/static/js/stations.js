'use strict';
const foldedStations=new Set();
const stationSymbol=`<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="M2 21h20M4 21V4l10-2v19m0-14 6 2v12M8 7h2m-2 4h2m-2 4h2m7-3h.1m-.1 4h.1"/></svg>`;
function renderStations(list) {
  const q=$('charger-search').value.trim().toLowerCase();
  const groups=new Map(state.stations.map(s=>[s.id,{...s,items:[]}]));
  const loose=[];
  for(const c of list) (groups.get(c.station_id)?.items||loose).push(c);
  const visible=[...groups.values()].filter(g=>g.items.length || (g.name+' '+g.id).toLowerCase().includes(q));
  visible.sort((a,b)=> (a.items.length?rank(a.items[0]):3)-(b.items.length?rank(b.items[0]):3) || a.name.localeCompare(b.name));
  text('charger-count',visible.length);
  if(loose.length) visible.push({id:'',name:'Unassigned reports',items:loose});
  if(!visible.length) {
    html('charger-list',q?empty('search','No matching stations','Try a station name, station ID or charger ID.'):
      empty('plug','No stations yet','Awaiting registration.',
        '<button class="empty-link" data-act="add-station">Add station '+icon('arrow-right')+'</button>'));
    return;
  }
  html('charger-list',visible.map(({id,name,items})=>{
    const faults=items.filter(c=>c.status==='faulted'||c.fault?.class==='unit_thermal_cutoff').length;
    const open=q!=='' || !foldedStations.has(id);

    return `<section class="station" data-station="${esc(id)}">
      <div class="station-bar">
        <button class="station-toggle" data-action="toggle" aria-expanded="${open}" aria-controls="group-${esc(id)}">
          <span class="station-icon">${id?stationSymbol:icon('alert-triangle',20)}</span>
          <span class="station-info"><strong>${esc(name)}</strong>
          <small>${items.length} ${id?'charger':'report'}${items.length===1?'':'s'}${faults?`<b> · ${faults} fault${faults===1?'':'s'}</b>`:''}</small></span>
          ${icon('chevron-right',16)}
        </button>
        ${id?'<button class="btn btn--sm btn--outline" data-action="add"><span aria-hidden="true">＋</span> Add charger</button>':''}
      </div>
      <div id="group-${esc(id)}" ${open?'':'hidden'}>
        ${items.length?'<div class="fleet-grid">'+items.map(card).join('')+'</div>':'<p class="station-hint">No chargers registered.</p>'}
      </div>
    </section>`;
  }).join(''));
}
document.getElementById('charger-list').addEventListener('click',event=>{
  const btn=event.target.closest('[data-action]');
  if(!btn) return;
  const id=btn.closest('[data-station]').dataset.station;
  if(btn.dataset.action==='add') return openChargerForm(id);
  const group=$('group-'+id);
  group.hidden=!group.hidden;
  btn.setAttribute('aria-expanded',String(!group.hidden));
  if(group.hidden) foldedStations.add(id);
  else foldedStations.delete(id);
});
function stationDialog(title,caption,body,submit,onSave) {
  if(document.querySelector('dialog[open]')) return;
  const dialog=document.createElement('dialog');
  dialog.className='st-dialog';
  dialog.setAttribute('aria-labelledby','st-title');
  dialog.innerHTML=`<form>
    <header><div><h2 id="st-title">${esc(title)}</h2><p>${esc(caption)}</p></div>
      <button class="drawer-close" type="button" aria-label="Close" title="Close">${icon('x',18)}</button></header>
    <div class="st-inner">${body}<div class="form-error" role="alert" hidden></div></div>
    <footer><button type="button" class="btn btn--outline">Cancel</button><button type="submit" class="btn btn--brand">${esc(submit)}</button></footer>
  </form>`;
  document.body.append(dialog);
  const form=dialog.querySelector('form'), send=form.querySelector('[type=submit]'), error=form.querySelector('.form-error');
  function close() { if(!send.disabled) dialog.close(); }
  dialog.querySelectorAll('button[type=button]').forEach(b=>b.onclick=close);
  dialog.addEventListener('click',e=>{if(e.target===dialog) close();});
  dialog.addEventListener('cancel',e=>{if(send.disabled) e.preventDefault();});
  dialog.onclose=()=>dialog.remove();
  form.onsubmit=async e=>{
    e.preventDefault();
    if(send.disabled) return;
    const values=Object.fromEntries(new FormData(form));
    send.disabled=true;
    error.hidden=true;
    try {
      await onSave(values);
      dialog.close();
    } catch(err) {
      error.textContent=err.message;
      error.hidden=false;
    } finally { send.disabled=false; }
  };
  dialog.showModal();
  form.querySelector('input,select')?.focus();
  return dialog;
}
function stationField(label,key,example,limit,required=false) {
  const id=key==='id';
  return `<label class="field"><span class="field-label">${label}${required?'':' (optional)'}</span>
    <input class="input" name="${key}" autocomplete="off" placeholder="${example}" maxlength="${limit}" ${required?'required':''}
      ${id?'pattern="[a-zA-Z0-9_\\-]{1,64}" title="Letters, numbers, underscores and hyphens only"':''}></label>`;
}
async function register(path,values,sid,notice) {
  await request(path,'POST',values);
  foldedStations.delete(sid);
  $('charger-search').value='';
  await refresh();
  fleet();
  $('charger-list').querySelector('[data-station="'+CSS.escape(sid)+'"]')?.scrollIntoView({block:'nearest'});
  toast(notice);
}
function openStationForm() {
  stationDialog('Add station','Register a location before adding its chargers.',
    stationField('Station ID','id','ST-KL',64,true)+stationField('Station name','name','KL Sentral',100,true),
    'Add station',v=>register('stations',v,v.id,'Station added · '+v.name));
}
function openChargerForm(id) {
  const station=state.stations.find(s=>s.id===id);
  if(!station) return;
  stationDialog('Add charger',station.name+' · '+id,
    stationField('Charger ID','id','C-09',64,true)+'<p>Use the ID sent by the device. An unassigned charger will keep its readings and active alerts.</p>'+
    stationField('Bay','bay','Bay 9',80)+stationField('Label','label','AC 7 kW',80),
    'Add charger',v=>register('stations/'+encodeURIComponent(id)+'/chargers',v,id,v.id+' added to '+station.name));
}
async function openDemoPicker() {
  const {scenarios}=await request('demo/scenarios');
  const dlg=stationDialog('Choose a demo scenario','3 stations · 4 chargers · 4 diagnostic units',
    `<label class="field"><span class="field-label">Scenario</span><select name="scenario" class="input">${scenarios.map(s=>`<option value="${esc(s.id)}">${esc(s.title)}</option>`).join('')}</select></label>
     <div class="st-preview" aria-live="polite"></div>
     <div class="st-warn">${icon('alert-triangle',17)}<span>Loading replaces all current stations, chargers, units, alerts, image records and events. Bound Telegram chats may receive demo alerts.</span></div>`,
    'Load scenario',async v=>{
      foldedStations.clear();
      await mutate('demo/seed','Loaded · '+scenarios.find(s=>s.id===v.scenario).title,'POST',v);
    });
  if(!dlg) return;
  const select=dlg.querySelector('select');
  function preview() {
    const item=scenarios[select.selectedIndex];
    dlg.querySelector('.st-preview').innerHTML=`<h3>What happens</h3><p>${esc(item.description)}</p>
      <h3>Expected response</h3><p>${esc(item.expected)}</p>`;
  }
  select.onchange=preview;
  preview();
}
