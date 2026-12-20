"""Executed in build_scene's Blender context before packing/export."""
import random
random.seed(76)
plazaView=([10.5,-7.98,3.51],[0,-1.52,1.74],32)
plaza=obj('Sentral_Plaza',O)
concrete=B.data.materials['Concrete']
surface(concrete,'concrete',True)
surface(B.data.materials['bay'],'road')
for m,prefix in [(steel,'brushed'),(black,'rubber'),(dark,'powder'),(matte,'powder')]+[(B.data.materials[n],'polymer') for n in ('Body','Lid','Carrier','PCB','Seal')]:
 surface(m,prefix)
timber=surface(mat('Teak','bb8153',0,.54),'wood',True,False)
stone=mat('Limestone','d8c5aa',0,.72)
pane=mat('Solar glass','2b515f',.57,.16)
warm=mat('Cove','ffce87',.05,.28,1.6)
soil=mat('Mulch','432f22',0,.94)
leaf=mat('Areca','FFFFFF',0,.52,tex='leaf.jpg')
bark=mat('Trunk','887751',0,.81)
ink=mat('Trim','183239',.4,.35)
silver=mat('Champagne silver','abb7c2',.54,.24)
cache={}
def block(name,p,d,m,b=0,parent=plaza):
 key=(name,d,m,b)
 if key in cache:
  src=cache[key]
  o=src.copy();o.data=src.data;S.collection.objects.link(o);o.location=p;o.parent=parent
  return o
 o=box(name,p,d,m,b,parent)
 cache[key]=o
 return o
# Surface layers, kerbs and pedestrian paving.
# Continuous single faces for paint avoid buried box bottoms and overlapping tips.
mark=mat('Road paint','eef2ed',0,.72)
def marking(name,x,y,w,d):
 return mesh(name,[(-w/2,-d/2,0),(w/2,-d/2,0),(w/2,d/2,0),(-w/2,d/2,0)],[(0,1,2,3)],mark,plaza,(x,y,.007))
block('Promenade',(0,2.45,.065),(28,3.9,.14),concrete,.012)
for i in range(-14,14):
 block('Tactile',(i+.5,.68,.135),(.993,.31,.010),yellow)
 for j in range(5):block('Rib',(i+.095+.2*j,.68,.141),(.041,.238,.010),yellow)
for x in [-8.55,-5.7,-2.85,2.85,5.7,8.55]:
 if x==-2.85:
  bay=B.data.objects['bay']
  obj('Neighbour EV',(-2.90,-3.35,.004),plaza,bay.data).rotation_euler.x=-pi/2
 else:
  # Butt the end stripe against the inner edges of the two side stripes.
  for a in [-1.205,1.205]:marking('White line',x+a,-3.35,.078,5.2)
  marking('End line',x,-.793,2.332,.078)
 block('Chock',(x,-1.37,.054),(1.75,.185,.11),black,.022)
 for a in [-.64,-.22,.22,.64]:block('Reflective tape',(x+a,-1.37,.058),(.195,.194,.124),yellow,.02)
 block('Channel',(x,-.413,.003),(1.43,.25,.016),black)
 for j in range(25):block('Grate',(x-.68+j*.056,-.413,.013),(.025,.239,.014),steel)
for i in range(11):marking('Crossing',10.99,-.2-.6*i,2.16,.334)
for x in [-8,-4,4,8]:
 outline=[(-1.05,-.055),(.52,-.055),(.52,-.353),(1.12,0),(.52,.353),(.52,.055),(-1.05,.055)]
 mesh('Lane arrow',[(u,v,0) for u,v in outline],[tuple(range(7))],mark,plaza,(x,-8,.007))
# Reuse the compact vehicle's shell and wheel geometry, with an independent finish.
sedan=obj('Neighbour_Silver',(-3.015,-3.22,0),plaza)
sedan.scale=(.88,.88,.85)
def duplicate(parent,target):
 for src in parent.children:
  if src.name.startswith(('Port','plate')):continue
  clone=src.copy();S.collection.objects.link(clone);clone.parent=target
  clone.name='Neighbour '+src.name
  if src.data and src.data.materials and src.data.materials[0]==paint:
   clone.data=src.data.copy();clone.data.materials[0]=silver
  if src.children:duplicate(src,clone)
