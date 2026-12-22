"""TRI track files (SIMDATA/MISC/<track>.TRI): reader for the "virtual road", JSON export.

Only what the car physics needs is read: the header, the road node table and the props. The game loads the
node table unchanged into its segment table [0x57430] (36 bytes per node, car +0x48 = node index), so
the offsets below are also the offsets the code uses. Format: docs/FORMATS.md "TRI track files";
code sites: docs/EXE.md "Car physics" and "Track data used by the physics".

Coordinates are the game's: x to the right of the start direction, y up, z forward (left-handed),
metres as 16.16 fixed point. Angles are 14-bit (0x4000 = full circle); the game shifts them left by
10 to its 2^24 angle unit.

  python3 tri.py export <track.TRI> <out.json>     virtual road as JSON (nfsse-reloaded's gamedata/tracks/<T>/<T>_road.json)
  python3 tri.py info   <track.TRI>                header and value statistics
"""
import struct,json,math,os,sys

RESOURCE_ID=0x11
HEADER=0x2c            # header size; the 600-entry chunk offset table follows
MAX_CHUNKS=600
NODES=0x98c            # node table: HEADER + 600*4
NODE=36
MAX_NODES=2400         # 4 per chunk
CHUNK=0x120            # size of one terrain chunk (not read here)
AI=NODES+MAX_NODES*NODE   # 600 3-byte records behind the node table (FORMATS.md: AI speeds?, not interpreted here)
PROPS=AI+600*3         # behind the node table and the 600 3-byte records: prop header
PROP=16                # prop description and placed prop: 16 bytes each

def _a14(v):
    """14-bit angle as signed radians (-pi..pi), the way the game normalises it (0x40747)."""
    v&=0x3fff
    if v>0x2000: v-=0x4000
    return v*2*math.pi/0x4000

def parse(d):
    """Header and the used road nodes of a TRI file."""
    rid,loop,chunks,unk=struct.unpack_from('<IHIH',d,0)
    if rid!=RESOURCE_ID: raise ValueError('not a TRI file (id %#x)'%rid)
    if not 0<chunks<=MAX_CHUNKS: raise ValueError('bad chunk count %d'%chunks)
    out={'closed':loop!=0,'loop_chunk':loop,'chunks':chunks,'unk_0a':unk,
         'origin':[v/65536 for v in struct.unpack_from('<3i',d,0x0c)],
         'chunks_size':struct.unpack_from('<I',d,0x24)[0],
         'fence_texture':struct.unpack_from('<I',d,0x28)[0]}
    nodes=[]
    for i in range(chunks*4):
        o=NODES+i*NODE
        lv,rv,lb,rb,lanes,fence,shoulder,mode=d[o:o+8]
        x,y,z=struct.unpack_from('<3i',d,o+8)
        slope,slant,ori,police=struct.unpack_from('<4H',d,o+0x14)
        nx,ny,nz,pad=struct.unpack_from('<3hH',d,o+0x1c)
        nodes.append({
            'pos':[x/65536,y/65536,z/65536],
            'heading':_a14(ori),            # 0 = +z, positive towards +x (to the right)
            'slope':_a14(slope),            # positive = uphill
            'slant':_a14(slant),            # bank; positive = right side lower
            'right':[nx/32768,ny/32768,nz/32768],   # unit vector to the right side, tilted with the bank
            'verge':[lv/8,rv/8],            # left, right: road edge, the shoulder surface starts beyond it
            'barrier':[lb/8,rb/8],          # left, right: invisible wall
            'lanes':[lanes>>4,lanes&15],    # ? oncoming, own direction (not checked in the EXE)
            'fence':[fence>>4,fence&15],    # left, right: wall type for the collision (0 = hard wall sound)
            'surface':[shoulder>>4,shoulder&15],    # left, right shoulder: index into the surface table 0x4cc00
            'mode':mode,                    # "track type" / item mode (tunnel, cobbles, ...)
            'police':police,
            'raw_angles':[slope,slant,ori],
        })
    out['nodes']=nodes
    # the 3-byte records behind the node table, one per used chunk (the indexing by chunk is inferred from the data:
    # the records past the chunk count hold (20, 18, 16) in 15 of the 17 files); raw bytes, meaning not checked
    out['ai_speed']=[tuple(d[AI+3*i:AI+3*i+3]) for i in range(chunks)]
    out['prop_descr'],out['props']=_props(d)
    return out

