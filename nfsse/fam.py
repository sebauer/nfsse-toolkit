"""Track texture families (SIMDATA/?TRACKFM/<track>_*.FAM): container reader, horizon, texture and anim export.

A FAM is a 'wwww' container (count u32, absolute u32 offsets) of four parts; part 2 is an FSH with
'!pal' and 'horz', the horizon picture (8-bit, 640 wide on the open roads). Format: docs/FORMATS.md "Track texture
families"; how the game draws the horizon: docs/EXE.md "Horizon".

  python3 fam.py horizon <track.FAM> <out.png>   horizon as PNG plus <out>.json with the values
                                                 NFSSE Reloaded needs (its gamedata/tracks/<T>/<T>_horizon.png)
  python3 fam.py info    <track.FAM>             parts and the horizon shape
  python3 fam.py objects <track.FAM>             roadside object texture slots and sizes
  python3 fam.py anim    <track.TRI> <track.FAM> <dir>
                                                 frames of the animated props (TRI description flag bit 2) as
                                                 <dir>/<T>_anim_<slot>.png plus <T>_anim.json (NFSSE Reloaded's
                                                 gamedata/tracks/<T>/; docs/EXE.md "Animated props")
  python3 fam.py textures <track.FAM> <dir>      every texture of parts 0, 1, 3 as <dir>/<material>.png under the
                                                 converter's glb material name ('/' -> '_') plus <dir>/map.json; this
                                                 is how a T01 / R01 / M01 variant replaces the 001 textures of the glb;
                                                 the painted shadows of painted_shadows.json and the shaded
                                                 pictures of painted_sides.json get their bright twin
  python3 fam.py texcheck <track.FAM> <track.glb>
                                                 compare the FAM's textures (painted shadows unpainted) with those
                                                 embedded in a track glb (track_glb.py export; 001 must reproduce
                                                 them; the converter's glb differs in the listed shadows); exit 1 on a
                                                 difference

The JSON holds: horizon_row = the image row that lies on the true horizon (the shape's y centre,
header +0x0a; the game puts this row on the projected horizon line, EXE 0x4a91e), span_deg = the
heading range one image width covers (image x 0 = heading 0 = the TRI's +z), and mirror = the EXE's
per-track flag (table +0x80) that draws every second image width mirrored.
"""
import struct,json,os,sys
import numpy as np
from PIL import Image
import fsh,qfs

HORIZON_PART=2
PX_PER_TURN=1280       # open roads: the picture scrolls 1280 px per full turn (EXE 0x4a8f0), 640 px = 180 degrees
# EXE horizon tables (0xec5dc + 0x84 per track): the circuits (+0x38 = 1) draw the picture on a ring of
# 16 sectors, 1/8 of the image width each, so there every width spans 180 degrees; +0x80 = mirror flag
RING=('TR1','TR2','TR3','TR4','TR5','TR6','TR7')
MIRRORED=('TR3','TR5','TR7')

def parts(d):
    """offsets of the container's parts, with the end of the data appended"""
    if d[:4]!=b'wwww': d=qfs.unpack(d)
    assert d[:4]==b'wwww',d[:4]
    n=struct.unpack_from('<I',d,4)[0]
    return d,list(struct.unpack_from('<%dI'%n,d,8))+[len(d)]

def horizon(d):
    """(PIL image, info dict) of the horizon in a FAM"""
    d,offs=parts(d); base=offs[HORIZON_PART]
    assert d[base:base+4]==b'SHPI',d[base:base+4]
    o=fsh.shapes(d,base)['horz']
    assert d[o]==0x7b,hex(d[o])                      # 8-bit paletted
    cx,cy=struct.unpack_from('<2H',d,o+8)
    img,px,_=fsh.image(d,o,base)
    transparent=int((px==255).sum())                 # index 255; only CY3 and TR2 use it
    if not transparent: img=img.convert('RGB')
    return img,{'width':img.size[0],'height':img.size[1],'horizon_row':cy,'center_x':cx,
                'transparent_pixels':transparent}

OBJECT_PART=1

def objects(d):
    """roadside object textures of a FAM: {texture slot: (data, shape offset, FSH base)}. Part 1 is a 'wwww'
    of FSH. Open roads: one FSH per object, slot k = entry k (its shape '0000'); circuits (TR): a single FSH,
    slot k = its shape '%02d00' % k. The slot is the one of the TRI prop description (+2 >> 2)."""
    d,offs=parts(d); b=offs[OBJECT_PART]; out={}
    assert d[b:b+4]==b'wwww',d[b:b+4]
    n=struct.unpack_from('<I',d,b+4)[0]; entries=[b+o for o in struct.unpack_from('<%dI'%n,d,b+8)]
    if n==1:
        for nm,o in fsh.shapes(d,entries[0]).items():
            if len(nm)==4 and nm[2:]=='00' and nm[:2].isdigit(): out[int(nm[:2])]=(d,o,entries[0])
    else:
        for k,e in enumerate(entries):
            sh=fsh.shapes(d,e)
            if '0000' in sh: out[k]=(d,sh['0000'],e)
    return out

