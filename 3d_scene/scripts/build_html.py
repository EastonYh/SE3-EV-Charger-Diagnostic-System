from pathlib import Path
from html.parser import HTMLParser
import json,struct,base64,re,io
from PIL import Image
root=Path(__file__).resolve().parents[1]
glb=(root/'dist/ev_station_scene.glb').read_bytes()
m=json.loads((root/'dist/scene_manifest.json').read_text())
def validate_glb(raw):
 """Validate the single-buffer, embedded-image glTF 2.0 profile used by the viewer."""
 def check(ok,where):
  if not ok:raise ValueError('Invalid GLB: '+where)
 def integer(x):
  return type(x) is int and x>=0
 def index(i,items,where):
  check(integer(i) and i<len(items),where)
  return items[i]
 check(len(raw)>=28,'truncated header')
 magic,version,total,n,kind=struct.unpack_from('<4sIII4s',raw)
 check((magic,version,total,kind)==(b'glTF',2,len(raw),b'JSON'),'file header')
 check(n>0 and n%4==0 and n+28<=total,'JSON chunk length')
 doc=json.loads(raw[20:20+n].decode('utf8'))
 check(doc['asset']['version']=='2.0','asset version')
 length,marker=struct.unpack_from('<I4s',raw,20+n)
 check(marker==b'BIN\x00',f'BIN chunk type {marker.hex()}, expected 42494e00')
 binary=memoryview(raw)[n+28:]
 check(length==len(binary) and length%4==0,'BIN length or alignment')
 def entries(key):
  items=doc.get(key)
  check(isinstance(items,list) and items and all(isinstance(o,dict) for o in items),key)
  return items
 buffers=entries('buffers')
 check(len(buffers)==1 and 'uri' not in buffers[0],'expected one embedded buffer')
 limit=buffers[0].get('byteLength')
 check(integer(limit) and limit>0 and 0<=length-limit<=3,'buffers[0].byteLength or padding')
 check(not any(binary[limit:]),'nonzero BIN padding')
 views=entries('bufferViews')
 for i,v in enumerate(views):
  pos,count=v.get('byteOffset',0),v.get('byteLength')
  check(integer(v.get('buffer')) and v['buffer']==0 and integer(pos) and
        integer(count) and count>0 and pos+count<=limit,f'bufferViews[{i}]')
 images=entries('images')
 formats={'image/png':'PNG','image/jpeg':'JPEG'}
 for i,img in enumerate(images):
  label=f'images[{i}]'
  v=index(img.get('bufferView'),views,label+'.bufferView')
  check('uri' not in img and img.get('mimeType') in formats,label+' URI or MIME')
  pos=v.get('byteOffset',0)
  data=binary[pos:pos+v['byteLength']]
  try:
   with Image.open(io.BytesIO(data)) as im:
    check(im.format==formats[img['mimeType']],label+' MIME mismatch')
    im.verify()
   with Image.open(io.BytesIO(data)) as im:im.load()
  except Exception as e:raise ValueError(label+' image decode failed') from e
 textures=entries('textures')
 for i,t in enumerate(textures):
  index(t.get('source'),images,f'textures[{i}].source')
  if 'sampler' in t:index(t['sampler'],doc.get('samplers',[]),f'textures[{i}].sampler')
 def material_links(obj,path):
  for key,value in obj.items():
   if key.endswith('Texture'):
    check(isinstance(value,dict),path+'.'+key)
    index(value.get('index'),textures,path+'.'+key+'.index')
   elif isinstance(value,dict):material_links(value,path+'.'+key)
 for i,m in enumerate(entries('materials')):material_links(m,f'materials[{i}]')
 for i,a in enumerate(entries('accessors')):
  label=f'accessors[{i}]'
  v=index(a.get('bufferView'),views,label+'.bufferView')
  offset,count=a.get('byteOffset',0),a.get('count')
  width={5120:1,5121:1,5122:2,5123:2,5125:4,5126:4}[a['componentType']]
  item=width*{'SCALAR':1,'VEC2':2,'VEC3':3,'VEC4':4,'MAT4':16}[a['type']]
  stride=v.get('byteStride',item)
  check(integer(count) and count>0 and integer(offset) and integer(stride) and
        stride>=item and stride%width==0 and (offset+v.get('byteOffset',0))%width==0
        and offset+(count-1)*stride+item<=v['byteLength'],label+' byte range')
 print('GLB validated: JSON',n,'BIN',length,'views',len(views),'images',len(images),
       'textures',len(textures),'materials',len(doc['materials']),'accessors',len(doc['accessors']))
 return doc

