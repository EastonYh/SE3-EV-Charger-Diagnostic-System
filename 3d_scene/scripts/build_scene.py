import bpy as B, json, subprocess, os
from pathlib import Path
from math import *
from mathutils import Vector
root=Path(__file__).resolve().parents[1]
os.chdir(root)
for d in ('dist','renders'):Path(d).mkdir(exist_ok=True)
subprocess.run([r'C:\Program Files\Python314\python.exe','scripts/textures.py'],check=True)
B.ops.wm.read_factory_settings(use_empty=True)
S=B.context.scene
S.render.engine='CYCLES'
S.cycles.samples=10
S.cycles.use_denoising=True
S.cycles.max_bounces=4
S.render.resolution_x=1280
S.render.resolution_y=720
S.render.resolution_percentage=100
B.context.preferences.filepaths.save_version=0
def mat(n,h,m=0,r=.4,e=0,tex=None):
 a=B.data.materials.new(n);a.use_nodes=True
 t=a.node_tree;p=t.nodes.get('Principled BSDF').inputs
 c=[(x/255)**2.2 for x in bytes.fromhex(h)]+[1]
 p['Base Color'].default_value=c;p['Metallic'].default_value=m;p['Roughness'].default_value=r
 if e:p['Emission Color'].default_value=c;p['Emission Strength'].default_value=e
 if tex:
  q=t.nodes.new('ShaderNodeTexImage');q.image=B.data.images.load(str(root/'textures'/tex))
  t.links.new(q.outputs[0],p['Base Color'])
  if n=='dc_lcd':t.links.new(q.outputs[0],p['Emission Color']);p['Emission Strength'].default_value=.6
 return a
black=mat('EPDM','191e25',0,.65);steel=mat('Satin','c1cfdb',.78,.26);dark=mat('Graphite','344353',.54)
white=mat('Porcelain','edf3f6',.22);teal=mat('Lagoon','00ad9c',.35);yellow=mat('Safety','ffbf0c')
red=mat('Stop','e72a23');glass=mat('Smoke','162738',.42,.13);gold=mat('Contacts','f6b843',.7)
led=mat('Status','00ffcc',0,.2,2);lamp=mat('Daylight','deffff',0,.2,4);tail=mat('Tail','ff1835',0,.2,2)
paint=mat('Arctic blue','539cc6',.25,.22)
coat=paint.node_tree.nodes.get('Principled BSDF').inputs
coat['Coat Weight'].default_value=1
coat['Coat Roughness'].default_value=.06
def surface(m,prefix,albedo=False,rough=True):
 t=m.node_tree;p=t.nodes.get('Principled BSDF').inputs
 def image(suffix):
  node=t.nodes.new('ShaderNodeTexImage')
  node.image=B.data.images.load(str(root/'textures'/(prefix+'_'+suffix+'.jpg')),check_existing=True)
  if suffix!='albedo':node.image.colorspace_settings.name='Non-Color'
  return node.outputs[0]
 if albedo:t.links.new(image('albedo'),p['Base Color'])
 if rough:
  sep=t.nodes.new('ShaderNodeSeparateColor')
  t.links.new(image('rough'),sep.inputs[0])
  t.links.new(sep.outputs[1],p['Roughness'])
  t.links.new(sep.outputs[2],p['Metallic'])
 normal=t.nodes.new('ShaderNodeNormalMap')
 t.links.new(image('normal'),normal.inputs['Color'])
 t.links.new(normal.outputs[0],p['Normal'])
 return m
def obj(n,p,g=None,data=None,m=None):
 o=B.data.objects.new(n,data);S.collection.objects.link(o);o.parent=g;o.location=p
 if m:data.materials.append(m)
 return o
O=(0,0,0)
def mesh(n,v,f,m,g=None,p=O,smooth=False):
 a=B.data.meshes.new(n);a.from_pydata(v,[],f);a.update()
 if smooth:
  for h in a.polygons:h.use_smooth=True
 return obj(n,p,g,a,m)
def box(n,p,d,m,b=0,g=None):
 x,y,z=[i/2 for i in d]
 v=[(i*x,j*y,k*z) for k in [-1,1] for i,j in [(-1,-1),(1,-1),(1,1),(-1,1)]]
 o=mesh(n,v,[(3,2,1,0),(4,5,6,7)]+[(i,(i+1)%4,(i+1)%4+4,i+4) for i in range(4)],m,g,p)
 if b:
  a=o.modifiers.new('Edge','BEVEL');a.width=b;a.segments=3;a.harden_normals=True
 return o
X=(1,0,0);Y=(0,1,0);Z=(0,0,1)
def cyl(n,p,r,l,m,axis=Z,g=None,N=24):
 v=[(r*cos(i*tau/N),r*sin(i*tau/N),z) for z in [-l/2,l/2] for i in range(N)]
 o=mesh(n,v,[tuple(reversed(range(N))),tuple(range(N,2*N))]+[(i,(i+1)%N,(i+1)%N+N,i+N) for i in range(N)],m,g,p)
 for h in list(o.data.polygons)[2:]:h.use_smooth=True
 o.rotation_euler=Vector(axis).to_track_quat('Z','Y').to_euler()
 return o