def unlisted_palette(d,base,o,x4=False):
    """the unlisted 0x22 palette block between an FSH's directory and its first shape (o), after 0 ... 3 pad bytes
    0xff / 0x7f (CL1 objects), or None"""
    n=struct.unpack_from('<I',d,base+8)[0]; p=base+16+8*n
    while p<o and d[p] in (0xff,0x7f): p+=1
    return fsh.palblock(d,p,x4) if p<o and d[p]==0x22 else None

def shape_rgba(d,o,base,end=None,x4=False,fallback=None,with_pal=False):
    """RGBA array of an 8-bit shape (index 255 transparent, its colour black). Palette: the shape's attachment chain
    (inside the FSH: base ... end), a listed '!pal'/'!PAL', else `fallback` if given (textures(): the FAM's default
    palette), else an unlisted 0x22 block behind the directory. with_pal: (rgba, palette)."""
    try: _img,px,pal=fsh.image(d,o,base,end,x4)
    except TypeError:                                 # fsh.image found no palette
        pal=fallback if fallback is not None else unlisted_palette(d,base,o,x4)
        assert pal is not None,'no palette for the shape at 0x%x'%o
        w,h=struct.unpack_from('<2H',d,o+4)
        px=np.frombuffer(d,np.uint8,w*h,o+16).reshape(h,w)
    rgba=np.zeros(px.shape+(4,),np.uint8); rgba[...,:3]=pal[px]; rgba[...,3]=np.where(px==255,0,255)
    rgba[rgba[...,3]==0,:3]=0
    return (rgba,pal) if with_pal else rgba

def object_image(d,o,base):
    """RGBA PIL image of an object sprite (index 255 transparent). The palette: an attached 0x22 block, a
    listed '!pal'/'!PAL', or else an unlisted 0x22 block right behind the FSH directory, after a few pad bytes (CL1;
    FORMATS.md). Transparent pixels are black, as in the converter's glb (their palette colour would bleed into the
    mipmaps). Palette scale x 255/63 (the horizon and anim exports keep it; textures() uses the converter's x 4)."""
    return Image.fromarray(shape_rgba(d,o,base))

# glb material name prefix per FAM part, as AndyGura's converter names them (tailslab -> OBJ -> Blender -> glb)
TEXTURE_PARTS={0:'background',1:'foreground',3:'props'}
# From AndyGura's nfs-resources-converter (Apache-2.0, LICENSES/Apache-2.0.txt):
# textures the converter decodes with the listed !pal instead of the attached palette (hard-coded there: the attached
# one "totally breaks" the Autumn Valley fence); the track glb (track_glb.py) follows it. Key: FAM file name.
LISTED_PAL={'TR2_001.FAM':('background/0/ga00',)}

def entries(d,b,end):
    """[(start, end)] of the entries of the 'wwww' at b (end = the container's end); empty entries left out"""
    assert d[b:b+4]==b'wwww',d[b:b+4]
    n=struct.unpack_from('<I',d,b+4)[0]; o=[b+x for x in struct.unpack_from('<%dI'%n,d,b+8)]
    out=[]
    for i in range(n):
        if o[i]<=b or o[i]>=end: out.append(None); continue
        out.append((o[i],min([x for x in o[i+1:] if x>o[i]]+[end])))
    return out

