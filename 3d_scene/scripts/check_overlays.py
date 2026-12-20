"""Measure exported overlay positions in metres, using glTF Y-up world coordinates."""
from pathlib import Path
from itertools import combinations
import hashlib,json,struct
import numpy as np

root=Path(__file__).resolve().parents[1]
assert hashlib.sha256((root/'dist/scene_manifest.json').read_bytes()).hexdigest()=='602bb911fb2ab57220ce796113e98f996cc1dc9a6407272e439fe26a3fae46c7'
raw=(root/'dist/ev_station_scene.glb').read_bytes()
n=struct.unpack_from('<I',raw,12)[0]
doc=json.loads(raw[20:20+n])
binary=memoryview(raw)[28+n:]
boxes={}
def visit(index,parent):
    node=doc['nodes'][index]
    x,y,z,w=np.array(node.get('rotation',[0,0,0,1]),dtype=float)/np.linalg.norm(node.get('rotation',[0,0,0,1]))
    t=np.eye(4)
    t[:3,:3]=np.array([[1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)],
                       [2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)],
                       [2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]])@np.diag(node.get('scale',[1]*3))
    t[:3,3]=node.get('translation',[0]*3)
    world=parent@t
    if 'mesh' in node:
        points=[]
        for p in doc['meshes'][node['mesh']]['primitives']:
            a=doc['accessors'][p['attributes']['POSITION']]
            view=doc['bufferViews'][a['bufferView']]
            assert a['componentType']==5126
            vertices=np.ndarray((a['count'],3),dtype='<f4',buffer=binary,
                offset=view.get('byteOffset',0)+a.get('byteOffset',0),strides=(view.get('byteStride',12),4))
            points.append(vertices@world[:3,:3].T+world[:3,3])
        pts=np.vstack(points)
        boxes[node['name']]=np.array([pts.min(0),pts.max(0)])
    for c in node.get('children',[]):visit(c,world)
for idx in doc['scenes'][doc['scene']]['nodes']:visit(idx,np.eye(4))
def group(key):
    return [(name,b) for name,b in boxes.items() if name.split('.')[0]==key]
def overlap(a,b,axis):
    return all(min(a[1,k],b[1,k])-max(a[0,k],b[0,k])>1e-6 for k in range(3) if k!=axis)
def check(label,values):
    assert values and min(values)>=.002999,(label,values[:4])
    print('%-20s %3d   %7.3f mm minimum'%(label,len(values),min(values)*1000))
ground={'bay':'road','Neighbour EV':'road','White line':'road','End line':'road','Lane arrow':'road',
        'Crossing':'road','Concrete apron':'road','Channel':'road','Grate':'Channel','Tactile':'Promenade',
        'Rib':'Tactile','Reflector':'Stopper','Reflective tape':'Chock'}
layers=[]
for key,back in ground.items():
    items=group(key)
    gaps=[a[1,1]-b[1,1] for _,a in items for _,b in group(back) if overlap(a,b,1)]
    assert len(gaps)==len(items),key
    check(key,gaps)
    layers+=items
for (an,a),(bn,b) in combinations(layers,2):
    if overlap(a,b,1):assert abs(a[1,1]-b[1,1])>=.002999,(an,bn)
for key,back in [('sign',['Directory','Header']),('plate',['Plate frame']),('brand',['DC_Inlay']),
                 ('DC_LCD',['DC_Inlay']),('rfid',['DC_Inlay']),('ac_mark',['AC_Face']),
                 ('ac_tap',['AC_Face']),('tariff',['Tariff']),('plaza',['Plaza header']),
                 ('Glazing',['Mall']),('Mullion',['Glazing']),('Transom',['Glazing']),('Sill',['Glazing']),('Interior glow',['Glazing']),
                 ('Display surround',['Glazing']),('Interior',['Display surround']),
                 ('Display rail',['Interior']),('Merchandise',['Interior']),('Divider',['Interior']),
                 ('Reveal',['Fascia']),('Teak fin',['Glazing'])]:
    gaps=[]
    for name,a in group(key):
        if key=='Sill' and a[0,2]>-4:continue  # car rocker panels share this prefix
        candidates=[b for k in back for _,b in group(k) if overlap(a,b,2)]
        assert candidates,name
        gaps.append(min(max(a[0,2]-b[1,2],b[0,2]-a[1,2]) for b in candidates))
    check(key,gaps)
# All parallel graphic planes sharing a projected footprint must also clear one another.
graphics=sum((group(key) for key in ['sign','plate','brand','DC_LCD','rfid','ac_mark','ac_tap','tariff','plaza']),[])
for (an,a),(bn,b) in combinations(graphics,2):
    if overlap(a,b,2):assert abs(a[0,2]-b[0,2])>=.002999,(an,bn)
print('Manifest SHA-256 unchanged. No overlapping coplanar marking tops.')