def line(n,pts,r,m,g=None,res=5):
 a=B.data.curves.new(n,'CURVE');a.dimensions='3D';a.resolution_u=res;a.bevel_depth=r;a.bevel_resolution=2;a.use_fill_caps=True
 s=a.splines.new('BEZIER');s.bezier_points.add(len(pts)-1)
 for h,p in zip(s.bezier_points,pts):h.co=p;h.handle_left_type=h.handle_right_type='AUTO'
 return obj(n,O,g,a,m)
def panel(n,p,w,h,g=None,rot=0,tile=1):
 # Move graphic vertices along their local normal without moving the object pivots.
 y=-{'ac_mark':.0038,'ac_tap':.0038,'plate':.002,'sign':.002,'tariff':.0015}.get(n,0)
 o=mesh(n,[(-w/2,y,-h/2),(w/2,y,-h/2),(w/2,y,h/2),(-w/2,y,h/2)],[(0,1,2,3)],mat(n,'ffffff',tex=n+'.png') if n!='road' else mat('Asphalt','444444'),g,p)
 uv=o.data.uv_layers.new()
 for l,c in zip(uv.data,[(0,0),(tile,0),(tile,tile),(0,tile)]):l.uv=c
 o.rotation_euler.x=rot
 return o
ground=panel('road',(0,-4,0),160,160,None,-pi/2,44)
surface(ground.data.materials[0],'road',True)
panel('bay',(0,-3.35,.004),2.5,5.2,None,-pi/2)
box('Kerb',(0,-.49,.08),(4,.25,.16),mat('Concrete','a4a7ac'),.023)
box('Stopper',(0,-1.37,.055),(1.8,.18,.11),black,.035)
for i in range(-3,4):box('Reflector',(i*.25,-1.37,.057),(.132,.183,.112),yellow,.031)
for s in [-1,1]:
 x=.42*s
 cyl('Foot',(x,0,.025),.117,.05,dark)
 cyl('Guard',(x,0,.46),.071,.86,yellow)
 for z in [.55,.74]:cyl('Stripe',(x,0,z),.072,.09,black)
 cyl('Cap',(x,0,.9),.072,.022,dark)
 x=s*1.88
 for y in [.98,-5.42]:
  box('Column',(x,y,1.62),(.15,.15,3.24),dark,.012)
  box('Shoe',(x,y,.15),(.24,.24,.3),steel,.014)
  box('Marker',(x,y,.86),(.154,.154,.15),teal)
 for z,w,h,m in [(3.23,.17,.19,dark),(3.13,.08,.018,lamp)]:
  box('Rail',(x,-2.45,z),(w,6.95,h),m,.006).rotation_euler.x=.035
for z,w,h,m in [(3.42,4.46,.19,dark),(3.49,4.5,.04,teal),(3.53,4.53,.048,white)]:
 box('Canopy',(0,-2.45,z),(w,7,h),m,.012).rotation_euler.x=.035
for y in [0,-2.5,-5]:
 box('Rafter',(0,y,3.27+.035*(y+2.45)),(3.65,.12,.11),dark,.01)
 box('Recess',(0,y,3.21+.035*(y+2.45)),(3.3,.067,.013),lamp)