def textures(d,x4=True,listed=()):
    """every 8-bit texture of parts 0, 1 and 3 under the converter's glb material name -> (RGBA array, FAM path):
    part 0 'background/<entry>/<shape>', part 1 'foreground/<entry>/<shape>', part 3 'props/<entry>/0/assets/<shape>'
    (the FSH of a 3D object is entry 1 of its 'wwww'). Shape names without trailing spaces ('top ' -> 'top'); a
    name that occurs twice in one FSH (CL2 part 0 'A004', a mislabelled mip level) keeps the first, the later ones get
    '@<shape index>'. A shape without an attached or listed palette takes the FAM's default palette, the one of the
    first shape of part 0 (as the converter; it ignores the unlisted 0x22 block of the CL1 objects, whose colours
    differ by a few steps, and CL1 part 0 entry 6 'B000' has no palette at all). Palette x 4 (x4=True) as the
    converter, so 001 reproduces the glb's textures. listed: material names decoded with the FSH's listed !pal
    instead of their attached palette (the converter's TR2 001 'background/0/ga00' exception, see LISTED_PAL)."""
    d,offs=parts(d); out={}
    e0=entries(d,offs[0],offs[1])[0]
    o0=next(o for _nm,o in fsh.parse(d,e0[0]) if d[o]==0x7b)
    default=shape_rgba(d,o0,e0[0],e0[1],x4,with_pal=True)[1]
    def fshdir(b,end,name,path):
        if d[b:b+4]!=b'SHPI': return
        for i,(nm,o) in enumerate(fsh.parse(d,b)):
            if d[o]!=0x7b: continue                  # palettes (0x22, 0x24)
            k=name+'/'+nm.decode('latin1').rstrip(' \0')
            if k in out: k+='@%d'%i
            if k in listed and fsh.gpal(d,b,x4) is not None:
                w,h=struct.unpack_from('<2H',d,o+4); pal=fsh.gpal(d,b,x4)
                px=np.frombuffer(d,np.uint8,w*h,o+16).reshape(h,w)
                a=np.zeros(px.shape+(4,),np.uint8); a[...,:3]=pal[px]; a[...,3]=np.where(px==255,0,255)
                a[a[...,3]==0,:3]=0
                out[k]=(a,'%s:%s (listed !pal)'%(path,nm.decode('latin1')))
            else: out[k]=(shape_rgba(d,o,b,end,x4,default),'%s:%s'%(path,nm.decode('latin1')))
    for p,pre in TEXTURE_PARTS.items():
        for i,e in enumerate(entries(d,offs[p],offs[p+1])):
            if e is None: continue
            if p==3:
                sub=entries(d,e[0],e[1]) if d[e[0]:e[0]+4]==b'wwww' else []
                if len(sub)>1 and sub[1]: fshdir(sub[1][0],sub[1][1],'%s/%d/0/assets'%(pre,i),'p3/%d/1'%i)
            else: fshdir(e[0],e[1],'%s/%d'%(pre,i),'p%d/%d'%(p,i))
    return out

# Painted shadows (docs/FORMATS.md "Painted shadows"): the game paints the shadow of a roof (bridge, arch, tunnel) into
# the road and walls under it, as a darker copy of the open texture. painted_shadows.json (next to this file; made by
# `track_glb.py shadows`, reviewed by hand, names and numbers only) lists per FAM file name the dark copies and their
# bright twins; textures_export / textures_check / the track glb (track_glb.py export) give a listed dark copy the
# bright twin's picture, so a renderer with real light and shadow does the darkening itself. An entry with "keep"
# (reason) keeps its painted copy (long tunnels: AL1, AL3, CL2, where the dark walls need the dark road).
SHADOWS_PATH=os.path.join(os.path.dirname(os.path.abspath(__file__)),'painted_shadows.json')
# Painted sides (docs/FORMATS.md "Painted shadows"): sun and shade painted into the open road's walls and verges, the same
# picture once bright and once dark. painted_sides.json is chosen by hand, no command writes it: per track (one list for
# the FAMs named in its "fams") the pairs treated like the above, and those looked at and left alone ("rejected").
SIDES_PATH=os.path.join(os.path.dirname(os.path.abspath(__file__)),'painted_sides.json')

def side_entries(fam_name,path=SIDES_PATH):
    """the entries of painted_sides.json for a FAM file name, rejected ones included; [] without a list or entry"""
    if not path or not os.path.exists(path): return []
    js=json.load(open(path,encoding='utf-8'))
    track,_,v=os.path.basename(fam_name).upper().split('.')[0].partition('_')
    return js['tracks'].get(track,[]) if v in js['fams'] else []

def shadow_pairs(fam_name,path=SHADOWS_PATH,sides=SIDES_PATH):
    """{dark material: bright material} listed for a FAM file name ('CY1_001.FAM'), painted shadows and painted sides
    together; {} without a list or entry. ValueError if the lists contradict each other: a dark one listed twice (also
    against a "keep"), or a bright one that is itself listed as dark"""
    es=[]
    if path and os.path.exists(path):
        es=json.load(open(path)).get('fams',{}).get(os.path.basename(fam_name).upper(),[])
    es=es+[e for e in side_entries(fam_name,sides) if not e.get('rejected')]
    dark=[e['dark'] for e in es]
    bad=sorted({k for k in dark if dark.count(k)>1}|{e['bright'] for e in es if e['bright'] in dark})
    if bad: raise ValueError('%s: painted_shadows.json / painted_sides.json contradict each other: %s'%(
        os.path.basename(fam_name),' '.join(bad)))
    return {e['dark']:e['bright'] for e in es if not e.get('keep')}

