'use strict';
const $ = id => document.getElementById(id);
const FRESH_SECONDS = 90, LOW_BATTERY = 25;
let state, detail, diagnosis, dialogAction, connected = false, failed = false;
let unitIndex = new Map(), skew = 0, lastSnapshot = '', lastAge = '';
const esc = value => String(value ?? '—').replace(/[&<>"']/g, c => ({
  '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'
})[c]);
const icon = (name, size=15) => `<svg class="icon" aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24"><use href="#i-${name}"/></svg>`;
const tag = (kind,label=kind) => `<span class="tag tag--${esc(kind)}">${esc(label)}</span>`;
const button = (act,label,symbol,id='',style='outline') =>
  `<button type="button" class="btn btn--sm btn--${style}" data-act="${act}" data-id="${esc(id)}">${symbol ? icon(symbol,14):''}${esc(label)}</button>`;
const text = (id, value) => { $(id).textContent = value; };
const age = iso => Math.max(0,Math.floor((Date.now()+skew-Date.parse(iso))/1000));
const stale = item => !(age(item?.last_seen) <= FRESH_SECONDS);
const clock = date => date.toLocaleTimeString('en-GB',{hour12:false});
function time(iso,relative=false) {
  if (!Number.isFinite(Date.parse(iso))) return '—';
  const d=new Date(iso), s=age(iso);
  const value = !relative ? clock(d) : s<60 ? '<1 min ago' : s<3600 ? Math.floor(s/60)+' min ago' :
    s<86400 ? Math.floor(s/3600)+' h ago' : Math.floor(s/86400)+' d ago';
  return `<time datetime="${d.toISOString()}" title="${esc(d.toLocaleString())}">${esc(value)}</time>`;
}
function html(id, markup) {
  const el=$(id);
  if(el._markup===markup) return;
  const active=document.activeElement;
  const key=el.contains(active) && active.dataset.act;
  const top=el.scrollTop;
  el.innerHTML=markup;
  el._markup=markup;
  el.scrollTop=top;
  if(key) [...el.querySelectorAll('[data-act]')].find(n=>n.dataset.act===key && n.dataset.id===active.dataset.id)?.focus({preventScroll:true});
}
function toast(message,error=false) {
  const t=document.createElement('div');
  t.className='toast toast--'+(error?'err':'ok');
  t.innerHTML=icon(error?'alert-triangle':'check-circle',18)+esc(message);
  $('toast-root').append(t);
  setTimeout(()=>t.remove(),error?6000:2600);
}
async function request(path,method='GET',data) {
  const options={method,cache:'no-store'};
  if(data!==undefined) Object.assign(options,{headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
  const response=await fetch('/api/'+path,options);
  const value=await response.json().catch(()=>null);
  if(!response.ok || !value) throw Error('HTTP '+response.status+' · '+(value?.error || response.statusText));
  return value;
}
const unitsFor = id => unitIndex.get(id) || [];
const verified = id => unitsFor(id).some(u=>!stale(u) && !['degraded','offline','unknown'].includes(u.camera_state));
const rank = c => c.status==='faulted'?0:stale(c)||c.status==='offline'||unitsFor(c.id).some(stale)?1:2;
const order = (a,b) => ['open','acked','resolved'].indexOf(a.status)-['open','acked','resolved'].indexOf(b.status) ||
  ['critical','major','minor'].indexOf(a.severity)-['critical','major','minor'].indexOf(b.severity) ||
  Date.parse(b.raised_at)-Date.parse(a.raised_at);
const onlineStatuses=['charging','available','preparing'];
function renderOverview() {
  const {chargers,units,alerts,images,meta,events}=state;
  const online=chargers.filter(c=>onlineStatuses.includes(c.status)).length;
  const faults=chargers.filter(c=>c.status==='faulted'||c.fault?.class==='unit_thermal_cutoff').length;
  const open=alerts.filter(a=>a.status==='open').length;
  const live=units.filter(u=>!stale(u)).length;
  const old=chargers.filter(c=>onlineStatuses.includes(c.status) && stale(c)).length;
  function kpi(name,val,subtitle,color) {
    $('kpi-'+name).className='kpi kpi--'+color;
    text('kpi-'+name+'-value',val);
    text('kpi-'+name+'-note',subtitle);
  }
  kpi('online',online,old?old+' stale reports':'Fleet availability','teal');
  text('kpi-online-den',' / '+chargers.length);
  kpi('faults',faults,open?open+' awaiting ack':faults?'Under review':'All clear',faults?'danger':'neutral');
  kpi('units',units.length,live+' reporting now',units.length>live?'warn':'blue');
  const fusion=chargers.find(c=>c.twin)?.twin.cloud_diagnosis;
  if(fusion) kpi('vision',Math.round(fusion.confidence*100)+'%','Simulation confidence','teal');
  else kpi('vision',meta.vision.state==='ready'?'Ready':'—','Model status','neutral');
  $('kpi-vision').title=fusion ? fusion.note : meta.vision.note || '';
  text('unit-count',units.length); text('units-images-count',images.length);
  text('event-count',events.length); text('alert-count',alerts.filter(a=>a.status!=='resolved').length);
  text('foot-version','SE-3  /  v'+meta.version);
}
function art(type) {
  const station=type==='plug';
  if(!station && type!=='shield-check') return icon(type,30);
  return `<svg width="108" height="75" viewBox="0 0 108 75" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <g opacity=".38" stroke-width="1.3"><path d="M7 63h10m5 0h65m5 0h9M17 22h6m-3-3v6m65-13h6m-3-3v6m0 28h4m-2-2v4M22 45h3"/><circle cx="72" cy="7" r="1"/></g>
    ${station?`<path d="M33 59V15q0-5 5-5h23q5 0 5 5v44m-37 4v-4h41v4" fill="#122b44"/><rect x="39" y="16" width="21" height="13" rx="2" fill="#0b1827"/><path d="M66 27c19 0-1 27 12 27 8 0 3-21 3-25l-7-8m3 4-3 3 4 5 3-2"/><path d="m52 33-9 12h6l-2 9 10-13h-7z" fill="currentColor" stroke="none"/>`:
    `<path d="M54 9q12 8 23 9c0 20-3 32-23 42-20-10-23-22-23-42q12-1 23-9z" fill="#152837"/><path d="m44 34 7 7 14-15" stroke-width="3"/>`}
  </svg>`;
}
function empty(symbol,title,msg,link='',small=false) {
  return `<div class="empty ${small?'empty--sm':''}"><div class="empty-art ${symbol==='plug'?'tone-blue':'tone-neutral'}">${art(symbol)}</div><h3 class="empty-title">${title}</h3><p class="empty-text">${msg}</p>${link}</div>`;
}
function pill(status) {
  const sym={available:'check-circle',faulted:'alert-triangle',charging:'bolt',suspended:'pause',offline:'power-off',preparing:'clock'};
  return `<span class="pill pill--${esc(status)}">${icon(sym[status]||'help-circle',13)}${esc(status)}</span>`;
}
function action(a,compact=false) {
  if(!a?.role) return '<div class="fault-box"><strong>Unassigned</strong> · No action supplied</div>';
  const tone=a.urgency==='immediate'?'critical':a.urgency==='soon'?'soon':'advisory';
  return `<div class="action-box action-box--${tone} ${compact?'action-box--compact':''}">
    <div class="action-head"><span class="role-chip">${icon('user')}${esc(a.role)}</span><span class="urgency">${esc(a.urgency)}</span></div>
    <ol class="steps">${(a.steps||[]).slice(0,compact?1:undefined).map(s=>'<li>'+esc(s)+'</li>').join('')}</ol></div>`;
}
function metrics(m) {
  const kw=m.power_w>=1000;
  const rows=[['Power',kw?+(m.power_w/1000).toFixed(2):m.power_w,kw?'kW':'W'],['Voltage',m.voltage_v,'V'],['Current',m.current_a,'A'],['Plugged',m.plugged==null?null:m.plugged?'Yes':'No','']];
  return '<div class="charger-metrics">'+rows.map(([name,v,u])=>
    `<div class="metric"><div class="metric-k">${name}</div><div class="metric-v ${v==null?'is-missing':''}">${esc(v)}<span class="unit">${v==null?'':u}</span></div></div>`).join('')+'</div>';
}
function health(c) {
  const linked=unitsFor(c.id);
  const notes=[];
  if(c.last_seen && stale(c)) notes.push('Stale · last report '+time(c.last_seen,true));
  if(c.last_seen && !linked.length) notes.push('No linked diagnostic unit');
  for(const u of linked) {
    if(stale(u)) notes.push(esc(u.id)+' stale · last report '+time(u.last_seen,true));
    else if(['degraded','offline'].includes(u.camera_state)) notes.push(esc(u.id)+' · camera '+esc(u.camera_state));
  }
  return notes.length?'<div class="charger-notes">'+notes.map(n=>'<span class="note-line note-line--stale">'+icon('alert-triangle',13)+n+'</span>').join('')+'</div>':'';
}
const shortFault = {
  ac_led_fault:'Red LED Fault', supply_trip:'Mains Off', screen_blank:'Blank LCD',
  emergency_stop:'E-Stop', unit_thermal_cutoff:'Battery Cutoff'
};
function card(c) {
  const m=c.metrics, type=m.charger_type;
  const label=c.label?.replace(/ (Post|Pillar) /,' ')||type;
  const issue=c.fault?.class;
  const note=issue==='cable_drop' && c.twin?'Cable Docked':shortFault[issue] || c.fault?.title ||
    (m.car_present?'EV Present':m.plugged?'Plugged in':m.car_present===false?'Bay clear':'');
  const power=Number.isFinite(m.power_w)?(m.power_w/1000).toFixed(1)+' kW':'';
  const summary=[power,note].filter(Boolean).join(' · ')||'Awaiting report';
  return `<article role="button" tabindex="0" data-act="charger" data-id="${esc(c.id)}" class="charger charger--${esc(c.status)} ${stale(c)?'charger--stale':''}">
    <div class="charger-head"><strong class="charger-id">${esc(c.id)}</strong>
      ${label?`<span class="type-chip">${esc(label)}</span>`:''}${pill(c.status)}</div>
    <div class="charger-foot"><span>${esc(summary)}</span><span class="charger-open">Details ›</span></div>
  </article>`;
}
function fleet() {
  if(!state) return;
  const q=$('charger-search').value.trim().toLowerCase();
  const stationName=id=>(state.stations||[]).find(s=>s.id===id)?.name||'';
  const list=state.chargers.filter(c=>(c.id+' '+(c.site||'')+' '+(c.station_id||'')+' '+stationName(c.station_id)).toLowerCase().includes(q))
      .sort((a,b)=>rank(a)-rank(b)||a.id.localeCompare(b.id));
  renderStations(list);
}
function evidence(items) {
  return items?.length?'<ul class="evidence">'+items.map(s=>'<li class="evidence-item">'+esc(s)+'</li>').join('')+'</ul>':'<p class="evidence-empty">No evidence supplied.</p>';
}
function alertControls(a,drawer=false) {
  const tg=state.telegram;
  return `<div class="alert-actions">
    ${a.status==='open'?button('ack','Acknowledge','check',a.id,'brand'):''}
    ${!drawer?button('alert','View evidence','eye',a.id):''}
    ${tg.configured && tg.chats.length?button('send','Send to Telegram','paper-plane',a.id):''}
  </div>`;
}
function alertCard(a) {
  const site=state.stations.find(s=>s.id===a.station_id)?.name||a.site||'Unassigned';
  const role=(a.action?.role||'Unassigned').replace(/^Authorised electrician$/i,'Electrician');
  const title=({ac_led_fault:'AC LED Red Fault',supply_trip:'Charger Supply Tripped'})[a.fault_class]||a.title;
  return `<article class="alert alert--${esc(a.severity)} alert--${esc(a.status)}" data-act="alert" data-id="${esc(a.id)}">
    <div class="alert-top">${tag(a.severity)}<button class="alert-title" data-act="alert" data-id="${esc(a.id)}">${esc(title)}</button>
      <time class="alert-time">${clock(new Date(a.raised_at)).slice(0,5)}</time></div>
    <div class="alert-line"><span>${esc(site)} · ${esc(a.charger_id)}</span>
      <span class="target-role" title="${esc(role)}">→ ${esc(role)}</span>
      ${a.status==='open'?button('ack','Ack','',a.id):tag(a.status)}</div></article>`;
}
function renderUnits() {
  const rows=state.units.map(u=>{
    const old=stale(u);
    const link=[u.transport||'4G',u.lte_signal_dbm==null?'':u.lte_signal_dbm+' dBm',u.power_source].filter(Boolean);
    return `<tr data-act="unit" data-id="${esc(u.id)}" class="${old?'unit-row--stale':''}">
      <td><button class="unit-cell-link" data-act="unit" data-id="${esc(u.id)}">${esc(u.id)}</button></td>
      <td>${esc(u.charger_id||'—')}</td><td>${esc(link.join(' · '))}</td>
      <td>${old?tag('stale'):u.charging_cutoff?tag('warn','Cutoff'):tag('live')}</td></tr>`;
  });
  html('units-body',rows.length?`<div class="table-wrap"><table class="units-table">
    <thead><tr><th>Unit</th><th>Charger</th><th>Link / Power</th><th>Status</th></tr></thead>
    <tbody>${rows.join('')}</tbody></table></div>`:empty('cpu','No units connected','','',true));
}
function renderEvents() {
  html('events-body',state.events.length?'<ol class="events">'+state.events.map(e=>
    `<li class="event"><span class="event-time">${time(e.at)}</span><span class="kind kind--${esc(e.kind)}">${esc(e.kind)}</span><span class="event-msg">${esc(e.message)}</span></li>`).join('')+'</ol>':
    empty('activity','No events yet','Device updates and operator actions will appear here.','',true));
}
function telegram() {
  if($('telegram-body').contains(document.activeElement) && document.activeElement.matches('input')) return;
  const t=state.telegram, b=t.bind_code;
  const mark='<div class="tg-mark">'+icon('paper-plane',22)+'</div>';
  const title='<h2 class="tg-title">Telegram Fault Reports</h2>';
  const error='<div id="tg-error" role="alert" class="form-error" hidden></div>';
  const draft=$('tg-chat')?.value;
  if(!t.configured) {
    html('telegram-body',`<div class="tg-bar"><div class="tg-brand">${mark}<div class="tg-copy">${title}
      <p class="tg-desc">Connect a bot to send fault reports to your on-call team.</p></div></div>
      <div class="tg-form-wrap"><form class="tg-form" id="tg-connect">
        <label class="field"><span class="sr-only">Bot token</span><input class="input input--mono" placeholder="Enter bot token" id="tg-token" type="password" required autocomplete="off"></label>
        <button class="btn btn--brand">${icon('link')} Save &amp; connect</button></form>${error}</div></div>`);
    return;
  }
  const deepLink=b && /^https:\/\/t\.me\/[\w]+\?start=[\w]+$/.test(b.deep_link)?b.deep_link:null;
  html('telegram-body',`<div class="tg-configured"><div class="tg-cfg-head"><div class="tg-cfg-title">${mark}${title}</div>${error}</div>
    <div class="tg-cards"><section class="tg-card"><h3 class="tg-card-title">Bot status</h3>
    <div class="bot-line"><strong class="bot-name">@${esc(t.bot_username)}</strong>${t.polling?tag('live','Listening'):tag('warn',t.last_error?'Polling error':'Paused')}</div>
    <span class="token-mask">${esc(t.token_hint)}</span><p class="muted">Last poll · ${time(t.last_ok_at)}</p>
    ${t.last_error?'<p class="err-line">'+esc(t.last_error)+'</p>':''}
    <div class="tg-btn-row">${button('test','Send test message','paper-plane')}${button('disconnect','Disconnect bot','x','','danger')}</div></section>
    <section class="tg-card"><h3 class="tg-card-title">Bind a chat</h3>
    ${b?`<div class="bind-active"><div class="bind-code-row"><code class="bind-code">${esc(b.code)}</code>${button('cancel-code','Cancel','x')}</div>
    <span class="bind-expiry">Expires at ${time(b.expires_at)}</span>
    ${deepLink?`<a href="${esc(deepLink)}" target="_blank" rel="noreferrer">Open Telegram &amp; bind ${icon('arrow-up-right')}</a>`:''}
    <p class="bind-or">Or send <code>/bind ${esc(b.code)}</code> to @${esc(t.bot_username)}</p></div>`:
      button('bind','Generate bind code','link','','brand')}
    <form id="tg-add" class="inline-form"><input class="input" required id="tg-chat" placeholder="Or paste a chat ID" aria-label="Chat ID" autocomplete="off"><button class="btn btn--sm btn--outline">Add chat</button></form></section>
    <section class="tg-card"><h3 class="tg-card-title">Bound chats · ${t.chats.length}</h3>
    <div class="chat-list">${t.chats.map(c=>`<div class="chat-row"><div class="chat-info"><div class="chat-title">${esc(c.title)}</div>
    <div class="chat-sub">${esc(c.chat_id)} ${c.username?'@'+esc(c.username):''} · ${time(c.bound_at)}</div></div>${button('unbind','Unbind','x',c.chat_id)}</div>`).join('')||'<p class="muted">Bind a chat to receive reports.</p>'}</div></section></div></div>`);
  if(draft) $('tg-chat').value=draft;
}
function section(title,content) {
  return `<section class="sec"><div class="sec-head"><h3 class="sec-title">${title}</h3></div>${content}</section>`;
}
function fields(obj) {
  return '<dl class="dl">'+Object.entries(obj).map(([k,v])=>`<div class="dl-item"><dt>${esc(k.replaceAll('_',' '))}</dt><dd>${esc(v===true?'Yes':v===false?'No':v)}</dd></div>`).join('')+'</dl>';
}
function vision(img) {
  const status=img.prediction_status;
  const labels=(img.labels||[]).map(l=>`<span class="label-chip">${esc(l.label)}${Number.isFinite(l.confidence)?' · '+esc(l.confidence):''}</span>`).join('');
  const note=status==='error'?'Vision analysis failed.':status==='pending_model'?'Vision model is a placeholder — no analysis yet.':!labels?'No labels returned.':'';
  return `<div class="vision-state vision-state--${status==='error'?'error':labels?'ok':'pending'}"><strong>${esc(status)}</strong> ${note}</div><div class="label-list">${labels}</div>`;
}
function gallery(images) {
  if(!images.length) return '<div class="image-empty">'+icon('image',24)+' No images received for this selection.</div>';
  return '<div class="img-grid">'+images.map(img=>`<article class="img-card"><button class="img-open" data-act="image" data-id="${esc(img.image_id)}">
    <img loading="lazy" alt="Evidence from ${esc(img.unit_id)}" src="${esc(img.url)}"><span class="img-zoom">${icon('eye')}</span></button>
    <div class="img-body"><div class="img-name">${esc(img.url.split('/').pop())}</div><div class="img-time">${esc(img.unit_id)} · ${time(img.received_at)}</div>${vision(img)}</div></article>`).join('')+'</div>';
}
function context() {
  const {type,id}=detail;
  const alert=type==='alert'?state.alerts.find(a=>a.id===id):null;
  const unit=type==='unit'?state.units.find(u=>u.id===id):null;
  const cid=alert?.charger_id || unit?.charger_id || (type==='charger'?id:null);
  const charger=state.chargers.find(c=>c.id===cid);
  const units=unit?[unit]:unitsFor(cid);
  const images=type==='open-images-all'?state.images:state.images.filter(img=>units.some(u=>u.id===img.unit_id));
  return {alert,charger,unit,units,images};
}
function sensorDetails(m) {
  const rgb=m.led_rgb;
  const color=Array.isArray(rgb)&&rgb.length===3&&rgb.every(n=>Number.isInteger(n)&&n>=0&&n<=255)
    ? `<span class="sensor-color" style="background:rgb(${rgb.join(',')})"></span>${rgb.join(', ')}` : '';
  return (color?`<p>LED RGB · ${color}</p>`:'')+fields({
    '50 Hz power':m.power_50hz_on==null?'—':m.power_50hz_on?'ON':'OFF',
    'EV present':m.car_present,'Car sensor':m.car_distance_m==null?'—':m.car_distance_m+' m',
    'LED':m.led_status||m.led_pattern,'Screen':m.screen_class||m.screen,
    'OCR code':m.ocr_code||'—','Night light':m.night_light_on,
    'Battery °C':m.battery_temp_c,'45 °C cutoff':m.charging_cutoff
  });
}
function fusionDetails(d,unit) {
  const pct=n=>Math.round(n*100)+'%';
  return section('ESP32 → 4G → Cloud ML',fields({
    'ESP32':d.pipeline.edge_esp32.edge_verdict,
    '4G LTE':[unit?.carrier,unit?.lte_signal_dbm==null?'':unit.lte_signal_dbm+' dBm'].filter(Boolean).join(' · ')||'—',
    'Cloud diagnosis':d.fault_class,'Confidence':pct(d.confidence),
    'Optical reading':d.vision_class,'Vision score':pct(d.vision_confidence)
  })+`<p class="alert-summary">${esc(d.root_cause)}</p>`);
}
function telegramPreview(a,d) {
  const preview=d?.telegram_preview?.replace(/<\/?b>/g,'') || [
    a.severity.toUpperCase()+' — '+a.title,a.site+' · '+a.charger_id,a.summary,
    '→ '+(a.action?.role||'Unassigned'),...(a.action?.steps||[]).map((step,i)=>(i+1)+'. '+step),
    ...(a.evidence||[])
  ].filter(Boolean).join('\n');
  return section('Telegram preview',`<div class="report-preview">${esc(preview)}</div>`);
}
function drawer() {
  if(!detail) return;
  const {alert:a,charger:c,unit,units,images}=context();
  const all=detail.type==='open-images-all';
  if(!all && (detail.type==='alert'?!a:detail.type==='unit'?!unit:!c)) return closeDrawer();
  const title=all?'Evidence images':a?a.title:unit?unit.id:c.id;
  const subtitle=[a||unit?c?.id:null,c?.site,c?.label].filter(Boolean).map(esc).join(' · ');
  html('drawer-head',`<div class="drawer-head-main"><div class="drawer-eyebrow">${all?'All diagnostic units':a?'Alert evidence':unit?'Diagnostic unit':'Charger details'}</div>
    <h2 class="drawer-title" id="drawer-title">${esc(title)}</h2><p class="drawer-sub">${subtitle}</p></div>
    <button class="drawer-close" data-act="close" aria-label="Close details" title="Close details (Esc)">${icon('x',22)}</button>`);
  const fault=a||c?.fault;
  const historical=a?.status==='resolved';
  const fusion=!historical && (!a || a.fault_class===c?.twin?.cloud_diagnosis.fault_class)
    ? c?.twin?.cloud_diagnosis : null;
  let content='';
  if(c && !historical && !unit) content+=`<div class="alert-top">${pill(c.status)} <span class="muted">Last report · ${time(c.last_seen,true)}</span></div>${health(c)}`;
  if(fusion && !unit) content+=fusionDetails(fusion,units[0]);
  if(fault && !unit) {
    content+=section(a?'Required action':esc(fault.title),`
      <div class="alert-tags">${tag(fault.severity)} ${tag('neutral',fault.fault_class||fault.class)} ${a?tag(a.status):''} ${verified(c?.id)?'':tag('warn','Unverified')}</div>
      ${fusion?'':'<p class="alert-summary">'+esc(fault.summary||'')+'</p>'}
      ${action(a?a.action:c.recommended_action)}
      ${a?`<p class="muted">Raised ${time(a.raised_at)}${a.acked_at?' · Acknowledged by '+esc(a.acked_by)+' at '+time(a.acked_at):''}${a.resolved_at?' · Resolved '+time(a.resolved_at):''}</p>`:''}`);
    if(!fusion) content+=section('Reported evidence',evidence(fault.evidence));
  }
  if(c && !historical && !unit) {
    content+=section('Sensor evidence',sensorDetails(c.metrics));
    content+=section('Charger metrics',metrics(c.metrics));
  }
  if(a) content+=telegramPreview(a,fusion);
  if(!historical) {
    for(const u of units) {
      content+=section('Diagnostic unit · '+esc(u.id),`<div class="alert-meta">${tag(stale(u)?'stale':'live')} Last heartbeat · ${time(u.last_seen,true)}</div>`+fields({
        '4G RSSI':u.lte_signal_dbm==null?'—':u.lte_signal_dbm+' dBm','Carrier':u.carrier,
        'Power':u.power_source,'Battery':u.battery_pct==null?'—':u.battery_pct+'%',
        'Battery °C':u.battery_temp_c,'45 °C cutoff':u.charging_cutoff,'MCU °C':u.mcu_temp_c,
        'Firmware':u.firmware||'—','Uptime (s)':u.uptime_s,'Input voltage (V)':u.input_voltage_v,
        'Camera':u.camera_state,'Frames':u.camera_frames,'First seen':u.first_seen
      }));
      if(unit)content+=section('Sensor evidence',sensorDetails(u));
    }
    content+=section('Evidence images · '+images.length,gallery(images));
  }
  if(c && !a) {
    const alerts=state.alerts.filter(n=>n.charger_id===c.id);
    content+=section('Alert history',alerts.map(n=>`<div class="alert-mini">${tag(n.status)} <button class="link-btn" data-act="alert" data-id="${esc(n.id)}">${esc(n.title)} ${icon('chevron-right')}</button> ${time(n.raised_at)}</div>`).join('')||'<p class="muted">No alerts for this charger.</p>');
  }
  if(diagnosis) {
    const {status,fault_class,severity,confidence,disposition,note}=diagnosis;
    content+=section('Diagnosis result',`<div class="diag">${fields({status,fault_class,severity,confidence:confidence==null?'Not computed':Math.round(confidence*100)+'%'})}<p class="diag-note">${esc(note)}</p>${disposition?action(disposition):'No disposition available.'}</div>`);
  }
  html('drawer-body',content);
  $('drawer-foot').hidden=!c||historical;
  html('drawer-foot',(a?alertControls(a,true):'')+button('diagnose','Run diagnosis','scan','','brand'));
}
let opener,previousImage;
function openDrawer(type,id) {
  if(!detail) opener=document.activeElement;
  detail={type,id}; diagnosis=null;
  $('drawer-root').hidden=false;
  document.body.style.overflow='hidden';
  drawer();
  $('drawer-body').scrollTop=0;
  $('drawer').focus();
}
function closeDrawer() {
  detail=null; diagnosis=null;
  $('drawer-root').hidden=true;
  document.body.style.overflow='';
  opener?.focus({preventScroll:true});
}
function showImage(id) {
  const img=state.images.find(i=>i.image_id===id);
  if(!img) return;
  previousImage=document.activeElement;
  html('lightbox-root',`<div class="lb" role="dialog" aria-label="Evidence image" aria-modal="true"><div class="lb-stage">
    <button class="lb-close" data-act="back" title="Close image" aria-label="Close image">${icon('x',22)}</button>
    <img class="lb-img" src="${esc(img.url)}" alt="Full evidence from ${esc(img.unit_id)}"></div>
    <div class="lb-bar"><div class="lb-info"><a class="lb-name" href="${esc(img.url)}" target="_blank" rel="noopener">${esc(img.url.split('/').pop())} ${icon('arrow-up-right')}</a>
    <div class="lb-meta">${esc(img.unit_id)} · ${time(img.received_at)}</div></div>${vision(img)}</div></div>`);
  $('lightbox-root').hidden=false;
  $('lightbox-root').querySelector('button').focus();
}
async function runDiagnosis() {
  const current=detail;
  const {alert,charger,images,units}=context();
  const result=await request('diagnosis/run','POST',{
    metrics:charger.metrics, charger_id:charger.id, site:charger.site,
    fault_class:alert?alert.fault_class:charger.fault?.class,
    evidence:alert?alert.evidence:charger.fault?.evidence,
    vision:{labels:images[0]?.labels||[],status:images[0]?.prediction_status},
    telemetry:{metrics:charger.metrics,units}
  });
  if(detail!==current) return;
  diagnosis=result.result; drawer();
  $('drawer-body').scrollTop=$('drawer-body').scrollHeight;
}
function render() {
  unitIndex=new Map();
  for(const u of state.units) {
    if(!u.charger_id) continue;
    if(!unitIndex.has(u.charger_id)) unitIndex.set(u.charger_id,[]);
    unitIndex.get(u.charger_id).push(u);
  }
  renderOverview(); fleet(); renderUnits(); renderEvents(); telegram(); drawer();
  const active=state.alerts.filter(a=>a.status!=='resolved').sort(order);
  html('alert-list',active.length?'<div class="alert-list">'+active.map(alertCard).join('')+'</div>':
    empty('shield-check','No active alerts',''));
  const reports=state.events.filter(e=>e.kind==='telegram');
  html('telegram-history',section('Delivery history',reports.map(e=>
    `<p>${time(e.at)} · ${esc(e.message)}</p>`).join('')||'No recent deliveries.'));

}
function chip() {
  const label=failed?'Reconnecting…':connected?'Live':'Connecting…';
  $('conn-chip').className='chip chip--'+(failed?'down':connected?'live':'connecting');
  $('conn-chip').title=failed?'Connection interrupted · retrying every 5 seconds':connected?'Event stream connected':'Connecting to the live stream';
  $('conn-chip').querySelector('.chip-text').textContent=label;
}
let fetching=false, dirty=false, timer;
async function refresh() {
  if(fetching) { dirty=true; return; }
  fetching=true;
  try {
    const next=await request('state');
    skew=Date.parse(next.meta.now)-Date.now() || 0;
    const snapshot=JSON.stringify({...next,meta:{...next.meta,now:null}});
    const ages=[...next.units,...next.chargers].map(x=>[stale(x),Math.floor(age(x.last_seen)/60)]).join('|');
    state=next;

    if(snapshot!==lastSnapshot || ages!==lastAge) render();
    lastSnapshot=snapshot; lastAge=ages; failed=!connected && !!streamError;
  } catch(error) {
    if(!failed) toast('Refresh failed · '+error.message,true);
    failed=true;
  } finally {
    chip(); fetching=false;
    if(dirty) { dirty=false; schedule(); }
  }
}
function schedule() { clearTimeout(timer); timer=setTimeout(refresh,150); }
let returnFocus;
function confirmAction(title,msg,label,fn) {
  returnFocus=document.activeElement;
  dialogAction=fn;
  html('confirm-root',`<div class="confirm-card" role="alertdialog" aria-modal="true" aria-labelledby="confirm-title">
    <div class="confirm-head"><span class="confirm-ico">${icon('alert-triangle',21)}</span><h2 class="confirm-title" id="confirm-title">${title}</h2></div>
    <p class="confirm-text">${msg}</p><div class="confirm-actions">${button('cancel','Cancel')}${button('confirm',label,null,'','danger')}</div></div>`);
  $('confirm-root').hidden=false;
  $('confirm-root').querySelector('button').focus();
}
function cancel() {
  dialogAction=null; $('confirm-root').hidden=true;
  returnFocus?.focus({preventScroll:true});
}
function dismiss() {
  if(!$('confirm-root').hidden) cancel();
  else if(!$('lightbox-root').hidden) {
    $('lightbox-root').hidden=true; previousImage?.focus();
  } else if(detail) closeDrawer();
}
async function mutate(path,msg,method='POST',data) {
  const result=await request(path,method,data);
  if(path.startsWith('demo/')) {
    $('charger-search').value='';
    $('charger-list').scrollTop=$('alert-list').scrollTop=0;
    lastSnapshot='';
  }
  if(path==='telegram/chats' && $('tg-chat')) $('tg-chat').value='';
  await refresh();
  toast(msg);
  return result;
}
function seed() {
  return openDemoPicker();
}
const actions={
  seed,
  clear:()=>confirmAction('Clear console data?','Remove stations, chargers, units, alerts, image records and events from memory. Bot settings and uploaded files will remain.','Clear data',()=>mutate('demo/clear','Console cleared')),
  'add-station':()=>openStationForm(),
  cancel, confirm:()=>{const run=dialogAction; cancel(); return run?.();},
  back:dismiss,close:closeDrawer,image:showImage,diagnose:runDiagnosis,
  ack:id=>mutate('alerts/'+encodeURIComponent(id)+'/ack','Alert acknowledged','POST',{by:'console'}),
  send:id=>mutate('alerts/'+encodeURIComponent(id)+'/telegram','Report sent'),
  bind:()=>mutate('telegram/bind-code','Bind code generated'),
  'cancel-code':()=>mutate('telegram/bind-code','Bind code cancelled','DELETE'),
  test:()=>mutate('telegram/test','Test message sent'),
  disconnect:()=>confirmAction('Disconnect bot?','All chat bindings and pending codes will be removed.','Disconnect',()=>mutate('telegram/config','Bot disconnected','DELETE')),
  unbind:id=>confirmAction('Unbind this chat?','This chat will stop receiving fault reports.','Unbind',()=>mutate('telegram/chats/'+encodeURIComponent(id),'Chat unbound','DELETE'))
};
async function perform(el,fn) {
  if(el.disabled) return;
  el.disabled=true;
  try { await fn(); } catch(error) {
    const err=$('tg-error');
    if(err && $('telegram-body').contains(el)) { err.hidden=false; err.textContent=error.message; }
    else toast(error.message,true);
  } finally { el.disabled=false; }
}
const tabs=[...document.querySelectorAll('.operations [role=tab]')];
tabs.forEach((tab,i)=>{
  tab.onclick=()=>{
    for(const item of tabs){
      const active=item===tab;
      item.setAttribute('aria-selected',String(active));
      item.tabIndex=active?0:-1;
      $(item.getAttribute('aria-controls')).hidden=!active;
    }
  };
  tab.onkeydown=event=>{
    const next={ArrowRight:i+1,ArrowLeft:i-1,Home:0,End:tabs.length-1}[event.key];
    if(next===undefined)return;
    event.preventDefault();
    const target=tabs[(next+tabs.length)%tabs.length];
    target.focus();
    target.click();
  };
});
$('btn-seed').dataset.act='seed';
$('btn-clear').dataset.act='clear';
$('charger-search').addEventListener('input',fleet);
document.addEventListener('click',event=>{
  if(document.querySelector('dialog[open]') || event.target.closest('dialog')) return;
  if(event.target.classList.contains('overlay')) return dismiss();
  const el=event.target.closest('[data-act]');
  if(!el || !state) return;
  const {act,id}=el.dataset;
  if(act==='ack') event.stopPropagation();
  if(['charger','alert','unit','open-images-all'].includes(act)) openDrawer(act,id);
  else if(actions[act]) perform(el,()=>actions[act](id));
});
document.addEventListener('keydown',event=>{
  if(document.querySelector('dialog[open]') || event.target.closest('dialog')) return;
  if(event.key==='Escape') return dismiss();
  if(event.target.matches('article[role="button"]') && ['Enter',' '].includes(event.key)) {
    event.preventDefault(); event.target.click();
  }
  if(event.key!=='Tab') return;
  const root=['confirm-root','lightbox-root','drawer-root'].map($).find(el=>!el.hidden);
  if(!root) return;
  const targets=[...root.querySelectorAll('button:not(:disabled),a[href],input')].filter(e=>e.getClientRects().length);
  const first=targets[0],last=targets.at(-1);
  if(event.shiftKey && (document.activeElement===first || document.activeElement===$('drawer'))) {event.preventDefault();last?.focus();}
  else if(!event.shiftKey && document.activeElement===last) {event.preventDefault();first?.focus();}
});
document.addEventListener('submit',e=>{
  if(document.querySelector('dialog[open]') || e.target.closest('dialog')) return;
  e.preventDefault();
  const form=e.target;
  $('tg-error').hidden=true;
  const connect=form.id==='tg-connect';
  const data=connect?{bot_token:$('tg-token').value.trim()}:{chat_id:$('tg-chat').value.trim()};
  form.querySelector('input').blur();
  perform(form.querySelector('button'),()=>mutate(connect?'telegram/config':'telegram/chats',connect?'Bot connected':'Chat added','POST',data));
});
$('telegram-body').addEventListener('focusout',()=>setTimeout(()=>{if(state) telegram();},0));
function tick() {
  const now=new Date();
  text('clock',clock(now)); $('clock').dateTime=now.toISOString();
}
let streamError=false;
if(window.EventSource) {
  const source=new EventSource('/api/stream');
  source.onopen=()=>{connected=true; streamError=false; failed=false; chip(); schedule();};
  source.onerror=()=>{connected=false; streamError=failed=true; chip();};
  source.addEventListener('state',schedule);
} else {streamError=true;}
tick(); setInterval(tick,1000);
refresh(); setInterval(refresh,5000);