for x in [-1,1]:cyl('Drop',(x,-5.77,2.99),.013,.43,steel)
for x in [-1,1]:cyl('Drop',(x,.65,3.146),.013,.47,steel)
box('Header',(0,.65,2.78),(2.87,.09,.36),teal,.025)
panel('sign',(0,.697,2.78),2.8,.327).rotation_euler.z=pi
box('Directory',(0,-5.77,2.72),(2.87,.09,.36),teal,.025)
panel('sign',(0,-5.817,2.72),2.8,.327)
panel('sign',(0,-5.723,2.72),2.8,.327).rotation_euler.z=pi
box('Concrete apron',(0,0,-.019),(2.4,.74,.046),B.data.materials['Concrete'],.013)
park=[0,-3.23,0];start=[0,-6.88,0]
chargers={}
for mode in ('AC','DC'):
 dc=mode=='DC'
 g=chargers[mode]=obj('Charger_'+mode,O)
 strip=obj(mode+'_LED_Strip',O,g)
 light=led.copy();light.name=mode+'_Status'
 if dc:
  box('DC_Foot',(0,0,.019),(.48,.34,.038),steel,.01,g)
  box('DC_Pillar',(0,0,.799),(.42,.28,1.522),dark,.026,g)
  box('DC_Face',(0,-.14,.808),(.366,.024,1.425),white,.012,g)
  box('DC_Inlay',(0,-.154,1.16),(.311,.010,.635),glass,.005,g)
  box('DC_Accent',(0,-.152,.218),(.361,.009,.143),teal,.004,g)
  panel('brand',(0,-.163,1.419),.23,.057,g)
  panel('dc_lcd',(0,-.163,1.19),.252,.315,g).name='DC_LCD'
  panel('rfid',(0,-.163,.94),.18,.064,g)
  for x in [-.19,.19]:box('LED',(x,-.14,1.125),(.013,.013,.664),light,.006,strip)
  for y,r,m in [(-.16,.044,yellow),(-.184,.028,red)]:cyl('E stop',(.099,y,.742),r,.024,m,Y,g)
  for j in range(9):box('Vent',(.21,0,.31+j*.022),(.005,.175,.009),black,.002,g)
  for x in [-.222,.222]:
   for y in [-.14,.14]:cyl('Anchor',(x,y,.046),.012,.016,dark,Z,g,6)
 else:
  cyl('AC_Flange',(0,0,.016),.11,.032,steel,Z,g,48)
  cyl('AC_Post',(0,0,.74),.042,1.48,dark,Z,g,48)
  cyl('Cap',(0,0,1.485),.044,.01,steel,Z,g)
  for j in range(6):cyl('Anchor',(.085*cos(j*pi/3),.085*sin(j*pi/3),.04),.011,.016,dark,Z,g,6)
  for z in [.965,1.295]:box('Cradle',(0,-.041,z),(.068,.029,.049),steel,.006,g)
  box('AC_Head',(0,-.112,1.13),(.3,.14,.50),white,.032,g)
  graphite=mat('Graphite inset','222b35',.12,.57)
  box('AC_Face',(0,-.181,1.151),(.251,.012,.395),graphite,.006,g)
  panel('ac_mark',(0,-.1872,1.195),.109,.036,g)
  panel('ac_tap',(0,-.1872,1.065),.099,.074,g)
  blue=(.006,.23,1,1)
  shader=light.node_tree.nodes.get('Principled BSDF').inputs
  for prop in ('Base Color','Emission Color'):shader[prop].default_value=blue
  shader['Emission Strength'].default_value=3
  box('LED',(0,-.189,1.298),(.236,.006,.012),light,.003,strip)
  for x in [.066,.082,.098]:cyl('Indicator',(x,-.189,1.269),.0045,.005,light,Y,strip)
 # Cable outlet and holster
 sy,sz=(-.163,.637) if dc else (-.188,.93)
 hx,hy,hz=(-.255,0,1.045) if dc else (-.189,-.113,1.081)
 box('CCS2 cradle' if dc else 'Type 2 cradle',(hx+.027,hy,hz),(.054,.104,.135),dark,.01,g)
 cyl('Socket',(0,sy,sz),.055 if dc else .042,.028,black,Y,g)
 for plugged in (False,True):
  c=obj(mode+('_Cable_Plugged' if plugged else '_Cable_Docked'),O,g)
  for t,r,m in [(.023,.034,steel),(.043,.036,black),(.063,.032,teal),(.083,.026,black)]:
   cyl('Gland',(0,sy-t,sz),r,.021,m,Y,c)
  x,y,z,sign=(.957,-1.476,.783,1) if plugged else (hx,hy,hz,-1)
  for j,m in enumerate([black,steel,dark if dc else white,teal,black]):
   cyl('Coupling',(x+sign*(.014+.028*j),y,z),(.051 if dc else .039)*(1 if j<4 else .78),.028,m,X,c)
  if dc:box('CCS2 lower',(x+sign*.051,y,z-.045),(.094,.068,.06),black,.017,c)
  if plugged:
   pts=[(0,sy-.092,sz),(0,-.411,sz-.06),(.282,-.65,.261),(.964,-.837,.251),(1.234,-1.236,.483),(1.172,y,.751),(1.095,y,z)]
  else:
   pts=[(0,sy-.092,sz),(-.066,-.328,.471),(-.236,-.3,.246)]+[(-.281-.003*i,-.16-.135*cos(i*pi/4),.501+.277*sin(i*pi/4)) for i in range(17)]+[(-.391,-.25,hz-.085),(-.449,hy-.043,hz), (hx-.138,hy,hz)]
  if plugged:
   assert abs(x-.957)<1e-8 and abs(park[1]+1.754-y)<1e-8 and z==.783
   assert abs(pts[-1][0]-x-.138)<1e-8
  line('CCS2' if dc else 'Type 2',pts,.022 if dc else .015,black,c,5)

pole_pos_ac=[.120,.080,0]
pole_pos_dc=[.195,.185,0]
positions={'AC':pole_pos_ac,'DC':pole_pos_dc}
pole=obj('Diagnostic_Pole',pole_pos_ac)
matte=mat('Carbon satin','29323c',.24,.56)
# Offset plinth clears both OEM base flanges. The elevated shoe carries the mast.
box('Pole_Base',(0,.11,.008),(.12,.12,.016),matte,.004,pole)
for x in [-.044,.044]:
 for y in [.066,.154]:
  cyl('Washer',(x,y,.017),.01,.002,black,Z,pole)
  cyl('Pole anchor',(x,y,.022),.007,.008,steel,Z,pole,6)
