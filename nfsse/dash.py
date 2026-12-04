"""Cockpit archives (SIMDATA/(G)DASH/<car>DH.FSH): export the dashboard art and its animation data.

The archive holds the full-screen picture 'dash' (640x480), the steering wheel frames, the gauge faces with
the needle point lists, the gear lever parts and the radar detector lights. How the game uses them:
docs/EXE.md "Cockpit view"; format: docs/FORMATS.md "Cockpit archives".

  python3 dash.py info   <DASH dir> <car>               shapes and point lists
  python3 dash.py export <DASH dir> <out dir> [cars]    <out>/<CAR>/<shape>.png and <CAR>.json (all cars
                                                        with a <car>DH.FSH if none are given)

All PNGs are RGBA in the game's palette, index 255 transparent (the windows of 'dash', where the 3D view
shows, and the rear-view mirror rectangle). The JSON holds the shape positions and every point in 640x480
screen coordinates, already converted the way the loader (EXE 0x2ee4b) does it: screen = point + shape
centre (header +8/+0xa) + shape position (+0xc/+0xe).
"""
import struct,json,os,sys,glob
import numpy as np
from PIL import Image
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
import fsh

# car number (car +0x48a) by archive name; the order of the sound banks at EXE 0x524c0, TRAFFC from the
# position of its digital speedometer (EXE 0x2fded = its 'sped' shape)
CAR_TYPE={'TSUPRA':0,'LDIABL':1,'P911':2,'CZR1':3,'F512TR':4,'DVIPER':5,'ANSX':6,'MRX7':7,'TRAFFC':11}
# steering wheel frames (data 0xea828: per side str, 06, 14, 22, 32, 45) and the |steering| limits in 1/256
# circle between them (car +0x18, EXE 0x31789: 0x21999, 0x70000, 0xc8000, 0x133333, 0x1b0000)
FRAMES=('str','06','14','22','32','45')
FRAME_LIMITS=(0x21999/65536,7.0,12.5,0x133333/65536,27.0)
# needle: colour per car number (data 0xea710 + 20 * type: r, g, b, start width, end width; 2.0 px wide at
# 640x480), matched to the nearest palette entry at load (0x2e838)
NEEDLE_RGB={3:(255,64,0)}
NEEDLE_DEFAULT=(255,0,0)
NEEDLE_WIDTH=2.0
# digital speedometer (car types 3 and 11): first digit position and step at 640x480 (EXE 0x2fdd8 ...)
DIGITAL={3:(0x131,0x16d,9),11:(0xb0,0xeb,14)}
TACH_RPM_STEP=1024     # one tach point per 1024 rpm (0x2fc70: rpm >> 10)
TACH_RPM_OVER=980      # needle stops at redline + 980 (0x2fc5d)
SPEEDO_MPH_STEP=10     # one speedometer point per 10 mph (20 km/h in metric mode, 0x2ff44)
SPEEDO_KMH_STEP=20

def palette(d):
    """the game's cockpit palette (0x2ea2f): '!pal' (8-bit ones are reduced to 6 bit), else the first
    attachment of 'dash'"""
    sh=fsh.shapes(d)
    if '!pal' in sh:
        o=sh['!pal']; raw=np.frombuffer(d,np.uint8,768,o+16).reshape(256,3).astype(np.int32)
        if d[o]==0x24: raw=raw>>2
    else:
        o=sh['dash']; o+=struct.unpack_from('<I',d,o)[0]>>8
        raw=np.frombuffer(d,np.uint8,768,o+16).reshape(256,3).astype(np.int32)
    return (raw*255+31)//63       # 6-bit VGA -> 8 bit

def header(d,o):
    w,h,cx,cy,x,y=struct.unpack_from('<6h',d,o+4); return dict(w=w,h=h,cx=cx,cy=cy,x=x,y=y)

def points(d,o):
    """the shape's 0x7c point list (raw values), [] if none"""
    a=o; nx=struct.unpack_from('<I',d,a)[0]>>8
    while nx:
        a+=nx
        if d[a]==0x7c:
            n=struct.unpack_from('<I',d,a+4)[0]
            return [list(struct.unpack_from('<ii',d,a+8+8*k)) for k in range(n)]
        nx=struct.unpack_from('<I',d,a)[0]>>8
    return []

def screen(d,o):
    h=header(d,o); return [[px+h['cx']+h['x'],py+h['cy']+h['y']] for px,py in points(d,o)]

def image(d,o,pal):
    h=header(d,o); px=np.frombuffer(d,np.uint8,h['w']*h['h'],o+16).reshape(h['h'],h['w'])
    rgba=np.zeros((h['h'],h['w'],4),np.uint8); rgba[...,:3]=pal[px]; rgba[...,3]=np.where(px==255,0,255)
    return Image.fromarray(rgba)