doc=validate_glb(glb)
size=len(glb)
nodes={o['name']:o for o in doc['nodes']}
assert set(m['nodes'])<=nodes.keys()
assert size<=5500000
assert 'KHR_materials_clearcoat' in doc['extensionsUsed']
baseline=root/'dist/baseline_visual.json'
if baseline.exists():
 old=json.loads(baseline.read_bytes())
 assert old['manifest']==m
 for name in m['nodes']:
  assert old['nodes'][name]==[nodes[name].get(k) for k in ('translation','rotation','scale')],name
for material in doc['materials']:
 if material['name'] in ('Asphalt','Concrete','Satin','Graphite','Body','Lid','Carrier','EPDM','bay'):
  assert 'metallicRoughnessTexture' in material['pbrMetallicRoughness'] and 'normalTexture' in material,material['name']
print('Packed maps:',', '.join(i['name'] for i in doc['images']))

assert all('bufferView' in a for a in doc['images'])
assert 'KHR_draco_mesh_compression' not in doc.get('extensionsUsed',[])
def children(k):return [doc['nodes'][i]['name'] for i in nodes[k]['children']]
assert set(m['lifts'])<=set(children('EVCase_Assembly'))
assert {'Wheel_FL','Wheel_FR','Wheel_RL','Wheel_RR'}<=set(children('EV_Car'))
assert 'EVCase_Assembly' in children('Pole_Collar') and 'Pole_Collar' in children('Diagnostic_Pole')
roots=[doc['nodes'][i]['name'] for i in doc['scenes'][doc['scene']]['nodes']]
assert 'Diagnostic_Pole' in roots
assert not {'Mounting_Clamp','Power_Clip'} & nodes.keys()
for k,expected in [('Diagnostic_Pole',m['pole']),('EV_Car',m['parked']),('AC_Head',m['acHeadCenter'])]:
 x,y,z=expected
 assert all(abs(a-b)<1e-6 for a,b in zip(nodes[k]['translation'],[x,z,-y]))
assert min(m['minSeparation'].values())>0
assert 'Car_Sensor' in children('Pole_Collar')
for key in ('AC','DC'):
 metrics=m['armMetrics'][key]
 assert .012<=metrics['sideGap']<=.018 and metrics['sweptCadGap']>0
 assert len(m['viewsByMode'][key])==5
 pole=m['pole_pos_'+key.lower()]
 sensor=m['car_sensor_'+key.lower()]
 origin=m['caseOrigins'][key]
 for name,point in [('EVCase_Assembly',origin),('Car_Sensor',sensor)]:
  x,y,z=nodes[name]['translation']
  # The housing translates by the change in pole setback to keep its lens at the bay.
  actual=[pole[0]+x,pole[1]-z,pole[2]+y]
  if name=='Car_Sensor':actual[1]-=.022+pole[1]-m['pole_pos_ac'][1]
  assert max(abs(a-b) for a,b in zip(actual,point))<1e-6
assert .025<=m['lensRange']['AC']<=.035

for mode in ('AC','DC'):
 group='Charger_'+mode
 assert group in roots
 assert ('Sensor_AC_LED' if mode=='AC' else 'Sensor_DC_Camera') in children('Diagnostic_Pole')
 assert 'AC_LCD' not in nodes and 'DC_LCD' in children('Charger_DC')
 assert len(children('AC_LED_Strip'))==4
 for suffix in ['LED_Strip','Cable_Docked','Cable_Plugged']:
  k=mode+'_'+suffix
  assert k in children(group)
  if 'Cable' in k:assert len(children(k))>=8