box('Pedestal block',(0,.105,.048),(.056,.078,.064),matte,.004,pole)
box('Raised shoe',(0,.059,.092),(.05,.164,.024),matte,.004,pole)
cyl('Mast',(0,0,.712),.019,1.216,matte,Z,pole,48)
cyl('Boot',(0,0,.114),.024,.02,matte,Z,pole)
cyl('End cap',(0,0,1.323),.02,.006,matte,Z,pole)
cl=obj('Pole_Collar',O,pole)
for z in [.42,.512,.61]:
 cyl('Collar',(0,0,z),.025,.021,matte,Z,cl)
 for h in [-.011,.011]:cyl('Liner',(0,0,z+h),.023,.002,black,Z,cl)
box('Backplate',(0,.027,.56),(.166,.01,.158),matte,.003,cl)
box('Shelf',(0,.081,.482),(.146,.106,.008),matte,.003,cl)
for x in [-.077,.077]:
 for z in [.505,.605]:cyl('M4',(x,.035,z),.004,.006,steel,Y,cl,6)
case=obj('EVCase_Assembly',(0,.083,.486),cl);case.rotation_euler.z=pi
parts={}
for n,h in zip(['Body','Lid','Seal','Carrier','PCB'],['485563','1b2c43','ff4926','dee3ea','006144']):
 B.ops.wm.stl_import(filepath=str(root/'assets/cad'/(n+'.stl')),global_scale=.001)
 o=B.context.object;B.ops.object.transform_apply(location=False,rotation=False,scale=True);o.name='EVCase_'+n;o.parent=case;o.data.materials.append(mat(n,h));parts[n]=o
for s in [-1,1]:
 for x,y in [(i,48*s) for i in [-60,-32,0,32,60]]+[(71*s,i) for i in [-30,0,30]]:
  cyl('M2',(x*.001,y*.001,.148),.002,.002,steel,Z,parts['Lid'],16)
  cyl('Socket',(x*.001,y*.001,.14905),.001,.00012,black,Z,parts['Lid'],6)
pcb=parts['PCB']
for x,z,w in [(-.016,.081,.031),(.024,.052,.018),(.02,.108,.022),(-.02,.032,.014)]:
 for j in [-1,1]:
  for i in range(9):box('Land',(x+j*w*.54,-.02155,z+(i-4)*w/10),(.002,.0001,.001),gold,0,pcb)
 box('IC',(x,-.018,z),(w,.004,w),black,.0006,pcb)
 for s in [-1,1]:
  for i in range(9):box('SMD',(x+s*w*.54,-.019,z+(i-4)*w/10),(.003,.0018,.001),steel,0,pcb)
for i in range(16):cyl('Pad',((i-8)*.004,-.02156,.122),.00124,.00013,gold,Y,pcb,10)
for i in range(16):cyl('GPIO',((i-8)*.004,-.016,.122),.0007,.009,gold,Y,pcb,6)
car_sensor_ac=[.194,-.18,.42]
car_sensor_dc=[.269,-.18,.42]
sensors={'AC':car_sensor_ac,'DC':car_sensor_dc}
sensor=car_sensor_ac
def rod(a,b,r,parent):
 a,b=Vector(a),Vector(b)
 return cyl('Link',(a+b)/2,r,(b-a).length,matte,b-a,parent,24)
rod((0,0,.42),(.074,0,.42),.008,cl)
cyl('Lower boss',(.074,0,.42),.011,.018,matte,Z,cl)
carPod=box('Car_Sensor',(.074,-.238,.42),(.055,.036,.031),matte,.006,cl)
for x in [-.013,.013]:
 for y,r,m in [(-.019,.01,dark),(-.021,.007,glass)]:cyl('ToF',(x,y,0),r,.002,m,Y,carPod)
cyl('Gland',(-.085,.083,.595),.008,.012,black,X,cl)
line('Braid',[(-.087,.083,.595),(-.108,.083,.594),(-.11,.033,.589),(-.075,.01,.576),(-.018,.008,.575)],.004,black,cl)
for i in range(7):cyl('Strain relief',(-.091-i*.002,.083,.595),.005,.001,dark,X,cl,12)
pods={}
targets={'AC':[.116,-.192,1.298],'DC':[0,-.163,1.19]}
centers={'AC':[.15,-.228,1.298],'DC':[.186,-.197,1.19]}
armMetrics={}
def set_mode(mode):
 pole.location=positions[mode]
 carPod.location.y=sensors[mode][1]-positions[mode][1]+.022
 B.context.view_layer.update()
