(() => {
  const el = id => document.getElementById('twin' + id);
  const frame = el('Frame');
  const controls = document.querySelector('.twin');
  let items = [], current = null, busy = false, ready = false, drive = false;
  const initial = {type:'TWIN_APPLY', chargerType:'AC', visualMode:'normal'};

  function send() {
    if (!ready) return;
    frame.contentWindow.postMessage({...(current?.twin_command || initial), playDriveIn:drive}, location.origin);
    drive = false;
  }

  function highlight() {
    controls.querySelectorAll('[data-kind]').forEach(b =>
      b.setAttribute('aria-pressed', b.dataset.kind === (current?.charger_type || 'AC')));
    el('Options').querySelectorAll('button').forEach(b =>
      b.setAttribute('aria-pressed', b.value === current?.scenario));
  }

  function show(twin) {
    current = twin;
    highlight();
    send();
    if (!twin) {
      for (const id of ['Sensor','Link','Class','Cause','Severity','Power']) el(id).textContent = '';
      el('RGB').style.background = '';
      el('Cut').hidden = true;
      el('Score').value = 0;
      el('Edge').textContent = 'Select a scenario to ingest telemetry';
      el('Message').textContent = 'No simulated alert';
      el('Bubble').title = '';
      return;
    }
    const {edge_payload:e, cloud_diagnosis:d} = twin;
    const score = Math.round(d.confidence * 100);
    el('Power').textContent = (e.power_w/1000).toFixed(1)+' kW · '+(e.plugged?'Plugged':'Docked');
    el('Edge').textContent = '50 Hz '+(e.power_50hz_on?'ON':'OFF')+' · EV '+e.car_distance_m+' m · '+e.edge_verdict;
    el('RGB').style.background = 'rgb('+e.led_rgb.join(',')+')';
    const optical = e.charger_type === 'AC' ? 'RGB '+e.led_rgb.join(', ') : 'LCD '+e.screen_class+' '+e.ocr_code;
    el('Sensor').textContent = optical+' · '+e.battery_temp_c+' °C · '+e.power_source+' · '+e.battery_pct+'%';
    el('Cut').hidden = !e.charging_cutoff;
    el('Link').textContent = 'RSSI '+e.link.lte_signal_dbm+' dBm · '+e.link.carrier+' · JSON POST 200 OK';
    el('Class').textContent = d.fault_class+' · '+score+'%';
    el('Score').value = score;
    el('Cause').textContent = d.root_cause;
    el('Severity').textContent = d.severity.toUpperCase();
    const a = d.recommended_action;
    el('Message').textContent = d.title+' · Sentral Plaza / '+e.charger_id+'\n'+
      (e.edge_fault ? '→ '+a.role+' ('+a.urgency+')\n' : '')+
      'Evidence · '+e.edge_verdict+' · '+optical+' · '+el('Power').textContent+' · '+e.battery_temp_c+' °C';
    el('Bubble').title = twin.telegram_preview.replace(/<\/?b>/g,'');
  }

  async function run(scenario, charger_type = current?.charger_type || 'AC') {
    if (busy) return;
    busy = true;
    el('Error').textContent = '';
    controls.querySelectorAll('button').forEach(b => b.disabled = true);
    try {
      const response = await fetch('/api/twin/simulate', {
        method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({scenario, charger_type})
      });
      const data = await response.json();
      if (!response.ok) throw Error(data.error);
      show(data);
    } catch (err) {
      el('Error').textContent = err.message;
      send();
    } finally {
      busy = false;
      controls.querySelectorAll('button').forEach(b => b.disabled = false);
    }
  }

  window.addEventListener('station-state', ({detail}) => {
    const bot = detail.telegram;
    el('Bot').textContent = bot.configured && bot.chats.length ?
      (bot.enabled ? 'Bound · Live alerts enabled' : 'Bound · Disabled') : 'Preview only';
    const twin = detail.chargers.find(c => c.id === 'C-SP-02')?.twin || null;
    if (!busy && (twin?.scenario !== current?.scenario || twin?.charger_type !== current?.charger_type)) show(twin);
  });
  window.addEventListener('message', ev => {
    if (ev.source !== frame.contentWindow || ev.origin !== location.origin) return;
    if (ev.data?.type === 'TWIN_READY') {
      ready = true;
      send();
    } else if (ev.data?.type === 'TWIN_USER_ACTION') {
      const item = items.find(x => x.mode === ev.data.visualMode);
      if (item) run(item.id, ev.data.chargerType);
    }
  });
  el('Drive').onclick = () => { drive = true; send(); };
  controls.querySelectorAll('[data-kind]').forEach(b => b.onclick = () => {
    const selected = items.find(x => x.id === current?.scenario);
    run(selected && (!selected.requires || selected.requires === b.dataset.kind) ? selected.id : 'normal', b.dataset.kind);
  });
  fetch('/api/twin/scenarios').then(r => r.json()).then(data => {
    items = data.scenarios;
    for (const item of items) {
      const button = document.createElement('button');
      button.value = item.id;
      button.dataset.level = item.severity;
      button.textContent = item.title;
      button.onclick = () => run(item.id);
      el('Options').append(button);
    }
    highlight();
  }).catch(err => el('Error').textContent = err.message);
})();
