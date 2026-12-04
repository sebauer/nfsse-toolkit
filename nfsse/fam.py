"""Track texture families (SIMDATA/?TRACKFM/<track>_*.FAM): container reader, horizon export.

A FAM is a 'wwww' container (count u32, absolute u32 offsets) of four parts; part 2 is an FSH with
'!pal' and 'horz', the horizon picture (8-bit, 640 wide on the open roads). Format: docs/FORMATS.md "Track texture
families"; how the game draws the horizon: docs/EXE.md "Horizon".

  python3 fam.py horizon <track.FAM> <out.png>   horizon as PNG plus <out>.json with the values
                                                 NFSSE Reloaded needs (its tracks/<T>/<T>_horizon.png)
  python3 fam.py info    <track.FAM>             parts and the horizon shape

The JSON holds: horizon_row = the image row that lies on the true horizon (the shape's y centre,
header +0x0a; the game puts this row on the projected horizon line, EXE 0x4a91e), span_deg = the
heading range one image width covers (image x 0 = heading 0 = the TRI's +z), and mirror = the EXE's
per-track flag (table +0x80) that draws every second image width mirrored.
"""
import struct,json,os,sys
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

def main(a):
    if len(a)>=2 and a[0] in('horizon','info'):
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