def _props(d):
    """Roadside objects ('SJBO' block). The game keeps the file in memory and reads them in place:
    descriptions at [0x5bb84], placed props at [0x5bb94] (0x1ebf4, 0x4f9c2). The placed list is sorted by
    node and ends with node -1; positions are 8.8 metres relative to the node, in world axes."""
    ndescr,nprops,tag=struct.unpack_from('<II4s',d,PROPS)
    if tag!=b'SJBO': return [],[]
    o=PROPS+20
    descr=[]
    for i in range(ndescr):
        flags,typ=d[o],d[o+1]
        w,w2,h=struct.unpack_from('<3i',d,o+4)
        # type 1 = 3D model, 4 = bitmap, 6 = two-sided bitmap; width +4, height +0xc (bitmaps only)
        e={'flags':flags,'type':typ,'width':w/65536 if typ!=1 else 0.0,
           'height':h/65536 if typ!=1 else 0.0,
           # texture slot of the sprite (+2; +3 = the second side of a two-sided bitmap); the byte is
           # slot * 4, its low bits pick the LOD copy at draw time (EXE 0x5961b)
           'texture':d[o+2]>>2,'texture2':d[o+3]>>2}
        if flags&4:   # animated (EXE 0x595f6): +8 frame count, +9 clock ticks (60 Hz) per frame
            e['frames'],e['delay']=d[o+8],d[o+9]
        descr.append(e)
        o+=PROP
    props=[]
    for i in range(nprops):
        node,di,rot=struct.unpack_from('<iBB',d,o)
        if node<0: break
        x,y,z=struct.unpack_from('<3h',d,o+0xa)
        props.append({'node':node,'descr':di,'rotation':rot,'offset':[x/256,y/256,z/256]})
        o+=PROP
    return descr,props

def road_json(t,name):
    """Compact JSON for NFSSE Reloaded: one array per field, index = node."""
    n=t['nodes']
    r=lambda v,k=4: round(v,k)
    return {'_name':name,'_format':'nfsse virtual road 1','closed':t['closed'],'count':len(n),
        '_axes':'TRI coordinates: x right, y up, z forward (left-handed), metres; angles in radians: '
                'heading 0 = +z, positive towards +x; slope positive = uphill; slant positive = right side lower',
        'x':[r(p['pos'][0]) for p in n],'y':[r(p['pos'][1]) for p in n],'z':[r(p['pos'][2]) for p in n],
        'heading':[r(p['heading'],6) for p in n],'slope':[r(p['slope'],6) for p in n],
        'slant':[r(p['slant'],6) for p in n],
        'right_x':[r(p['right'][0],5) for p in n],'right_y':[r(p['right'][1],5) for p in n],
        'right_z':[r(p['right'][2],5) for p in n],
        'verge_l':[p['verge'][0] for p in n],'verge_r':[p['verge'][1] for p in n],
        'barrier_l':[p['barrier'][0] for p in n],'barrier_r':[p['barrier'][1] for p in n],
        'surface_l':[p['surface'][0] for p in n],'surface_r':[p['surface'][1] for p in n],
        'fence_l':[p['fence'][0] for p in n],'fence_r':[p['fence'][1] for p in n],
        'mode':[p['mode'] for p in n],
        'lanes_l':[p['lanes'][0] for p in n],'lanes_r':[p['lanes'][1] for p in n],
        # roadside objects; prop index = the converter's glb node prop_<index>
        'prop_node':[p['node'] for p in t['props']],
        'prop_type':[_descr(t,p)['type'] for p in t['props']],
        'prop_rotation':[p['rotation'] for p in t['props']],    # 1/256 circle, relative to the node
        'prop_x':[p['offset'][0] for p in t['props']],'prop_y':[p['offset'][1] for p in t['props']],
        'prop_z':[p['offset'][2] for p in t['props']],
        'prop_width':[r(_descr(t,p)['width']) for p in t['props']],
        'prop_height':[r(_descr(t,p)['height']) for p in t['props']],
        # raw u8 of the 3-byte records behind the node table, index = chunk (node // 4); order, meaning and units
        # not checked (FORMATS.md "AI speed records ?")
        'ai_speed_0':[a[0] for a in t['ai_speed']],'ai_speed_1':[a[1] for a in t['ai_speed']],
        'ai_speed_2':[a[2] for a in t['ai_speed']]}