for mode in chargers:
 dc=mode=='DC'
 pod=pods[mode]=obj('Sensor_DC_Camera' if dc else 'Sensor_AC_LED',O,pole)
 base=Vector(positions[mode])
 pos=Vector(centers[mode])-base
 axis=(Vector(targets[mode])-Vector(centers[mode])).normalized()
 radius=.0065 if dc else .006
 cyl('Sleeve',(0,0,pos.z),.024,.032,matte,Z,pod)
 for h in [-.014,.014]:cyl('Ferrule',(0,0,pos.z+h),.0245,.002,dark,Z,pod)
 side=.231 if dc else .171
 elbow=Vector((side-base.x,0,pos.z))
 corner=Vector((elbow.x,(-.183 if dc else -.201)-base.y,pos.z))
 path=[Vector((0,0,pos.z)),elbow,corner,pos]
 for a,b in zip(path,path[1:]):rod(a,b,radius,pod)
 for v in [elbow,corner]:cyl('Knuckle',v,radius+.001,.015,matte,Z,pod)
 box('Reinforced root',(elbow.x/2,-.005,pos.z),(elbow.x+.012,.024,.02),matte,.004,pod)
 # Each sensor kit carries a lower brace cut for its own mast setback.
 lower=base.y+.18-.022
 rod((.074,0,.42),(.074,-lower,.42),.008,pod)
 rod((.042,-.003,.42),(.074,-.055,.42),.005,pod)
 armMetrics[mode]=dict(diameter=2*radius,sideX=side,sideGap=round(side-radius-(.21 if dc else .15),6),
  parallel=round(elbow.y-corner.y,6),bend=round((corner-pos).length,6),
  centerline=round(sum((b-a).length for a,b in zip(path,path[1:])),6),lowerCenterline=round(.074+lower,6))
 housing=box('Mini optics',pos,(.032,.024,.027) if dc else (.028,.018,.024),matte,.004,pod)
 housing.rotation_euler.z=atan2(axis.y,axis.x)
 depth=.016 if dc else .014
 for t,r,m in [(.001,.008,dark),(.003,.006,glass),(.004,.003,teal)]:
  cyl('Lens',pos+axis*(depth+t),r if dc else r*.73,.002,m,axis,pod)
car=obj('EV_Car',park)
def loft(n,rows,m):
 k=len(rows[0]);v=sum(rows,[])
 f=[(i,i+k,i+k+1-(k if i%k==k-1 else 0),i+1-(k if i%k==k-1 else 0)) for i in range(len(v)-k)]
 # cross section runs left to right along bottom, then over roof
 f.extend([tuple(range(k)),tuple(reversed(range(len(v)-k,len(v))))])
 return mesh(n,v,f,m,car,smooth=True)
rows=[]
for y,w,h in [(-2.19,.68,.86),(-2.16,.788,.945),(-2.05,.886,.986),(-1.89,.916,1.005),(-1.77,.925,1.013)]+[(c-.38*cos(i*pi/20),.93,1.02 if c<0 else .986-.038*i/20) for c in [-1.36,1.36] for i in range(21)]+[(1.84,.893,.89),(2.04,.84,.83),(2.15,.76,.78),(2.19,.68,.729)]:
 d=abs(abs(y)-1.36);b=.33+sqrt(max(0,.38**2-d*d)) if d<=.38001 else .17
 side=[(.72,b),(.965,b),(1,b+.024),(.999,b+.105),(.98,h-.169),(.996,h-.11),(.98,h-.052),(.89,h-.014),(.63,h+.012)]
 rows.append([(s*w*x,y,z) for s in [-1,1] for x,z in (side if s==1 else side[::-1])])
loft('Coachwork',rows,paint)
box('Undertray',(0,0,.325),(1.26,4.04,.31),black,.09,car)
roof=[(-2.046,.762,.954,1),(-1.94,.832,.949,1.185),(-1.61,.863,.947,1.473),(-1.42,.864,.946,1.55),(-1.17,.867,.934,1.58),(-.42,.873,.924,1.595),(.213,.879,.918,1.564),(.415,.877,.909,1.516),(.98,.861,.889,1.083),(1.098,.83,.884,.968)]
rows=[]
for y,w,b,h in roof:
 side=[(.98,b),(1,b+.025),(.885,h-.04),(.83,h-.012),(.67,h)]
 rows.append([(s*w*x,y,z) for s in [-1,1] for x,z in (side if s==1 else side[::-1])])
loft('Panoramic',rows,glass)
# Crown the lip across the hatch and taper its trailing edge.
lip=[]
for y,w,h,t in [(-1.732,.65,1.494,.008),(-1.714,.704,1.501,.016),(-1.65,.748,1.511,.038),(-1.61,.755,1.519,.058),(-1.51,.761,1.539,.052),(-1.408,.75,1.551,.032),(-1.36,.72,1.553,.022)]:
 side=[(.67,h-t),(.94,h-t-.026),(1,h-.033-t*.5),(.956,h-.024),(.78,h-.006),(.52,h)]
 lip.append([(s*w*x,y,z) for s in [-1,1] for x,z in (side if s==1 else side[::-1])])