duplicate(car,sedan)
# Shopfront glazing, spandrels, entry portal, teak screens and canopy.
block('Mall',(0,6.56,4.4),(32,4.1,8.8),stone)
for x in range(-14,15,2):
 for z in [1.86,6.53]:
  block('Glazing',(x,4.33,z),(1.974,.147,3.48),pane)
  block('Mullion',(x-.984,4.187,z),(.056,.129,3.56),ink)
  block('Transom',(x,4.204,z+.867),(1.898,.095,.042),steel)
  block('Interior glow',(x,4.241,z+1.44),(1.76,.02,.057),warm)
  block('Sill',(x,4.193,z-1.65),(1.898,.117,.11),ink)
# Warm display niches behind shop glass, with lit header and shelving.
amber=mat('Shop amber','8f6746',.35,.28,.29)
for x in [-10,-6,-2,2,6,10]:
 block('Display surround',(x,4.204,1.66),(1.67,.034,2.6),ink)
 block('Interior',(x,4.17,1.66),(1.55,.024,2.46),amber)
 for j in range(4):
  z=.66+j*.576
  block('Display rail',(x,4.133,z),(1.47,.04,.043),timber)
  block('Showcase light',(x,4.135,z-.034),(1.415,.012,.013),warm)
  for i in range(4):
   block('Merchandise',(x-.494+i*.332,4.139,z+.136),(.204,.028,.22),[stone,ink,timber][(i+j)%3])
 for dx in [-.277,.277]:block('Divider',(x+dx,4.085,1.66),(.026,.044,2.51),ink)
for x in [-13,-9,-5,5,9,13]:
 block('Pier',(x,4.08,4.38),(.435,.642,8.76),stone,.024)
 for j in range(8):block('Teak fin',(x-.81+j*.23,3.716,4.45),(.115,.272,8.47),timber).rotation_euler.z=.24
for z in [4.05,8.52]:
 block('Fascia',(0,4.076,z),(32,.74,.69),stone,.019)
 block('Reveal',(0,3.68,z-.24),(31.98,.038,.05),ink)
block('Awning',(0,3.15,3.57),(9.08,2.125,.182),ink,.015)
block('Soffit',(0,3.12,3.47),(8.74,1.94,.04),timber)
for y in [2.38,3.21]:block('Indirect',(0,y,3.435),(8.4,.06,.033),warm)
block('Plaza header',(0,2.16,4.014),(8.97,.154,.82),ink,.021)
panel('plaza',(0,2.079,4.014),8.73,.818,plaza)
for x in [-.184,.184]:
 cyl('Pull',(x,4.094,1.29),.023,.96,steel,Z,plaza)
# Recessed slots and a stainless bin.
for z,r,h,m in [(.57,.24,.86,steel),(.858,.242,.111,ink),(.975,.245,.077,steel)]:
 cyl('Bin',(3.61,1.61,z),r,h,m,Z,plaza)
for x in [2.91,3.37]:cyl('Rules post',(x,.808,.934),.026,1.6,steel,Z,plaza)
block('Tariff',(3.14,.74,1.577),(.822,.077,1.2),ink,.018)
panel('tariff',(3.14,.699,1.577),.785,1.153,plaza)
for x in [-11.8,11.8]:
 for y in [-11,-1.5]:
  cyl('Light mast',(x,y,3.05),.079,6.1,dark,Z,plaza)
  block('Street lamp',(x,y-.412,6.08),(.386,1.16,.098),dark)
  block('LED array',(x,y-.65,6.02),(.29,.618,.03),lamp)
# Shape one pinnate frond and one broad folded leaf, then reuse their meshes.
def blade(palm):
 v=[];f=[];uv=[]
 for i in range(13 if palm else 1):
  for j in range(5):
   t=j/4
   u=(i+.5*t)/13 if palm else t
   w=(.055 if palm else .188)*(.04+sin(pi*t)**.6)
   span=sin(pi*(i+1)/14)**.55 if palm else 1
   for k in [-1,0,1]:
    n=len(v)
    v.append((u+.22*t*span if palm else u,k*w+(.35*t*span if palm else 0),.91*u-.96*u*u-abs(k)*w*.38-(.22*t*t*span if palm else 0)))
    uv.append(((k+1)/2,t))
    if j and k>-1:f.append((n-4,n-1,n,n-3))
  if palm:
   base=len(v)
   v.extend((x,-y,z) for x,y,z in v[-15:])
   f.extend(tuple(j+15 for j in reversed(q)) for q in f[-8:])
 if palm:
  for i in range(14):
   u=i/13
   for side in [-1,1]:
    j=len(v)
    v.append((u,side*.012,.91*u-.96*u*u))
    if i and side==1:f.append((j-3,j-1,j,j-2))
 a=mesh('Frond' if palm else 'Leaf',v,f,leaf,plaza,smooth=True)
 layer=a.data.uv_layers.new()
 for loop in a.data.loops:layer.data[loop.index].uv=uv[loop.vertex_index%15]
 return a