assert len(children('EVCase_Lid'))==32
for name in ['Body','Lid','Seal','PCB','Carrier']:
 o=nodes['EVCase_'+name]
 pos=doc['accessors'][doc['meshes'][o['mesh']]['primitives'][0]['attributes']['POSITION']]
 assert max(pos['max'])<.15 and 'scale' not in o
 print(name,[round(k,5) for k in pos['min']+pos['max']])
for k in ['Wheel_FL','Wheel_FR','Wheel_RL','Wheel_RR']:
 x,y,z=nodes[k]['translation']
 assert abs(y-m['radius'])<1e-6 and abs(abs(z)*2-m['wheelbase'])<1e-6
assert len(children('EVCase_PCB'))>70
for name in m['renders']:
 with Image.open(root/'renders'/(name+'.png')) as im:
  assert im.size==(1280,720)
  im.verify()
html=r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>EVCase R4 · Malaysia AC station</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#101d29;color:#effaff;font:14px 'Segoe UI',sans-serif;overflow:hidden;--mint:#6cf3ce}
canvas{display:block}button,select{border:1px solid #ffffff23;background:#152737;color:inherit;border-radius:9px;font:inherit;padding:9px 13px;cursor:pointer}
button:hover,button.on{border-color:var(--mint);color:var(--mint)}button.primary{background:var(--mint);color:#0a2626;font-weight:700;min-width:74px}
aside,footer,header,#toggle{position:fixed;background:#091521df;border:1px solid #ffffff21;backdrop-filter:blur(17px);box-shadow:0 10px 32px #06122033;border-radius:17px;padding:16px}
header{left:20px;top:20px;display:flex;align-items:center;gap:18px}strong{font-size:19px;letter-spacing:-.4px}small{display:block;color:var(--mint);letter-spacing:1.8px;font:600 10px monospace;margin-bottom:5px}nav{display:flex;gap:5px}nav button{background:transparent;border-color:transparent}
#toggle{right:20px;top:20px;padding:12px;z-index:3}aside{right:20px;top:90px;width:246px}section{display:flex;justify-content:space-between;gap:12px;padding:10px 0;border-bottom:1px solid #ffffff18;color:#acbdce}b{color:white;font-weight:600;font-variant-numeric:tabular-nums}aside small{line-height:14px}aside section{line-height:18px;font-size:13px;gap:5px}aside button{display:block;line-height:18px;width:100%;margin-top:10px}
footer{bottom:18px;left:50%;transform:translateX(-50%);width:min(820px,96vw);display:grid;grid-template-columns:auto auto 1fr auto auto;align-items:center;gap:10px}
#phase{grid-column:1/4;font-weight:600}label{grid-column:4/6}input{accent-color:var(--mint);vertical-align:middle;cursor:pointer;min-width:0}#time{width:100%}#lift{width:94px}#alert{margin-top:12px;padding:10px;border:1px solid #ffb84666;border-radius:9px;background:#ffb84610;color:#ffce78;font:13px/18px "Segoe UI",sans-serif;pointer-events:none}
#loading{position:absolute;top:48%;width:100%;text-align:center}.quiet main,[hidden]{display:none!important}
@media(max-width:1050px){header{left:8px;top:8px;padding:7px;max-width:calc(100% - 110px)}header div{display:none}nav{overflow:auto}button{white-space:nowrap;padding:7px}aside{top:66px;right:8px;transform-origin:top right;transform:scale(.8)}footer{padding:9px;font-size:12px;gap:5px}#toggle{top:8px;right:8px}}
.modes{display:grid;grid-template-columns:1.6fr 1fr;gap:4px;margin:9px 0 4px}.modes button{padding:7px 2px;font-size:12px;margin:0;white-space:nowrap}.modes .on{background:#15423e}
</style>
<script type="importmap">{"imports":{"three":"https://cdn.jsdelivr.net/npm/three@0.170.0/build/three.module.js","three/addons/":"https://cdn.jsdelivr.net/npm/three@0.170.0/examples/jsm/"}}</script></head>
<body><div id="loading">Loading EVCase R4 · Three.js requires access to jsDelivr</div>
<button id="toggle">Hide HUD</button><main>
<header><div><small id="subtitle">MALAYSIA / 22 kW AC POST</small><strong>EVCase R4</strong></div><nav id="views"></nav></header>
<aside><small>LIVE SIMULATION</small>
<div class="modes" role="group" aria-label="Charger type"><button id="AC" class="on">AC Post (50×30)</button><button id="DC">DC Pillar</button></div>
<section>Car<b id="car"></b></section><section>Power<b id="power"></b></section><section><span id="reader">LED Sensor</span><b id="screen"></b></section><section>System<b id="system"></b></section>
<button id="cone">Show sensor cone</button><button id="fault">Simulate Fault</button>
<div id="alert" role="alert" hidden></div></aside>
<footer><div id="phase"></div><label>Explode <input type="range" id="lift" value="0"><b id="pct">0%</b></label>
<button class="primary" id="play">Play</button><button id="replay">Replay</button>
<input id="time" type="range" min="0" max="1000" value="850" aria-label="Timeline"><b id="stamp"></b>
<select id="speed" aria-label="Speed"><option value=".5">0.5×</option><option value="1" selected>1×</option><option value="2">2×</option></select></footer></main>
<script type="module">
import * as T from 'three';
import {OrbitControls} from 'three/addons/controls/OrbitControls.js';
import {RoomEnvironment} from 'three/addons/environments/RoomEnvironment.js';
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';
const $=id=>document.getElementById(id), M=MANIFEST, V=([x,y,z])=>new T.Vector3(x,z,-y);
const buffer=Uint8Array.from(atob('PAYLOAD'),c=>c.charCodeAt(0)).buffer;
const scene=new T.Scene(),camera=new T.PerspectiveCamera(36,1,.06,160),renderer=new T.WebGLRenderer({antialias:true,logarithmicDepthBuffer:true,powerPreference:'high-performance'});
document.body.append(renderer.domElement);
renderer.setPixelRatio(Math.min(2,devicePixelRatio));renderer.toneMapping=T.ACESFilmicToneMapping;
renderer.shadowMap.enabled=true;renderer.shadowMap.type=T.PCFSoftShadowMap;
const haze=new T.Color(0xffeed6);
scene.background=haze;scene.fog=new T.FogExp2(haze,.034);
const sky=new T.Mesh(new T.SphereGeometry(67,48,24),new T.ShaderMaterial({
 side:T.BackSide,depthTest:false,depthWrite:false,uniforms:{haze:{value:haze},zenith:{value:new T.Color(0x398bde)}},
 vertexShader:`varying vec3 ray;
 void main(){ray=position;gl_Position=projectionMatrix*vec4(mat3(viewMatrix)*position,1.0);}`,
 fragmentShader:`varying vec3 ray;uniform vec3 haze,zenith;
 void main(){
 vec3 d=normalize(ray);
 float glow=max(0.0,dot(d,normalize(vec3(7.,5.,4.))));
 vec3 c=mix(haze,zenith,pow(smoothstep(0.,.87,d.y),.47));
 gl_FragColor=vec4(c+vec3(1.,.78,.47)*(pow(glow,22.)*.58+pow(glow,540.)*4.),1.);
 #include <tonemapping_fragment>
 #include <colorspace_fragment>
 }`
}));
sky.frustumCulled=false;sky.renderOrder=-100;scene.add(sky);
const env=new T.PMREMGenerator(renderer);scene.environment=env.fromScene(new RoomEnvironment(),.04).texture;env.dispose();
const sun=new T.DirectionalLight(0xffe2b4,3.1);sun.position.set(14,10,8);sun.castShadow=true;
sun.shadow.mapSize.set(2048,2048);Object.assign(sun.shadow.camera,{left:-13,right:13,top:13,bottom:-13,near:1,far:40});sun.shadow.camera.updateProjectionMatrix();
sun.shadow.normalBias=.025;sun.shadow.bias=-.0003;
scene.add(sun,new T.HemisphereLight(0xc4e3ff,0xaa8c70,1.12));
const controls=new OrbitControls(camera,renderer.domElement);controls.enableDamping=true;controls.minDistance=.08;controls.maxDistance=24;controls.maxPolarAngle=Math.PI*.498;
$('toggle').onclick=()=>{$('toggle').textContent=document.body.classList.toggle('quiet')?'Show HUD':'Hide HUD'};
new GLTFLoader().parse(buffer,'',({scene:model})=>{
scene.add(model);
const N=Object.fromEntries(M.nodes.map(k=>[k,model.getObjectByName(k)]));
for(const [k,o] of Object.entries(N))if(!o)throw Error(k);
// Batch repeated static plaza meshes only. The hero hierarchy stays independently addressable.
model.updateMatrixWorld(true);
const groups=new Map(),plaza=model.getObjectByName('Sentral_Plaza');
for(const o of plaza.children){
 if(!o.isMesh||o.children.length)continue;
 const key=o.geometry.uuid+o.material.uuid;
 if(!groups.has(key))groups.set(key,[]);
 groups.get(key).push(o);
}
for(const copies of groups.values()){
 if(copies.length<3)continue;
 const first=copies[0],batch=new T.InstancedMesh(first.geometry,first.material,copies.length);
 copies.forEach((o,i)=>{batch.setMatrixAt(i,o.matrix);plaza.remove(o)});
 batch.instanceMatrix.needsUpdate=true;plaza.add(batch);
}
const filtered=new Set(),heads=new Set();
const anisotropy=Math.min(renderer.capabilities.getMaxAnisotropy(),8);
function filterTexture(tex){
 if(!tex||filtered.has(tex))return;
 filtered.add(tex);
 tex.anisotropy=anisotropy;
 tex.generateMipmaps=true;
 tex.minFilter=T.LinearMipmapLinearFilter;
 tex.magFilter=T.LinearFilter;
 tex.needsUpdate=true;
}
function decal(mat){
 mat.polygonOffset=true;
 mat.polygonOffsetFactor=-2;
 mat.polygonOffsetUnits=-2;
 return mat;
}
const graphics=new Set(['bay','Road paint','sign','plaza','tariff','dc_lcd','brand','ac_mark','ac_tap','rfid','plate']);
model.traverse(o=>{
 if(!o.isMesh)return;
 o.castShadow=o.receiveShadow=true;
 for(const mat of Array.isArray(o.material)?o.material:[o.material]){
  const name=mat.name.split('.')[0];
  mat.envMapIntensity=mat.clearcoat?1.32:mat.metalness>.35?1.05:.64;
  for(const slot of ['map','normalMap','roughnessMap','metalnessMap','emissiveMap'])filterTexture(mat[slot]);
  if(['Asphalt','Concrete','bay'].includes(name)&&mat.normalScale)mat.normalScale.setScalar(.55);
  if(graphics.has(name)){
   decal(mat);o.castShadow=false;
   if(!['bay','Road paint'].includes(name))o.receiveShadow=false;
  }
  if(name==='Asphalt')o.castShadow=false;
 }
 if(o.material.name==='Daylight'&&N.EV_Car.getObjectById(o.id)){
  o.material=o.material.clone();heads.add(o.material);
 }
});
const blank=decal(new T.MeshBasicMaterial({color:0x020608}));
const modes=['AC','DC'], idle=N.DC_LCD.material;
let mode='AC';
const sensorOrigin=new T.Vector3(), housingOffset=N.Car_Sensor.position.clone()
 .add(V(M.pole_pos_ac)).sub(V(M.car_sensor_ac));
function selectMode(next){
 mode=next;
 const ac=mode==='AC', pole=N.Diagnostic_Pole;
 pole.position.copy(V(ac?M.pole_pos_ac:M.pole_pos_dc));
 sensorOrigin.copy(V(ac?M.car_sensor_ac:M.car_sensor_dc));
 N.Car_Sensor.position.copy(sensorOrigin).sub(pole.position).add(housingOffset);
 pole.updateMatrixWorld(true);
 if(index>=1&&index<=3)preset(index,false,true);
 for(const key of modes){
  const selected=key===mode;
  N['Charger_'+key].visible=selected;
  $(key).classList.toggle('on',selected);
  $(key).setAttribute('aria-pressed',String(selected));
 }
 N.Sensor_AC_LED.visible=mode==='AC';
 N.Sensor_DC_Camera.visible=mode==='DC';
 $('reader').textContent=mode==='AC'?'LED Sensor':'Screen';
 $('alert').textContent=mode==='AC'?'ALERT: AC LED red fault detected while EV present → Diagnostic notification sent':'ALERT: DC charger screen blank while EV present → Diagnostic notification sent';
 $('subtitle').textContent=mode==='AC'?'MALAYSIA / 22 kW AC POST':'MALAYSIA / 60 kW DC PILLAR';
}
for(const key of modes)$(key).onclick=()=>selectMode(key);
const cone=new T.Mesh(new T.ConeGeometry(1,1,48,1,true),new T.MeshBasicMaterial({transparent:true,opacity:.23,side:T.DoubleSide,depthWrite:false}));
scene.add(cone);cone.visible=false;
const axis=new T.Vector3(0,0,1).normalize();
cone.quaternion.setFromUnitVectors(new T.Vector3(0,-1,0),axis);
function chargingDisplay(){
const display=document.createElement('canvas');
display.width=640;display.height=800;
const ctx=display.getContext('2d');
ctx.fillStyle='#081825';ctx.fillRect(0,0,640,800);
ctx.textAlign='center';ctx.font='bold 43px Arial';ctx.fillStyle='white';ctx.fillText('60 kW DC FAST CHARGER',320,98);
ctx.strokeStyle='#30f5c5';ctx.lineWidth=20;ctx.beginPath();ctx.arc(320,390,195,-Math.PI/2,Math.PI);ctx.stroke();
ctx.fillStyle='#30f5c5';ctx.font='bold 78px Arial';ctx.fillText('48.0',320,396);
ctx.font='bold 42px Arial';ctx.fillText('kW',320,464);ctx.fillText('CHARGING',320,691);
const liveMap=new T.CanvasTexture(display);liveMap.colorSpace=T.SRGBColorSpace;liveMap.flipY=false;
filterTexture(liveMap);
return decal(new T.MeshBasicMaterial({map:liveMap}));
}
const live=chargingDisplay();
let untouched=true,p=.85,playing=false,fault=false,lift=0,flight=null,index=0;
function resize(){camera.aspect=innerWidth/innerHeight;renderer.setSize(innerWidth,innerHeight);camera.updateProjectionMatrix()}
window.onresize=resize;resize();
function preset(i,instant=false,retain=false){
 index=i;const [eye,focus,lens]=i===0?PLAZAVIEW:M.viewsByMode[mode][i],to=V(eye),target=V(focus);
 const fov=360/Math.PI*Math.atan(18/lens/Math.min(1.58,camera.aspect));
 flight={from:camera.position.clone(),old:controls.target.clone(),to,target,fov,initial:camera.fov,t:instant?1:0};
 if(!retain){$('lift').value=i===2?100:0;cone.visible=i===3}
 [...$('views').children].forEach((b,j)=>b.classList.toggle('on',i===j));
}
controls.addEventListener('start',()=>flight=null);
['Overview','EVCase Mount','Exploded CAD','Car Sensor FOV','Charging View'].forEach((title,i)=>{
 const b=document.createElement('button');b.textContent=title;b.onclick=()=>preset(i);$('views').append(b)
});
selectMode('AC');
preset(0,true);
$('lift').oninput=()=>{if(index!==2){const v=$('lift').value;preset(2);$('lift').value=v}};
$('play').onclick=()=>{if(untouched||p>=1)p=0;untouched=false;playing=!playing};
$('replay').onclick=()=>{untouched=false;p=0;playing=true};
$('time').oninput=()=>{untouched=false;playing=false;p=$('time').value/1000};
$('fault').onclick=()=>fault=!fault;
$('cone').onclick=()=>cone.visible=!cone.visible;
const ease=x=>x*x*(3-2*x),clock=new T.Clock(),start=V(M.start),end=V(M.parked);
function tick(){
 const dt=Math.min(clock.getDelta(),.1);
 if(flight){
  const f=flight;f.t=Math.min(1,f.t+dt/.98);const a=ease(f.t);
  controls.target.lerpVectors(f.old,f.target,a);
  const startOrbit=new T.Spherical().setFromVector3(f.from.clone().sub(f.old));
  const finish=new T.Spherical().setFromVector3(f.to.clone().sub(f.target));
  const turn=finish.theta-startOrbit.theta;
  camera.position.setFromSphericalCoords(T.MathUtils.lerp(startOrbit.radius,finish.radius,a),T.MathUtils.lerp(startOrbit.phi,finish.phi,a),startOrbit.theta+a*Math.atan2(Math.sin(turn),Math.cos(turn))).add(controls.target);
  camera.fov=T.MathUtils.lerp(f.initial,f.fov,a);camera.updateProjectionMatrix();if(f.t===1)flight=null
 }
 if(playing){p=Math.min(1,p+dt*Number($('speed').value)/18);if(p===1)playing=false}
 const move=ease(T.MathUtils.clamp((p-.15)/.4,0,1)),present=p>=.55,active=p>=.7,drive=p>=.15&&!present;
 const travel=move*start.distanceTo(end),distance=4.5-travel;
 N.EV_Car.position.lerpVectors(start,end,move);
 for(const k of ['Wheel_FL','Wheel_FR','Wheel_RL','Wheel_RR'])N[k].rotation.x=-travel/M.radius;
 for(const key of modes){
  N[key+'_Cable_Docked'].visible=key===mode&&p<.625;
  N[key+'_Cable_Plugged'].visible=key===mode&&p>=.625;

 }
 N.DC_LCD.material=mode==='AC'?idle:fault?blank:active?live:idle;
 lift+=(Number($('lift').value)/100-lift)*(1-Math.exp(-9*dt));
 for(const [name,z] of Object.entries(M.lifts))N[name].position.y=z*lift;
 heads.forEach(m=>m.emissiveIntensity=drive?5:.16);
 const ac=mode==='AC',blink=Math.floor(clock.elapsedTime*4)%2===0;
 const hue=fault?(ac&&blink?0xff1300:0xff8700):active?(ac?0x1462ff:0x00caff):present?0x00edff:0x00ff55;
 const intensity=fault&&ac?(blink?3:.42):active&&!fault?1.9+1.15*Math.sin(clock.elapsedTime*4):1.4;
 for(const led of N[mode+'_LED_Strip'].children){
  led.material.color.set(hue);led.material.emissive.copy(led.material.color);
  led.material.emissiveIntensity=intensity;
 }
 cone.material.color.set(0x12ffa1).lerp(new T.Color(0x00aaff),move);
 const length=distance/axis.z;cone.scale.set(length*.29,length,length*.29);cone.position.copy(sensorOrigin).addScaledVector(axis,length/2);
 $('car').textContent=(present?'Present':drive?'Arriving':'Clear')+' ('+distance.toFixed(2)+' m)';
 $('screen').textContent=ac?(fault?'Red Blink (Fault)':active?'Blue (Charging)':present?'Cyan (Plug-in)':'Green (Ready)'):(fault?'Blank (Fault)':active?'Charging':present?'Plug-in':'Ready');
 $('power').textContent=(active&&!fault?(mode==='AC'?'11.0':'48.0'):'0.0')+' kW ('+mode+')';$('system').textContent=fault?'Fault':'Normal';
 $('alert').hidden=!(fault&&present);$('fault').textContent=fault?'Normal':'Simulate Fault';
 $('cone').textContent=(cone.visible?'Hide':'Show')+' sensor cone';
 $('phase').textContent=active?'04   Active AC Charging':present?'03   Parked & Plug-In':drive?'02   EV Driving In':'01   Bay Available';
 $('play').textContent=playing?'Pause':'Play';$('time').value=p*1000;$('stamp').textContent=Math.round(p*100)+'%';$('pct').textContent=$('lift').value+'%';
 controls.update();renderer.render(scene,camera);requestAnimationFrame(tick)
}
$('loading').remove();tick()
},err=>{$('loading').textContent=String(err)});
</script></body></html>"""
import ast
plaza_view=ast.literal_eval(next(l for l in (root/'scripts/plaza.py').read_text(encoding='utf-8-sig').splitlines() if l.startswith('plazaView=')).split('=',1)[1])
html=html.replace('PLAZAVIEW',json.dumps(plaza_view))
html=html.replace('MANIFEST',json.dumps(m)).replace('PAYLOAD',base64.b64encode(glb).decode())
HTMLParser().feed(html)
assert base64.b64decode(html.split("atob('")[1].split("'")[0],validate=True)==glb
ids=re.findall(r' id="(.*?)"',html)
js=html.split('<script type="module">')[1].split('</script>')[0]
assert len(ids)==len(set(ids)) and set(re.findall(r"\$\('([^']+)'\)",js))<=set(ids)
assert json.loads(html.split('type="importmap">')[1].split('</script>')[0])
stack=[]
for c in re.sub(r"""'[^']*'|"[^"]*" """.strip(),' ',js):
 if c in '([{':stack.append(c)
 elif c in ')]}':assert stack.pop()=='([{'[')]}'.index(c)]
assert not stack
# Check normal-flow alert spacing with the two requested CSS breakpoints.
from PIL import ImageFont
panel=html.split('<aside>')[1].split('</aside>')[0]
assert re.findall(r'id="(AC|DC|cone|fault|alert)"',panel)==['AC','DC','cone','fault','alert']
css=html.split('</style>')[0]
assert css.count('#alert')==1 and 'pointer-events:none' in css.split('#alert{')[1].split('}')[0]
font=ImageFont.truetype('C:/Windows/Fonts/segoeui.ttf',13)
messages=re.findall(r"'(ALERT: [^']+notification sent)'",js)
assert len(messages)==2
def wrapped(message):
 lines=['']
 for word in message.split():
  if font.getlength(lines[-1]+word)>190:lines.append('')
  lines[-1]+=word+' '
 return lines
lines=max(map(wrapped,messages),key=len)
assert font.getlength('LED Sensor')+ImageFont.truetype('C:/Windows/Fonts/segoeuib.ttf',13).getlength('Red Blink (Fault)')+5<212
for w,h,top,scale,pad in [(1280,720,90,1,9),(1024,768,66,.8,7)]:
 bottom=top+scale*(17+14+9+34+4+4*39+2*(10+18+2*pad+2))
 alert=bottom+12*scale
 end=alert+scale*(22+18*len(lines)+17)
 assert bottom<alert and end<h-140
 print(w,h,'alert gap',round(alert-bottom,1),'panel bottom',round(end,1))
dest=root/'ev_charger_demo.html'
dest.write_text(html,encoding='utf8')
assert dest.stat().st_size<=7500000
print('Verified',len(m['nodes']),'nodes,',len(doc['images']),'textures, 4 renders. GLB',len(glb),'HTML',dest.stat().st_size)
