from PIL import Image,ImageDraw,ImageFont
import numpy as np
from pathlib import Path
out=Path(__file__).resolve().parents[1]/'textures'
out.mkdir(exist_ok=True)
rng=np.random.default_rng(42)
def noise(w,h=None,n=512):
 return np.asarray(Image.fromarray(rng.normal(size=(h or w,w)).astype('f')).resize((n,n),Image.Resampling.BICUBIC))
def jpg(n,a):
 Image.fromarray(np.clip(a,0,255).astype('uint8')).save(out/(n+'.jpg'),quality=84)
def normal(n,a,gain):
 y,x=np.gradient(a*gain)
 v=np.stack((-x,y,np.ones_like(x)),2)
 jpg(n+'_normal',127.5+127.5*v/np.linalg.norm(v,axis=2,keepdims=True))
def orm(n,value,metal=0):
 jpg(n+'_rough',np.stack([np.full_like(value,255),value,np.full_like(value,metal)],2))
y,x=np.mgrid[:512,:512]/512
track=np.exp(-((np.abs(x-.5)-.25)/.047)**2)
grain=noise(512)+.68*noise(215)+.45*noise(94)
height=grain+np.maximum(0,grain-1.7)*1.7
road=62+13*height+6*noise(7)+4*noise(22)-track*6
jpg('road_albedo',road[:,:,None]+[-2,0,4])
normal('road',height,.26)
orm('road',202+grain*11-track*36+noise(12)*6)
joint=(np.minimum(x%0.5,y%0.5)<.004).astype(float)
rain=noise(44,6)
slab=170+noise(7)*6+grain*6+rain*4-joint*48
jpg('concrete_albedo',slab[:,:,None]+[7,4,0])
normal('concrete',grain-joint*6,.12)
orm('concrete',189+6*grain+rain*6+joint*24)
wood=noise(85,3)+.6*noise(295,8)+.4*noise(16,2)+.32*np.sin(380*x+noise(5))
jpg('wood_albedo',wood[:,:,None]*[16,13,8]+[156,91,49])
normal('wood',wood,.36)
for n,r,m in [('brushed',74,208),('powder',115,110),('rubber',177,0),('polymer',145,0)]:
 a=noise(256,n=256)
 orm(n,r+10*a+(14*noise(5,256,256) if n=='brushed' else 0),m)
 normal(n,a,.065 if n!='polymer' else .115)
vein=np.abs(x-.5)
leaf=1-.6*vein+.09*np.sin(163*(y+vein*.58))+.16*noise(9,24)+.46*(vein<.013)
jpg('leaf',leaf[:,:,None]*[60,130,46]+[3,8,2])
mint='#32efcd'
def init(w,h,bg='#081825'):
 global im,d
 im=Image.new('RGB',(w,h),bg)
 d=ImageDraw.Draw(im)
def label(t,y,size,c='white'):
 d.text((im.width/2,y),t,font=ImageFont.truetype('C:/Windows/Fonts/arialbd.ttf',size),fill=c,anchor='mm')
def save(n):im.save(out/(n+'.png'))
init(1000,2080,'#009c62')
d.rectangle((6,6,993,2073),outline='white',width=25)
d.rounded_rectangle((275,900,725,1090),45,outline='white',width=27)
d.line([(305,910),(365,784),(635,784),(695,910)],'white',27)
for x in [352,648]:
 d.ellipse((x-32,965,x+32,1029),'white')
 d.rectangle((x-30,1080,x+30,1150),'white')
d.polygon([(542,933),(453,1004),(506,1004),(470,1067),(558,986),(511,986)],'white')
label('EV',615,202)
label('EV CHARGING ONLY',1950,81)
# Restrict wear to the paint and preserve sharp lettering.
arr=np.array(im)
wear=Image.fromarray((grain*3+track*15+noise(8)*3).astype('f')).resize(im.size)
mask=arr[:,:,0]<100
arr[mask]=np.clip(arr[mask]+np.asarray(wear)[mask,None],0,255)
Image.fromarray(arr).quantize(12).save(out/'bay.png',optimize=True)
init(2048,192,'#172e34')
label('SENTRAL PLAZA    ·    EV CHARGING HUB',96,88,'#fff3ce')
save('plaza')
init(640,940)
d.rectangle((0,0,639,162),'#007767')
label('EV CHARGING BAY',81,57)
label('KADAR PENGECASAN',257,38,mint)
label('RM 1.20',407,130)
label('/ kWh',519,55)
d.line((52,615,588,615),mint,4)
label('MAX 4 HRS',736,81,mint)
label('PETAK KHAS EV',855,34)
save('tariff')
for name,w,h,msg,size in [('sign',1800,210,'EV CHARGING BAY  ·  AC / DC',103),('plate',580,138,'EV 2027',114),('rfid',420,150,')))   TAP RFID',50),('brand',640,160,'VOLT   /   MY',72)]:
 init(w,h)
 if name!='plate':d.rectangle((0,0,13,h),mint)
 label(msg,h/2,size)
 save(name)
init(600,200,'#222b35')
label('VOLT   /   MY',100,70)
save('ac_mark')
init(400,300,'#222b35')
for r in (38,66,94):
 d.arc((140-r,120-r,140+r,120+r),-46,46,fill=mint,width=10)
d.rounded_rectangle((105,81,150,159),7,outline='white',width=6)
label('TAP RFID',246,34)
save('ac_tap')
init(640,800)
d.rectangle((155,320,485,650),'white')
for i,j in np.ndindex(29,29):
 if rng.random()<.5:d.rectangle((175+i*10,340+j*10,184+i*10,349+j*10),'black')
for x,y in [(175,340),(395,340),(175,560)]:
 for k,c in enumerate(['black','white','black']):d.rectangle((x+10*k,y+10*k,x+69-10*k,y+69-10*k),c)
label('SCAN TO START',726,45,mint)


d.rectangle((0,0,639,141),'#081825')
label('60 kW DC FAST CHARGER',80,43)
d.rounded_rectangle((35,150,605,276),30,'#66ceff')
label('DC   /   CCS2',213,46,'#091c32')
save('dc_lcd')