def unpaint(tx,fam_name,path=SHADOWS_PATH,sides=SIDES_PATH):
    """textures() with every listed dark copy (shadow_pairs) replaced by its bright twin's picture (a new dict)"""
    out=dict(tx)
    for dk,bk in shadow_pairs(fam_name,path,sides).items():
        if dk in tx and bk in tx: out[dk]=(tx[bk][0],'%s (bright twin of the painted shadow %s)'%(tx[bk][1],tx[dk][1]))
    return out

def texture_file(name):
    """PNG file name of a glb material name: '/' -> '_' (background/1/A000 -> background_1_A000.png)"""
    return name.replace('/','_')+'.png'

def textures_export(fam_path,out_dir):
    """every texture as <out_dir>/<texture_file>.png plus <out_dir>/map.json {source, palette, painted_shadows,
    textures: {material name: {file, size, fam}}}; listed painted shadows get their bright twin (unpaint). Returns
    (map.json path, map)."""
    tx=unpaint(textures(open(fam_path,'rb').read()),fam_path); os.makedirs(out_dir,exist_ok=True)
    files={}; js={'source':os.path.basename(fam_path).upper(),'palette':'6-bit x 4 (as the converter)',
                 'transparent':'palette index 255: alpha 0, colour black',
                 'painted_shadows':shadow_pairs(fam_path),'textures':{}}
    for k,(a,src) in sorted(tx.items()):
        fn=texture_file(k)
        assert fn.lower() not in files,(k,files.get(fn.lower()))   # case-insensitive file systems
        files[fn.lower()]=k
        Image.fromarray(a).save(os.path.join(out_dir,fn))
        js['textures'][k]={'file':fn,'size':[a.shape[1],a.shape[0]],'fam':src}
    jp=os.path.join(out_dir,'map.json'); json.dump(js,open(jp,'w'),indent=1)
    return jp,js

def glb_textures(glb_path):
    """{material name: RGBA array} of the base colour textures embedded in a glb (the converter's track model)"""
    import io
    d=open(glb_path,'rb').read(); n=struct.unpack_from('<I',d,12)[0]; j=json.loads(d[20:20+n]); b0=20+n+8
    out={}
    for m in j.get('materials',[]):
        ti=m.get('pbrMetallicRoughness',{}).get('baseColorTexture',{}).get('index')
        if ti is None: continue
        bv=j['bufferViews'][j['images'][j['textures'][ti]['source']]['bufferView']]; o=b0+bv.get('byteOffset',0)
        out[m['name']]=np.array(Image.open(io.BytesIO(d[o:o+bv['byteLength']])).convert('RGBA'))
    return out

def textures_check(fam_path,glb_path):
    """compare textures() of a FAM (the converter's 001; listed painted shadows unpainted, as track_glb.py export
    embeds them) with a glb's embedded textures. -> dict: same (pixel
    identical, RGB compared where opaque), differ [(name, max, mean, pixels)], alpha [names with another
    transparency mask], size [(name, fam w x h, glb w x h)], missing [glb materials the FAM has no texture for]"""
    tx=unpaint(textures(open(fam_path,'rb').read()),fam_path); g=glb_textures(glb_path)
    r={'same':[],'differ':[],'alpha':[],'size':[],'missing':[],'glb':len(g),'fam':len(tx)}
    for k,ga in sorted(g.items()):
        if k not in tx: r['missing'].append(k); continue
        a=tx[k][0]
        if a.shape!=ga.shape: r['size'].append((k,a.shape[1::-1],ga.shape[1::-1])); continue
        op=a[...,3]>0
        if (op!=(ga[...,3]>0)).any(): r['alpha'].append(k)
        dd=np.abs(a[...,:3].astype(int)-ga[...,:3].astype(int))[op&(ga[...,3]>0)]
        if dd.size==0 or dd.max()==0: r['same'].append(k)
        else: r['differ'].append((k,int(dd.max()),round(float(dd.mean()),2),int((dd.max(1)>0).sum())))
    return r