loft('Spoiler',lip,paint)
# Use the glass shoulder stations as the rail centerline.
shoulder=[(.885*w,y,h-.04) for y,w,b,h in roof]
for s in [-1,1]:
 def trim(n,pts,r,m):line(n,[(x*s,y,z) for x,y,z in pts],r,m,car,3)
 trim('Cant rail',[(.754,-2,.999),*shoulder[1:8],(.777,.45,1.443)],.024,paint)
 trim('Brightwork',[(w,y,b+.052) for y,w,b,h in roof],.009,steel)
 trim('Pillar',[(.864,-1.61,.978),(.818,-1.49,1.25),shoulder[3]],.032,black)
 trim('Pillar',[(.873,-.42,.971),shoulder[5]],.029,black)
 trim('Pillar',[(.832,1.038,.967),(.773,.98,1.032),(.779,.70,1.247),(.778,.46,1.431),(.777,.424,1.462)],.023,black)
 for y in [-.43,.875,-1.59]:
  trim('Door cut',[(.875,y,.962),(.927,y,.88),(.915,y,.769),(.927,y if y>-.6 else -.96,.282)],.003,dark)
 for y in [-.836,.28]:box('Handle',(.927*s,y,.848),(.021,.183,.033),dark,.01,car)
 box('Sill',(.906*s,0,.234),(.079,1.98,.12),dark,.028,car)
 trim('Blade',[(.949,-.966,.246),(.95,.725,.257),(.947,.966,.31)],.009,steel)
 trim('Mirror stem',[(.858,.72,1.02),(.987,.687,1.089)],.027,black)
 box('Mirror',(s*.997,.68,1.105),(.192,.153,.106),paint,.052,car)
 box('Reflect',(s*.997,.608,1.105),(.15,.016,.077),steel,.008,car)
 trim('Hood crease',[(.57,1.066,1.001),(.635,1.646,.962),(.658,2.064,.818)],.007,paint)
 for y in [-1.36,1.36]:
  trim('Arch',[(.92,y-.38,.211)]+[(.923,y-.38*cos(i*pi/18),.33+.38*sin(i*pi/18)) for i in range(19)]+[(.917,y+.38,.211)],.029,black)
  wheel=obj('Wheel_'+('F' if y>0 else 'R')+('L' if s<0 else 'R'),(.807*s,y,.33),car)
  for x,r,l,m in [(0,.33,.215,black),(.107,.264,.012,dark),(.112,.244,.012,steel),(.119,.227,.01,black),(.127,.183,.01,dark),(.134,.15,.01,steel),(.15,.057,.024,dark),(.166,.031,.008,steel)]:
   cyl('Alloy',(s*x,0,0),r,l,m,X,wheel,48)
  box('Caliper',(.144*s,-.151,0),(.02,.05,.127),red,.009,wheel)
  for i in range(5):
   a=tau*i/5
   for j in [-1,1]:
    box('Spoke',(s*.155,.135*sin(a+j*.13),.135*cos(a+j*.13)),(.026,.035,.203),steel,.008,wheel).rotation_euler.x=-a-j*.29
   cyl('Lug',(s*.166,.044*sin(a),.044*cos(a)),.007,.01,steel,X,wheel,8)
 y=s*2.16
 box('Valance',(0,y*.972,.318),(1.635,.187,.186),dark,.081,car)
 box('Diffuser',(0,y*.994,.288),(1.396,.078,.05),steel,.023,car)
 box('Plate frame',(0,s*2.192,.478),(.524,.024,.138),black,.012,car)
 panel('plate',(0,s*2.206,.478),.5,.119,car,pi*0).rotation_euler.z=pi if s>0 else 0
 for r,m in [(.044,glass),(.012,lamp if s>0 else tail)]:
  line('Lightbar',[(x,s*(2.2-.15*(abs(x)/.83)**6)+(.03*s if r<.02 else 0),(.65 if s>0 else .763)+.045*abs(x)) for x in [-.83,-.708,-.45,0,.45,.708,.83]],r,m,car)
 for x in [-.751,.751]:
  box('Intake',(x,y*.976,.45),(.132,.1,.222),black,.044,car)
  box('DRL',(x,y*.999,.45),(.027,.024,.175),lamp if s>0 else tail,.009,car)
for x,r,m in [(.921,.089,black),(.935,.072,steel),(.947,.061,glass)]:cyl('Port',(x,1.754,.783),r,.02,m,X,car)
lift={'Carrier':.161,'PCB':.313,'Seal':.356,'Lid':.402}
views=[([3.23,-3.69,1.84],[.08,-1.12,1.025],36),([1.76,.576,1.125],[.119,.076,.762],19),([1.078,1.293,1.189],[.159,.376,.755],38),([2.24,-1.18,.91],[.276,-.65,.514],42),([5.1,-1.82,1.75],[.08,-2.42,.73],31)]
views[1]=([1.32,.411,1.89],[.102,.015,.75],18)
views[2]=([.799,1.125,1.092],[.12,.163,.762],36)
views[3]=([2.24,-1.18,.91],[.194,-.65,.514],42)
viewsByMode={'AC':views,'DC':[views[0],([1.473,.547,2.025],[.166,.048,.774],18),([.874,1.23,1.092],[.195,.268,.762],36),([2.315,-1.18,.91],[.269,-.65,.514],42),views[4]]}
renders=['01_front_discreet_ac','02_rear_ac_led_sensor','03_rear_dc_camera','04_evcase_exploded']
nodes=['EV_Car','Wheel_FL','Wheel_FR','Wheel_RL','Wheel_RR','EVCase_Assembly','Diagnostic_Pole','Pole_Collar','Car_Sensor']+[o.name for o in parts.values()]
for mode in chargers:
 nodes+=['Charger_'+mode]+[mode+'_'+k for k in ('LED_Strip','Cable_Docked','Cable_Plugged')]
