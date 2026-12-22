"""Car 3D models (SIMDATA/CARFAMS/<car>.CFM): ORIP reader, mesh export for NFSSE Reloaded (Godot).

A CFM is a 'wwww' container of four parts: 0 = high-poly ORIP, 1 = its SHPI textures, 2 = low-poly ORIP,
3 = its textures. Format (ORIP layout, polygon types, labels, wheel and light parts, palette specials,
scale): docs/FORMATS.md "Car models"; how the game uses them: docs/EXE.md "Car model".

  python3 cfm.py info   <CFM>                          header, textures, labels, effect points, morphs
  python3 cfm.py export [--no-low] <CFM or CARFAMS dir> <out dir> [cars]
                                                       <out>/<CAR>/<CAR>.json + <CAR>/<texture>.png
                                                       (a dir: every car with a CFM, or the listed cars;
                                                       --no-low: without the low-poly model and its textures)

NFSSE Reloaded reads its gamedata/cars/model/<CAR>/ (python3 nfsse/cfm.py export <CARFAMS> <nfsse-reloaded>/gamedata/cars/model).
Textures are RGBA PNGs in the CFM's own '!PAL' (6-bit VGA), index 255 transparent. Index 254 (the tail
lights, recoloured by the game) is written in the car's 'off' colour; <texture>_254.png is an L8 mask of
those pixels (255 = index 254) so NFSSE Reloaded can switch the brake lights; <texture>_cop.png keeps the police
blinker indices 250..253 (L8, the index itself, else 0) for textures that use them.

JSON (one entry per model, 'high' and, without --no-low, 'low'): vertices in model units (game axes: x right, y up, z forward,
1 unit = 1/128 m, i.e. world 16.16 = unit << 9), scale = metres per unit. Triangles are grouped into
submeshes by part (body or a wheel), texture, label and render group (inside / surface / outside, the game's
drawing order); each submesh has its own vertex list (positions in model units, uv 0..1) and triangles ordered
so that the right-handed normal in game axes points to the visible side (two-sided polygons twice). Wheels:
centre and radius of the tyre quad, roll_radius (half its height: the drawn tyre), body_gap (how far the body
side reaches beyond the tyre), steer_morph / steer_full_deg (front wheels: the turn of the morph at full amount),
which polygons belong to it; the polygons of a wheel are listed under its part.
"""
import struct,json,os,sys,glob
import numpy as np
from PIL import Image
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
import fsh,qfs

UNIT=1/128.0           # model unit in metres: the bounding box loader (EXE 0x65160) shifts the units << 9 to 16.16
TRANSPARENT=255
TAIL_INDEX=254         # replaced by the car's tail light colour (EXE 0x56004 maps it to the slot's palette entry)
# police blinkers: palette 250..253, recoloured every 15 clock ticks for car slot 2 (0x66971 -> 0x84080, colours
# data 0x16de0 / 0x16dec); the texture remap 0x56004 keeps them only for slot 2 with [0x4dd08] set (table 0x19520,
# its default entries for other cars not read). Many other cars use 250..253 as plain colours.
COP_FIRST=250
# tail light colours per car type (car +0x48a), 6-bit VGA: off = data 0x16f5c + 3 * type, on = 0x16f83 + 3 * type;
# the drawing (EXE 0x66921) picks 'on' while the brake pedal +0x3b9 > 10
TAIL_OFF={4:(6,6,6),11:(30,5,5)}
TAIL_ON={1:(47,5,5),11:(62,20,20),12:(62,20,20)}
TAIL_OFF_DEFAULT=(15,3,3)
TAIL_ON_DEFAULT=(62,5,5)
BRAKE_LIGHT_PEDAL=10
# car type by CFM name (the order of EXE 0x524c0, as nfsse/dash.py CAR_TYPE)
CAR_TYPE={'TSUPRA':0,'LDIABL':1,'P911':2,'CZR1':3,'F512TR':4,'DVIPER':5,'ANSX':6,'MRX7':7,'TRAFFC':11}
# runtime texture slots (tex_ids first 8 bytes, EXE 0x65e55): the tyre quads; filled with the shapes of the
# entries 'tire1'..'tire4' (0x65e8d): 1 = standing, 2 / 3 = alternated while rolling, 4 = fast (0x66148)
TYRE_SLOTS=('frntires','rertires')
TYRE_TEXTURES=('tire1','tire2','tire3','tire4')
# labelled polygons (EXE 0x65fb6 looks them up) and effect points (vertex indices, 0x65ffa: fl0/fl1 ...)
WHEEL_LABELS={'lt_frnt':'fl','rt_frnt':'fr','lt_rear':'rl','rt_rear':'rr'}