def animated(t):
    """animated prop descriptions of a parsed TRI (tri.parse; flag bit 2): list of {descr, type, texture,
    frames, delay, width, height, props}; props = indices of the placed props using it (description index
    modulo the count, as tri.py / the converter). The game (EXE 0x595f6) draws texture slot
    texture + (clock // delay) % frames, clock = the 60 Hz race clock [0x65c94], the same for every prop."""
    n=len(t['prop_descr']); out=[]
    for i,ds in enumerate(t['prop_descr']):
        if not ds['flags']&4: continue
        out.append({'descr':i,'type':ds['type'],'texture':ds['texture'],'frames':ds['frames'],'delay':ds['delay'],
                    'width':ds['width'],'height':ds['height'],
                    'props':[k for k,p in enumerate(t['props']) if p['descr']%n==i]})
    return out

def anim_export(tri_path,fam_path,out_dir):
    """frames of the animated props as <out_dir>/<T>_anim_<slot>.png and <T>_anim.json (NFSSE Reloaded)"""
    import tri
    t=tri.parse(open(tri_path,'rb').read()); name=os.path.basename(tri_path).split('.')[0].upper()
    ob=objects(open(fam_path,'rb').read()); os.makedirs(out_dir,exist_ok=True)
    js={'source':os.path.basename(fam_path).upper(),'clock_hz':60,
        'rule':'frame = (clock // delay) % frames, texture slot = texture + frame (EXE 0x595f6)','anim':[]}
    for a in animated(t):
        a['files']=[]
        for k in range(a['frames']):
            s=a['texture']+k
            if s not in ob: a['files'].append(None); continue
            fn='%s_anim_%02d.png'%(name,s)
            object_image(*ob[s]).save(os.path.join(out_dir,fn)); a['files'].append(fn)
        js['anim'].append(a)
    jp=os.path.join(out_dir,'%s_anim.json'%name)
    json.dump(js,open(jp,'w'),indent=1)
    return jp,js

def main(a):
    if len(a)>=4 and a[0]=='anim':
        jp,js=anim_export(a[1],a[2],a[3])
        for e in js['anim']:
            print(' descr %2d slot %2d %d frames x %2d ticks (%5.3f s) %5.1f x %4.1f m %3d placed  %s'%(
                e['descr'],e['texture'],e['frames'],e['delay'],e['delay']/60,e['width'],e['height'],len(e['props']),
                ' '.join(f or '-' for f in e['files'])))
        print(jp,len(js['anim']),'animated descriptions')
    elif len(a)>=3 and a[0]=='textures':
        jp,js=textures_export(a[1],a[2])
        print(jp,len(js['textures']),'textures')
    elif len(a)>=3 and a[0]=='texcheck':
        r=textures_check(a[1],a[2])
        print('%s: glb %d materials, FAM %d textures: %d pixel-identical, %d differ, %d other alpha, %d other size, '
              '%d not in the FAM'%(os.path.basename(a[2]),r['glb'],r['fam'],len(r['same']),len(r['differ']),
                                   len(r['alpha']),len(r['size']),len(r['missing'])))
        for x in r['differ']: print('  differ  %s max %d mean %.2f, %d px'%x)
        for x in r['alpha']: print('  alpha   %s'%x)
        for x in r['size']: print('  size    %s FAM %s glb %s'%x)
        for x in r['missing']: print('  missing %s'%x)
        sys.exit(1 if r['differ'] or r['alpha'] or r['size'] else 0)
    elif len(a)>=2 and a[0]=='objects':
        for s,(d,o,b) in sorted(objects(open(a[1],'rb').read()).items()):
            print(' slot %2d  %3d x %3d'%((s,)+struct.unpack_from('<2H',d,o+4)))
    elif len(a)>=2 and a[0] in('horizon','info'):
        d=open(a[1],'rb').read(); name=os.path.basename(a[1]).upper()
        img,info=horizon(d); info['source']=name
        info['span_deg']=180.0 if name[:3] in RING else info['width']*360.0/PX_PER_TURN
        info['mirror']=name[:3] in MIRRORED
        if a[0]=='horizon':
            os.makedirs(os.path.dirname(os.path.abspath(a[2])),exist_ok=True)
            img.save(a[2])
            js=a[2].rsplit('.',1)[0]+'.json'; json.dump(info,open(js,'w'),indent=1)
            print(a[2],'%dx%d'%img.size,'horizon row',info['horizon_row'],'span %g deg'%info['span_deg'],
                  'mirror' if info['mirror'] else '','transparent px',info['transparent_pixels'])
        else:
            d,offs=parts(d)
            for i in range(len(offs)-1): print(' part %d  %7d bytes  %s'%(i,offs[i+1]-offs[i],d[offs[i]:offs[i]+4]))
            print(info)
    else: print(__doc__)

if __name__=='__main__': main(sys.argv[1:])