def _descr(t,p):
    """Description of a placed prop. The game indexes the table without a check; a few entries point
    past its end, taken modulo the count here (as the converter does)."""
    return t['prop_descr'][p['descr']%len(t['prop_descr'])]

def check(t):
    """Consistency of the redundant fields; returns the worst deviations (used by `info`)."""
    n=t['nodes']; last=len(n) if t['closed'] else len(n)-1
    dh=ds=dr=0.0; step=[]
    for i in range(last):
        a,b=n[i],n[(i+1)%len(n)]
        dx,dy,dz=(b['pos'][k]-a['pos'][k] for k in range(3))
        step.append(math.sqrt(dx*dx+dy*dy+dz*dz))
        w=lambda v:(v+math.pi)%(2*math.pi)-math.pi
        dh=max(dh,abs(w(math.atan2(dx,dz)-a['heading'])))
        ds=max(ds,abs(math.atan2(dy,math.hypot(dx,dz))-a['slope']))
        # right vector = (cos heading, ., -sin heading) scaled to its horizontal length
        h=math.hypot(a['right'][0],a['right'][2])
        dr=max(dr,abs(a['right'][0]-h*math.cos(a['heading'])),abs(a['right'][2]+h*math.sin(a['heading'])))
    return {'heading_vs_next_node':dh,'slope_vs_next_node':ds,'right_vs_heading':dr,
            'step_min':min(step),'step_max':max(step),'length':sum(step)}

def main(a):
    if len(a)>=2 and a[0] in('export','info'):
        t=parse(open(a[1],'rb').read()); name=os.path.basename(a[1]).rsplit('.',1)[0].upper()
        if a[0]=='export':
            os.makedirs(os.path.dirname(os.path.abspath(a[2])),exist_ok=True)
            json.dump(road_json(t,name),open(a[2],'w'),separators=(',',':'))
            print(a[2],len(t['nodes']),'nodes','closed' if t['closed'] else 'open road')
        else:
            from collections import Counter
            print({k:v for k,v in t.items() if k not in('nodes','props','prop_descr')}); print(len(t['nodes']),'nodes')
            print(len(t['props']),'props,',len(t['prop_descr']),'descriptions, types',
                  dict(Counter(_descr(t,p)['type'] for p in t['props'])))
            for k,v in check(t).items(): print(' %-22s %.4f'%(k,v))
            for k in('verge','barrier','lanes','fence','surface'):
                for s in(0,1): print(' %-8s %s'%(k,'LR'[s]),sorted(Counter(p[k][s] for p in t['nodes']).items()))
            print(' mode    ',sorted(Counter(p['mode'] for p in t['nodes']).items()))
            print(' police  ',[i for i,p in enumerate(t['nodes']) if p['police']])
            print(' slant   ',sorted(Counter(round(math.degrees(p['slant'])) for p in t['nodes']).items()))
    else: print(__doc__)

if __name__=='__main__': main(sys.argv[1:])