def vga(rgb): return [(c*255+31)//63 for c in rgb]

def container(d):
    if d[:4]!=b'wwww': d=qfs.unpack(d)
    assert d[:4]==b'wwww',d[:4]
    n=struct.unpack_from('<I',d,4)[0]
    return d,list(struct.unpack_from('<%dI'%n,d,8))

def cstr(b): return b.split(b'\0')[0].decode('latin1')

def orip(d,b):
    """parse the ORIP at offset b; returns a dict with the raw tables"""
    assert d[b:b+4]==b'ORIP',d[b:b+4]
    h=struct.unpack_from('<28I',d,b)
    size,nv,nshape,vp,nuv,uvp,npo,pp=h[1],h[4],h[5],h[6],h[7],h[8],h[9],h[10]
    ntex,texp,nmo,mop,nro,rop,vmp,nfx,fxp,nlb,lbp=h[14:25]
    o={'name':cstr(d[b+0x2c:b+0x38]),'size':size}
    o['vertices']=[list(struct.unpack_from('<3i',d,b+vp+12*i)) for i in range(nv)]
    o['shape_vertices']=nshape           # +0x14: the vertices of the shape; the rest are morph deltas
    o['uvs']=[struct.unpack_from('<2i',d,b+uvp+8*i) for i in range(nuv)]
    o['vmap']=list(struct.unpack_from('<%di'%((size-vmp)//4),d,b+vmp))
    o['polygons']=[dict(zip(('type','flags','tex','unk','v','uv'),struct.unpack_from('<4B2I',d,b+pp+12*i)))
                   for i in range(npo)]
    o['textures']=[{'slot':cstr(d[b+texp+20*i:b+texp+20*i+8]),'shape':cstr(d[b+texp+20*i+8:b+texp+20*i+12])}
                   for i in range(ntex)]
    # morph table (20 bytes: name[8], count, vmap index, first delta vertex): the front wheels turned left
    o['morphs']=[]
    for i in range(nmo):
        e=b+mop+20*i; n,vm,dv=struct.unpack_from('<3I',d,e+8)
        o['morphs'].append({'name':cstr(d[e:e+8]),'vertices':o['vmap'][vm:vm+n],'deltas':o['vertices'][dv:dv+n]})
    o['render_order']=[(cstr(d[b+rop+28*i:b+rop+28*i+8]),)+struct.unpack_from('<5i',d,b+rop+28*i+8) for i in range(nro)]
    o['fx']=[(cstr(d[b+fxp+12*i:b+fxp+12*i+8]),struct.unpack_from('<I',d,b+fxp+12*i+8)[0]) for i in range(nfx)]
    o['labels']=[(cstr(d[b+lbp+12*i:b+lbp+12*i+8]),struct.unpack_from('<I',d,b+lbp+12*i+8)[0]) for i in range(nlb)]
    return o

def poly_vertices(o,p):
    n=p['type']&7
    return [o['vmap'][p['v']+k] for k in range(n)]

def poly_uvs(o,p):
    n=p['type']&7
    if p['flags']&0x10: return [o['uvs'][o['vmap'][p['uv']+k]] for k in range(n)]
    return None

def shapes(d,base):
    """{name: (w, h, pixels)} of the 8-bit shapes and the palette ('!PAL'/'!pal', 0x22 = 6 bit, 0x24 = 8 bit)
    of a SHPI; the shapes' own attachments are not read (the CFMs' are not palettes)"""
    sh=fsh.shapes(d,base); out={}; pal=None
    for k in ('!PAL','!pal'):
        if k in sh:
            o=sh[k]; raw=np.frombuffer(d,np.uint8,768,o+16).reshape(256,3).astype(np.int32)
            pal=(raw*255+31)//63 if d[o]==0x22 else raw
            break
    for n,o in sh.items():
        if d[o]!=0x7b: continue
        w,h=struct.unpack_from('<2H',d,o+4)
        out[n]=(w,h,np.frombuffer(d,np.uint8,w*h,o+16).reshape(h,w))
    return out,pal

def tex_name(o,ti):
    """the polygon's texture: a shape name, '@<slot>' for the tyre slots (swapped at run time) and for entries
    without a shape (e.g. F512TR 'red'), None if the entry is empty"""
    t=o['textures'][ti]
    if t['slot'] in TYRE_SLOTS or not t['shape']: return '@'+t['slot'] if t['slot'] else None
    return t['shape']

def wheels(o):
    """wheel parts: the labelled tyre quads, plus every other polygon whose vertices all lie within that tyre's
    box (z/y extent, x between the tyre and the car's centre line): the inner 'circ' disc"""
    out={}
    for lab,pi in o['labels']:
        if lab not in WHEEL_LABELS or pi>=len(o['polygons']): continue
        vs=np.array([o['vertices'][v] for v in poly_vertices(o,o['polygons'][pi])],float)
        lo,hi=vs.min(0),vs.max(0); c=(lo+hi)/2
        out[WHEEL_LABELS[lab]]={'label':lab,'tyre_polygon':pi,'centre':c.tolist(),
                                'radius':float(max(hi[1]-lo[1],hi[2]-lo[2])/2),'x_outer':float(c[0]),
                                'lo':lo,'hi':hi,'polygons':[pi]}
    for i,p in enumerate(o['polygons']):
        if (p['type']&7)<3 or any(i in w['polygons'] for w in out.values()): continue
        vs=np.array([o['vertices'][v] for v in poly_vertices(o,p)],float)
        for w in out.values():
            lo,hi=w['lo'],w['hi']; x=w['x_outer']
            inside=(vs[:,1]>=lo[1]-4).all() and (vs[:,1]<=hi[1]+4).all() and (vs[:,2]>=lo[2]-4).all() and (vs[:,2]<=hi[2]+4).all()
            side=(vs[:,0]*np.sign(x)>0).all() and (np.abs(vs[:,0])<=abs(x)+1).all()
            # and the polygon is about flat across the car (an x = const disc), not a body panel (the F512TR's
            # front right wheel is skewed by 5 units)
            if inside and side and np.ptp(vs[:,0])<=6: w['polygons'].append(i); break
    # the front wheels' turn: the morphs 'left_tur' / 'right_tu' hold the tyre quad and the inner disc turned
    # left (EXE 0x6634c: amount -(steer >> 5), i.e. at 32/256 circle of steering); as a turn about the tyre quad's
    # centre: the mean change of the tyre corners' bearing (Viper 26.6 deg; the disc follows the same turn)
    for m in o['morphs']:
        for k,w in out.items():
            tv=poly_vertices(o,o['polygons'][w['tyre_polygon']])
            idx=[j for j,v in enumerate(m['vertices']) if v in tv]
            if len(idx)<2: continue
            c=w['centre']; ch=[]
            for j in idx:
                b=o['vertices'][m['vertices'][j]]; dl=m['deltas'][j]
                rx,rz=b[0]-c[0],b[2]-c[2]
                a0=np.arctan2(rx,rz); a1=np.arctan2(rx+dl[0],rz+dl[2])
                ch.append((a1-a0+np.pi)%(2*np.pi)-np.pi)
            w['steer_morph']=m['name']; w['steer_full_deg']=round(float(-np.degrees(np.mean(ch))),2)
    # how far the body's side reaches beyond the tyre quad along the tyre (the game draws the tyres after the body,
    # render group 'outside'; car_mesh.gd starts the wheel well there)
    wheel_polys={pi for w in out.values() for pi in w['polygons']}
    for w in out.values():
        lo,hi,x=w['lo'],w['hi'],w['x_outer']; gap=0.0
        for i,p in enumerate(o['polygons']):
            if i in wheel_polys or (p['type']&7)<3: continue
            vs=np.array([o['vertices'][v] for v in poly_vertices(o,p)],float)
            if (vs[:,0]*np.sign(x)>0).all() and vs[:,2].min()<hi[2] and vs[:,2].max()>lo[2] \
                    and vs[:,1].min()<hi[1] and vs[:,1].max()>lo[1]:
                gap=max(gap,float(np.abs(vs[:,0]).max())-abs(x))
        w['body_gap']=float(gap)
        # the drawn tyre: the tyre picture is a disc filling its quad, standing on the quad's bottom edge
        w['roll_radius']=float((hi[1]-lo[1])/2)
    for w in out.values():
        for k in ('lo','hi','x_outer'): w.pop(k)
    return out

def render_groups(o):
    """polygon index -> render order group ('inside' drawn first, 'surface', 'outside' last: the tyre quads)"""
    g={}
    for name,_,_,start,count,_ in o['render_order']:
        for pi in o['vmap'][start:start+count]: g[pi]=name
    return g

def mesh(o,texsizes):
    """submeshes {key: {...}} with per-submesh vertices, uvs and triangles"""
    wh=wheels(o); part_of={}
    for k,w in wh.items():
        for pi in w['polygons']: part_of[pi]='wheel_'+k
    labels={pi:lab for lab,pi in o['labels']}
    groups=render_groups(o)
    subs={}
    for i,p in enumerate(o['polygons']):
        n=p['type']&7
        if n<3: continue                               # type 2 (seen once in a track object): no polygon
        tn=tex_name(o,p['tex']); part=part_of.get(i,'body'); lab=labels.get(i)
        grp=groups.get(i,'surface')
        key='%s|%s|%s|%s'%(part,tn,lab or '',grp)
        s=subs.setdefault(key,{'part':part,'texture':tn,'label':lab,'group':grp,'polygons':[],'positions':[],'uvs':[],'triangles':[]})
        s['polygons'].append(i)
        vs=poly_vertices(o,p); uv=poly_uvs(o,p)
        if uv is None:                                  # no UVs: the whole texture (bit 4 of the flags clear)
            uvn=[(0,0),(1,0),(1,1),(0,1)][:n]
        else:
            tw,th=texsizes.get(tn,(1,1))
            uvn=[(u/tw,v/th) for u,v in uv]
        base=len(s['positions'])
        for v,t in zip(vs,uvn):
            s['positions'].append(o['vertices'][v]); s['uvs'].append([round(t[0],6),round(t[1],6)])
        fan=[(0,k,k+1) for k in range(1,n-1)]
        # flags bit 0 = two-sided, bit 1 = 'flip': with it the order 0,1,2 has the right-handed normal (game
        # axes) on the visible side, without it the reverse (checked on the roof, the tyres and the mirrored halves)
        if p['flags']&1 or p['flags']&2:
            for a,b,c in fan: s['triangles']+= [base+a,base+b,base+c]
        if p['flags']&1 or not p['flags']&2:
            for a,b,c in fan: s['triangles']+= [base+a,base+c,base+b]
    return list(subs.values()),wh

def model(d,part,texpart,car):
    o=orip(d,part); tex,pal=shapes(d,texpart)
    sizes={n:(w,h) for n,(w,h,_) in tex.items()}
    # tyre slots: show the 'tire1' shape (standing) by default
    slot_shapes={t['slot']:t['shape'] for t in o['textures'] if t['slot'] in TYRE_TEXTURES and t['shape']}
    for s in TYRE_SLOTS:
        if slot_shapes.get('tire1') in sizes: sizes['@'+s]=sizes[slot_shapes['tire1']]
    subs,wh=mesh(o,sizes)
    sv=np.array(o['vertices'][:o['shape_vertices']]) if o['shape_vertices'] else np.array(o['vertices'])
    # the game's box (0x65160): min / max start at 0
    lo=np.minimum(sv.min(0),0); hi=np.maximum(sv.max(0),0)
    info={'name':o['name'],'vertex_count':len(o['vertices']),'shape_vertices':o['shape_vertices'],
          'polygon_count':len(o['polygons']),
          'bbox':{'min':lo.tolist(),'max':hi.tolist(),'size_m':((hi-lo)*UNIT).round(4).tolist(),
                  'note':'game box (0x65160, +0x64a length z, +0x64e width x, +0x652 height y)'},
          'textures':o['textures'],'tyre_textures':{k:slot_shapes.get(k) for k in TYRE_TEXTURES},
          'labels':{lab:pi for lab,pi in o['labels']},
          'fx_points':{nm:{'vertex':vi,'pos':o['vertices'][vi]} for nm,vi in o['fx'] if vi<len(o['vertices']) and nm.isprintable() and nm},
          'morphs':o['morphs'],'wheels':wh,'submeshes':subs}
    return info,tex,pal

def bleed(rgb,opaque,steps=4):
    """transparent pixels take the mean colour of their opaque neighbours (a few steps outwards), so that
    filtered textures get no fringe in the colour of palette entry 255 (green in some cars)"""
    rgb=rgb.astype(np.float32); ok=opaque.copy()
    for _ in range(steps):
        acc=np.zeros_like(rgb); cnt=np.zeros(ok.shape,np.float32)
        for dy,dx in ((0,1),(0,-1),(1,0),(-1,0)):
            m=np.roll(ok,(dy,dx),(0,1)); acc+=np.roll(rgb,(dy,dx),(0,1))*m[...,None]; cnt+=m
        fill=(~ok)&(cnt>0)
        rgb[fill]=acc[fill]/cnt[fill][:,None]; ok=ok|fill
    rgb[~ok]=0
    return rgb.round().astype(np.uint8)

def save_textures(tex,pal,dst,prefix,tail_off):
    out={}
    for n,(w,h,px) in tex.items():
        rgba=np.zeros((h,w,4),np.uint8); rgba[...,:3]=pal[px]; rgba[...,3]=np.where(px==TRANSPARENT,0,255)
        if (px==TRANSPARENT).any(): rgba[...,:3]=bleed(rgba[...,:3],px!=TRANSPARENT)
        tail=int((px==TAIL_INDEX).sum())
        if tail:
            rgba[px==TAIL_INDEX,:3]=tail_off
            Image.fromarray(np.where(px==TAIL_INDEX,255,0).astype(np.uint8)).save(os.path.join(dst,prefix+n+'_254.png'))
        cop=int(((px>=COP_FIRST)&(px<COP_FIRST+4)).sum())
        if cop:
            Image.fromarray(np.where((px>=COP_FIRST)&(px<COP_FIRST+4),px,0).astype(np.uint8)).save(os.path.join(dst,prefix+n+'_cop.png'))
        Image.fromarray(rgba).save(os.path.join(dst,prefix+n+'.png'))
        out[n]={'file':prefix+n+'.png','size':[w,h],'transparent':bool((px==TRANSPARENT).any()),
                'tail_light_pixels':tail,'tail_mask':prefix+n+'_254.png' if tail else None,
                'cop_pixels':cop,'cop_mask':prefix+n+'_cop.png' if cop else None}
    return out

def export(path,outdir,car=None,low=True):
    d,offs=container(open(path,'rb').read())
    car=(car or os.path.splitext(os.path.basename(path))[0]).upper()
    t=CAR_TYPE.get(car,-1)
    off=vga(TAIL_OFF.get(t,TAIL_OFF_DEFAULT)); on=vga(TAIL_ON.get(t,TAIL_ON_DEFAULT))
    dst=os.path.join(outdir,car); os.makedirs(dst,exist_ok=True)
    js={'car':car,'source':os.path.basename(path),'car_type':t,'scale':UNIT,
        'axes':'game: x right, y up, z forward (left-handed); NFSSE Reloaded negates x',
        'palette':{'transparent':TRANSPARENT,'tail_light':TAIL_INDEX,'tail_off_rgb':off,'tail_on_rgb':on,
                   'brake_pedal_above':BRAKE_LIGHT_PEDAL,'cop_blinkers':list(range(COP_FIRST,COP_FIRST+4))},
        'models':{}}
    for key,mp,tp,prefix in (('high',0,1,''),('low',2,3,'low_')):
        if key=='low' and not low: continue
        if len(offs)<=tp or d[offs[mp]:offs[mp]+4]!=b'ORIP': continue
        info,tex,pal=model(d,offs[mp],offs[tp],car)
        info['texture_files']=save_textures(tex,pal,dst,prefix,off)
        js['models'][key]=info
    json.dump(js,open(os.path.join(dst,car+'.json'),'w'),indent=None,separators=(',',':'))
    return js

def main(a):
    low='--no-low' not in a; a=[x for x in a if x!='--no-low']
    if len(a)>=2 and a[0]=='info':
        d,offs=container(open(a[1],'rb').read())
        print('parts',[(o,d[o:o+4]) for o in offs])
        for mp in (0,2):
            if mp>=len(offs) or d[offs[mp]:offs[mp]+4]!=b'ORIP': continue
            o=orip(d,offs[mp]); tex,pal=shapes(d,offs[mp+1])
            print('ORIP %r: %d vertices (%d shape), %d uvs, %d polygons'%(o['name'],len(o['vertices']),o['shape_vertices'],len(o['uvs']),len(o['polygons'])))
            for i,t in enumerate(o['textures']): print('  tex %2d slot %-9s shape %-5s %s'%(i,t['slot'],t['shape'],tex[t['shape']][:2] if t['shape'] in tex else ''))
            print('  labels',o['labels']); print('  fx',o['fx']); print('  render order',o['render_order'])
            for m in o['morphs']: print('  morph',m['name'],m['vertices'],m['deltas'])
            types={}
            for p in o['polygons']: types[(p['type'],p['flags'])]=types.get((p['type'],p['flags']),0)+1
            print('  polygon (type, flags): count',{'0x%02x/0x%02x'%k:v for k,v in sorted(types.items())})
            for k,w in wheels(o).items(): print('  wheel',k,w)
    elif len(a)>=3 and a[0]=='export':
        if os.path.isdir(a[1]):
            cars=[c.upper() for c in a[3:]] or sorted(os.path.basename(p)[:-4].upper() for p in glob.glob(os.path.join(a[1],'*.[Cc][Ff][Mm]')))
            paths=[os.path.join(a[1],c+'.CFM') for c in cars]
        else: paths=[a[1]]
        for p in paths:
            if not os.path.exists(p): sys.exit('missing '+p)
            js=export(p,a[2],low=low)
            h=js['models'].get('high')
            print('%s: %d polygons, box %s m, wheels %s, %d submeshes%s'%(js['car'],h['polygon_count'],h['bbox']['size_m'],
                  ''.join(sorted(h['wheels'])) and ','.join(sorted(h['wheels'])),len(h['submeshes']),
                  ', low-poly' if 'low' in js['models'] else ''))
    else: print(__doc__)

if __name__=='__main__': main(sys.argv[1:])
