"""Track texture families (SIMDATA/?TRACKFM/<track>_*.FAM): container reader, horizon export.

A FAM is a 'wwww' container (count u32, absolute u32 offsets) of four parts; part 2 is an FSH with
'!pal' and 'horz', the horizon picture (8-bit, 640 wide on the open roads). Format: docs/FORMATS.md "Track texture
families"; how the game draws the horizon: docs/EXE.md "Horizon".

  python3 fam.py horizon <track.FAM> <out.png>   horizon as PNG plus <out>.json with the values
                                                 NFSSE Reloaded needs (its tracks/<T>/<T>_horizon.png)
  python3 fam.py info    <track.FAM>             parts and the horizon shape
  python3 fam.py objects <track.FAM>             roadside object texture slots and sizes
  python3 fam.py anim    <track.TRI> <track.FAM> <dir>
                                                 frames of the animated props (TRI description flag bit 2) as
                                                 <dir>/<T>_anim_<slot>.png plus <T>_anim.json (NFSSE Reloaded's
                                                 tracks/<T>/; docs/EXE.md "Animated props")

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

def object_image(d,o,base):
    """RGBA PIL image of an object sprite (index 255 transparent). The palette: an attached 0x22 block, a
    listed '!pal'/'!PAL', or else an unlisted 0x22 block right behind the FSH directory (FORMATS.md).
    Transparent pixels are black, as in the converter's glb (their palette colour would bleed into the mipmaps)."""
    try: rgba=np.array(fsh.image(d,o,base)[0])
    except TypeError:                                 # fsh.image found no palette
        n=struct.unpack_from('<I',d,base+8)[0]; p=base+16+8*n
        assert d[p]==0x22,hex(d[p])
        w,h=struct.unpack_from('<2H',d,o+4)
        px=np.frombuffer(d,np.uint8,w*h,o+16).reshape(h,w); pal=fsh.palblock(d,p)
        rgba=np.zeros((h,w,4),np.uint8); rgba[...,:3]=pal[px]; rgba[...,3]=np.where(px==255,0,255)
    rgba[rgba[...,3]==0,:3]=0
    return Image.fromarray(rgba)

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