frond=blade(True);broad=blade(False)
def plant(p,size,palm):
 src=frond if palm else broad
 for i in range(11 if palm else 9):
  o=obj('Canopy leaf',p,plaza,src.data)
  o.rotation_euler=(random.uniform(-.3,.3),random.uniform(-1.17,.24 if palm else -.15),i*2.4)
  length=size*random.uniform(.74,1.18)
  o.scale=(length,)*3
for x,y in [(-5.2,1.66),(5.79,1.67),(-5.64,-5.3),(-8.7,2.74),(8.7,2.74),(-7,-11.86),(6,-11.86),(-11,-6),(11.6,-6),(-3.6,3.13),(3.6,3.13)]:
 z=.135 if y>.5 else 0
 block('Planter',(x,y,z+.27),(1.94,.806,.54),concrete,.025)
 block('Earth',(x,y,z+.542),(1.849,.72,.018),soil)
 for j in range(5):plant((x-.714+.357*j,y-.16,z+.55),.51,False)
 for j in range(2):
  h=random.uniform(1.86,2.85) if abs(x)>4 else 1.44
  tx=x-.346+.662*j
  cyl('Palm',(tx,y,z+.55+h/2),.052,h,bark,Z,plaza,12)
  plant((tx,y,z+.55+h),1.54 if abs(x)>4 else 1.05,True)
for src in (frond,broad):B.data.objects.remove(src,do_unlink=True)
# Distant street edge beyond the active parking grid.
for x in range(-24,25,4):
 h=random.uniform(4,12)
 block('Street',(x,-23,h/2),(3.98,6,h),stone)
 for z in range(2,int(h),3):block('Ribbon',(x,-19.97,z),(3.92,.11,1.47),pane)
for x in [-19,19]:
 for y in range(-16,12,4):
  block('Perimeter',(x,y,1.3),(2,4,2.6),stone)
# Box projection in local metres. Preserve existing artwork UVs and CAD vertices.
for a in B.data.meshes:
 if a.uv_layers or not a.materials:continue
 material=a.materials[0]
 if not material or not any(n.type=='NORMAL_MAP' for n in material.node_tree.nodes):continue
 scale=.13 if material.name in ('Body','Carrier','Lid','Seal','PCB') else 1.45 if material==concrete else .48
 uv=a.uv_layers.new()
 for face in a.polygons:
  axis=max(range(3),key=lambda i:abs(face.normal[i]))
  u,v=[j for j in range(3) if j!=axis]
  for k in face.loop_indices:
   p=a.vertices[a.loops[k].vertex_index].co
   uv.data[k].uv=(p[u]/scale,p[v]/(3.6 if material==timber else scale))
B.context.view_layer.update()
# Check every original service camera sight corridor, plus both moving car limits.

def crosses(p,q,bb):
 lo,hi=0.,1.
 for a,b,(l,r) in zip(p,q,bb):
  if abs(a-b)<1e-8:
   if a<l or a>r:return False
  else:
   k,h=sorted(((l-a)/(b-a),(r-a)/(b-a)))
   lo=max(lo,k);hi=min(hi,h)
 return lo<=hi
for o in plaza.children_recursive:
 if o.type=='EMPTY':continue
 if o.type=='CURVE':
  me=o.to_mesh()
  pts=[o.matrix_world@v.co for v in me.vertices]
  o.to_mesh_clear()
 else:pts=[o.matrix_world@Vector(c) for c in o.bound_box]
 x,y,z=[(min(a),max(a)) for a in zip(*pts)]
 assert x[0]>1.6 or x[1]<-1.6 or y[0]>.2 or y[1]<-10,(o.name,x,y)
 if z[1]>.16:
  for mode,cams in viewsByMode.items():
   for eye,target,lens in cams[1:3]:
    r=hypot(eye[0]-target[0],eye[1]-target[1])
    assert hypot(max(0,x[0]-target[0],target[0]-x[1]),max(0,y[0]-target[1],target[1]-y[1]))>r,(o.name,x,y)


 for cams in viewsByMode.values():
  for eye,target,lens in cams[1:]:
   assert not crosses(eye,target,(x,y,z)),o.name
print('Validated plaza objects',len(plaza.children_recursive))