nodes+=['Sensor_AC_LED','Sensor_DC_Camera','DC_LCD']
# Conservative minimum separation across all pairs of world-space bounding boxes.
B.context.view_layer.update()
deps=B.context.evaluated_depsgraph_get()
def bounds(group,skip=None,sweep=False):
 for child in group.children_recursive:
  if child.parent==skip:continue
  if child.type not in ('CURVE','MESH'):continue
  o=child.evaluated_get(deps)
  if child.type=='CURVE':
   me=o.to_mesh()
   points=[o.matrix_world @ v.co for v in me.vertices]
   if group==pole:
    yield [(min(a),max(a)) for a in zip(*points)]
    o.to_mesh_clear()
    continue
   for f in me.polygons:
    yield [(min(a),max(a)) for a in zip(*(points[i] for i in f.vertices))]
   o.to_mesh_clear()
   continue
  corners=[o.matrix_world @ Vector(v) for v in o.bound_box]
  if sweep:
   # Union of the start/end AABBs encloses every intermediate vertical translation.
   ancestor=child
   while ancestor and ancestor.parent!=case:ancestor=ancestor.parent
   if ancestor:
    dz=lift.get(ancestor.name.removeprefix('EVCase_'),0)
    corners += [v+Vector((0,0,dz)) for v in corners]
  yield [(min(a),max(a)) for a in zip(*corners)]
def gap(mode,g):
 set_mode(mode)
 sensor=sensors[mode]
 assert (carPod.matrix_world @ Vector((0,-.022,0))-Vector(sensor)).length<1e-6
 hardware=list(bounds(pole,pods['AC' if mode=='DC' else 'DC'],True))
 cad=list(bounds(case,sweep=True))
 cadGap=100
 minimum=100
 for u in bounds(g):
  # Keep the bumper-height center ray unobstructed to the parked car.
  if u[1][0]<sensor[1] and u[1][1]>-1.03:
   assert not (u[0][0]<=sensor[0]<=u[0][1] and u[2][0]<=sensor[2]<=u[2][1])
  for j,v in enumerate(hardware+cad):
   distance=sqrt(sum(max(0,a-d,c-b)**2 for (a,b),(c,d) in zip(u,v)))
   if distance<minimum:minimum=distance
   if j>=len(hardware) and distance<cadGap:cadGap=distance
 armMetrics[mode]['sweptCadGap']=round(cadGap,6)
 # The flange radius bounds the polygonal AC foot. The DC foot is rectangular.
 px,py,_=positions[mode]
 armMetrics[mode]['basePlateGap']=round(hypot(px-.06,py+.05)-.11 if mode=='AC' else py+.05-.17,6)
 armMetrics[mode]['mastGap']=round(hypot(px,py)-.042-.019 if mode=='AC' else py-.14-.019,6)
 assert minimum>.012 and cadGap>.04
 return minimum