def describe(d,car):
    """everything NFSSE Reloaded needs, in 640x480 screen coordinates"""
    sh=fsh.shapes(d); pal=palette(d); t=CAR_TYPE.get(car,-1)
    shapes={n:header(d,o) for n,o in sh.items() if d[o]==0x7b}
    for n in shapes: shapes[n]['file']=n+'.png'
    dp=screen(d,sh['dash'])
    info={'car':car,'type':t,'screen':[640,480],'shapes':shapes}
    info['mirror']={'rect':dp[0]+dp[1],'fov_deg':70.0}          # inclusive corners (docs/FORMATS.md)
    # radar detector lights (0x30214): p2 = big light, p3..p7 = the five small ones
    info['lights']={'big':dp[2],'small':dp[3:8],'big_on':'bglt','big_off':'bgdk','small_on':'smlt','small_off':'smdk'}
    # steering wheel frames with the loader's fallback (0x2eb6c): a missing frame repeats the last one found
    wheel={'limits':list(FRAME_LIMITS)}
    for side in 'lr':
        last=0; w=[];tt=[];ss=[]
        for i,f in enumerate(FRAMES):
            nm=lambda p:p+('str' if f=='str' else side+f)
            if nm('w') in sh: last=i
            pick=lambda p:nm(p) if nm(p) in sh else (p+('str' if last==0 else side+FRAMES[last]))
            w.append(pick('w')); tt.append(pick('t')); ss.append(pick('s'))
        wheel['left' if side=='l' else 'right']={'wheel':w,'tach':tt,'speedo':ss}
    info['wheel']=wheel
    tp=screen(d,sh['tach'])
    info['tach']={'face':'tach','tips':tp[:-1],'centre':tp[-1],'rpm_step':TACH_RPM_STEP,'rpm_over_redline':TACH_RPM_OVER}
    sp=screen(d,sh['sped'])
    if len(sp)>13: sp[12]=[(sp[11][0]+sp[13][0])//2,(sp[11][1]+sp[13][1])//2]   # 0x2f0d1: point 12 is broken in the art
    digital=t in DIGITAL and all('num%d'%i in sh for i in range(10))
    info['speedo']={'face':'sped','analog':not digital,'mph_step':SPEEDO_MPH_STEP,'kmh_step':SPEEDO_KMH_STEP}
    if digital:
        x,y,step=DIGITAL[t]
        info['speedo']['digital']={'x':x,'y':y,'step':step,'digits':['num%d'%i for i in range(10)],'blank':'numb'}
    else:
        info['speedo'].update(tips=sp[:-1],centre=sp[-1])
    rgb=np.array(NEEDLE_RGB.get(t,NEEDLE_DEFAULT),np.int32)
    idx=int(((pal[:255]-rgb)**2).sum(1).argmin())
    info['needle']={'rgb':pal[idx].tolist(),'requested_rgb':rgb.tolist(),'palette_index':idx,'width':NEEDLE_WIDTH}
    # gear lever (0x2e4f0): gate points 0 = R, 1 = N (also the lever pivot), 2.. = gears 1..6
    info['gear']={'gate':'gate','back':'gbak','points':screen(d,sh['gate']),
                  'boot':[n for n in ('lth1','lth2','lth3') if n in sh],'knob':'nob1'}
    return info

def export(path,out,car):
    d=open(path,'rb').read(); sh=fsh.shapes(d); pal=palette(d)
    dst=os.path.join(out,car); os.makedirs(dst,exist_ok=True)
    for n,o in sh.items():
        if d[o]==0x7b: image(d,o,pal).save(os.path.join(dst,n+'.png'))
    info=describe(d,car); info['source']=os.path.basename(path)
    json.dump(info,open(os.path.join(dst,car+'.json'),'w'),indent=1)
    return info

def main(a):
    if len(a)>=3 and a[0]=='info':
        p=os.path.join(a[1],a[2].upper()+'DH.FSH'); d=open(p,'rb').read()
        for n,o in fsh.parse(d):
            n=n.decode('latin1'); h=header(d,o)
            print('%-5s 0x%02x %4dx%-4d at %4d,%-4d centre %5d,%-5d %s'%(n,d[o],h['w'],h['h'],h['x'],h['y'],h['cx'],h['cy'],
                  points(d,o) if d[o]==0x7b and points(d,o) else ''))
    elif len(a)>=3 and a[0]=='export':
        cars=[c.upper() for c in a[3:]] or sorted(os.path.basename(p)[:-6].upper() for p in glob.glob(os.path.join(a[1],'*DH.FSH')))
        for car in cars:
            p=os.path.join(a[1],car+'DH.FSH')
            if not os.path.exists(p): sys.exit('missing '+p)
            i=export(p,a[2],car)
            print('%s: %d shapes, mirror %s, %s speedometer'%(car,len(i['shapes']),i['mirror']['rect'],
                  'analog' if i['speedo']['analog'] else 'digital'))
    else: print(__doc__)

if __name__=='__main__': main(sys.argv[1:])