clearances={mode:round(gap(mode,g),6) for mode,g in chargers.items()}
# Centerline distances measured from the exposed optical lens to the target.
opticalRange={k:round((Vector(centers[k])-Vector(t)).length-(.019 if k=='AC' else .021),6) for k,t in targets.items()}
assert .025<=opticalRange['AC']<=.035
print('Minimum separation bounds',clearances,'Lens ranges',opticalRange)
print('Arm geometry',armMetrics)
assert min(clearances.values())>0
set_mode('AC')
data=dict(axes='Blender XYZ metres; Three.js = X,Z,-Y',parked=park,start=start,sensor=sensor,radius=.33,wheelbase=2.72,carLWH=[4.4,1.86,1.6],bayWL=[2.5,5.2],pole=pole_pos_ac,pole_pos_ac=pole_pos_ac,pole_pos_dc=pole_pos_dc,car_sensor_ac=car_sensor_ac,car_sensor_dc=car_sensor_dc,armMetrics=armMetrics,viewsByMode=viewsByMode,baseOffset=[0,.11,0],poleDiameter=.038,poleHeight=1.32,poleCappedHeight=1.326,acPostHeight=1.48,acCappedHeight=1.49,poleBase=[.12,.12],caseOrigin=[.12,.163,.486],caseCenter=[.12,.163,.5595],caseOrigins=dict(AC=[.12,.163,.486],DC=[.195,.268,.486]),port=[.957,-1.476,.783],podCenters=centers,opticalTargets=targets,lensRange=opticalRange,bollardX=[-.42,.42],chargerOrigin=[0,0,0],acPostDiameter=.084,acHeadCenter=[0,-.112,1.13],acHeadWDH=[.30,.14,.50],dcWDH=[.42,.28,1.56],outlets={'AC':[0,-.188,.93],'DC':[0,-.163,.637]},minSeparation=clearances,stopGap=.08,lifts={'EVCase_'+k:v for k,v in lift.items()},views=views,nodes=nodes,renders=renders)
exec(compile(Path('scripts/plaza.py').read_text(encoding='utf-8-sig'),'plaza.py','exec'))
Path('dist/scene_manifest.json').write_text(json.dumps(data,indent=2))
B.ops.file.pack_all()
B.ops.export_scene.gltf(filepath=str(root/'dist/ev_station_scene.glb'),export_format='GLB',export_apply=True,export_materials='EXPORT',export_yup=True)
# Reuse byte-identical payloads without modifying accessor indices, geometry or image encoding.
def pack_shared_buffers(path):
 import struct
 raw=path.read_bytes()
 n=struct.unpack_from('<I',raw,12)[0]
 # Preserve Blender's native BIN type (0x004E4942). A trailing space is invalid.
 native_size,bin_type=struct.unpack_from('<II',raw,20+n)
 if bin_type!=0x004E4942 or native_size!=len(raw)-n-28:
  raise ValueError('Unexpected native GLB BIN header')
 doc=json.loads(raw[20:20+n]);source=raw[n+28:]
 payload=bytearray();offsets={}
 for view in doc['bufferViews']:
  i=view.get('byteOffset',0);chunk=source[i:i+view['byteLength']]
  if chunk not in offsets:
   offsets[chunk]=len(payload)
   payload.extend(chunk);payload.extend(bytes(-len(payload)%4))
  view['byteOffset']=offsets[chunk]
  assert payload[view['byteOffset']:view['byteOffset']+len(chunk)]==chunk
 doc['buffers'][0]['byteLength']=len(payload)
 head=json.dumps(doc,separators=(',',':')).encode()
 head+=b' '*(-len(head)%4)
 result=struct.pack('<4sIII4s',b'glTF',2,28+len(head)+len(payload),len(head),b'JSON')+head+struct.pack('<II',len(payload),bin_type)+payload
 path.write_bytes(result)
 print('GLB shared buffers',len(raw),len(result))
pack_shared_buffers(Path('dist/ev_station_scene.glb'))
S.world=B.data.worlds.new('Sky');S.world.use_nodes=True
world=S.world.node_tree
sky=world.nodes.new('ShaderNodeTexSky');sky.sky_type='NISHITA'
sky.sun_elevation=radians(29);sky.sun_rotation=radians(132);sky.sun_disc=False
sky.air_density=1.3;sky.dust_density=1.1
bg=world.nodes['Background'];bg.inputs[1].default_value=.18
world.links.new(sky.outputs[0],bg.inputs[0])
sun=B.data.lights.new('Afternoon','SUN');sun.energy=6.25;sun.angle=.025;sun.color=(1,.806,.586)
obj('Afternoon',(0,0,8),None,sun).rotation_euler=Vector((-7,4,-4.25)).to_track_quat('-Z','Y').to_euler()
def aim(o,p):o.rotation_euler=(Vector(p)-o.location).to_track_quat('-Z','Y').to_euler()
for p,power,size in [((4,-2,5),320,4),((-4,2,5),560,4),((1,-6,2.9),145,3),((1,.6,1.9),16,1)]:
 a=B.data.lights.new('Softbox','AREA');a.energy=power;a.shape='DISK';a.size=size
 aim(obj('Softbox',p,None,a),(0,0,1) if size==1 else (0,-2,0))
cam=obj('Camera',O,None,B.data.cameras.new('Lens'));S.camera=cam;cam.data.clip_start=.005
for i,n in enumerate(renders):
 mode='DC' if i==2 else 'AC'
 set_mode(mode)
 for key,pod in pods.items():
  for o in pod.children_recursive:
   o.hide_render=key!=mode;o.hide_set(key!=mode)
 for key,g in chargers.items():
  for o in g.children_recursive:
   hidden=key!=mode or 'Docked' in o.name or 'Docked' in o.parent.name
   o.hide_render=hidden;o.hide_set(hidden)
 p,t,l=plazaView if i==0 else viewsByMode[mode][[0,1,1,2][i]];cam.location=p;aim(cam,t);cam.data.lens=l
 for k,z in lift.items():parts[k].location.z=z if i==3 else 0
 S.render.filepath=str(root/f'renders/{n}.png')
 if i==0:B.ops.wm.save_as_mainfile(filepath=str(root/'dist/ev_station_scene.blend'))
 B.ops.render.render(write_still=True)
