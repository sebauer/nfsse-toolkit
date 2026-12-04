"""EA sound banks (SIMDATA/SOUNDBNK/*.BNK): list the slots, export them as WAV.

A bank is a table of 128 u32 slot offsets (0 = empty) followed by one 72-byte record per used slot
(a 40-byte patch header and an 'EACS' sample header) and the uncompressed PCM data. The game addresses a
sound by its slot number; a race has several banks loaded at once (car, opponent, collisions), whose
slot numbers do not overlap. Format: docs/FORMATS.md "BNK sound banks"; what the game does with the
slots: docs/EXE.md "Car sound".

  python3 bnk.py info   <file.BNK | dir>              slots, formats, loops
  python3 bnk.py export <file.BNK | dir> <out dir>    <out>/<BANK>/<BANK>_<slot>.wav and <BANK>.json

The JSON holds per slot what a player needs besides the PCM: sample rate, loop, header volume, pitch
range and detune. The WAVs carry the loop as a 'smpl' chunk as well.
"""
import struct,json,os,sys,glob

SLOTS=128
PATCH=0x28             # patch header in front of the EACS header

def parse(d):
    """-> list of slot dicts (without PCM); 'data' = (offset, byte length) clipped to the file."""
    out=[]
    offs=struct.unpack_from('<%dI'%SLOTS,d,0)
    for slot,o in enumerate(offs):
        if not o: continue
        flags,eacs,_08,rnd,base=struct.unpack_from('<5I',d,o)
        prio,_15,_16,rng,pan,vol,vol_rnd,_1b,pair,pan_rnd=struct.unpack_from('<BBbBBBBBBB',d,o+0x14)
        e=o+PATCH
        if eacs!=e or d[e:e+4]!=b'EACS': raise ValueError('slot %d: no EACS header at 0x%x'%(slot,e))
        rate,width,ch,comp,typ,n,ls,ll,doff,_1c=struct.unpack_from('<IBBBBIIIII',d,e+4)
        if comp: raise ValueError('slot %d: compression %d not supported'%(slot,comp))
        size=n*width*ch
        s={'slot':slot,'offset':o,'flags':flags,'priority':prio,
           'rate':rate,'bits':8*width,'channels':ch,'samples':n,
           'loop':ll>0,'loop_start':ls,'loop_end':min(ls+ll,n),
           'volume':vol,'volume_random':vol_rnd,'pan':pan,'pan_random':pan_rnd,
           'pitch_range':rng,'detune':base,'detune_random':rnd,'pair':pair&1,
           'data':(doff,min(size,len(d)-doff)),'truncated':doff+size>len(d)}
        out.append(s)
    return out

def pcm(d,s):
    """PCM of a slot as WAV sample data: 16 bit signed stays, 8 bit signed becomes unsigned."""
    o,n=s['data']; b=d[o:o+n]
    if s['bits']==8: b=bytes((x+128)&255 for x in b)
    return b

def wav(d,s):
    b=pcm(d,s); width=s['bits']//8; ch=s['channels']
    fmt=struct.pack('<HHIIHH',1,ch,s['rate'],s['rate']*width*ch,width*ch,s['bits'])
    chunks=b'fmt '+struct.pack('<I',len(fmt))+fmt
    if s['loop']:
        smpl=struct.pack('<9I',0,0,1000000000//s['rate'],60,0,0,0,1,0)+struct.pack('<6I',0,0,s['loop_start'],s['loop_end']-1,0,0)
        chunks+=b'smpl'+struct.pack('<I',len(smpl))+smpl
    chunks+=b'data'+struct.pack('<I',len(b))+b+(b'\0' if len(b)&1 else b'')
    return b'RIFF'+struct.pack('<I',4+len(chunks))+b'WAVE'+chunks

def files(p):
    if os.path.isdir(p):
        f=sorted(glob.glob(os.path.join(p,'*.BNK'))+glob.glob(os.path.join(p,'*.bnk')))
        if not f: sys.exit('no *.BNK files in '+p)
        return f
    return [p]

def line(s):
    lp='loop %d..%d'%(s['loop_start'],s['loop_end']) if s['loop'] else 'one-shot'
    return '  %3d  %5d Hz %2d bit %s %6d samples %5.2f s  %-17s vol %3d  range %2d  detune %d +-%d  flags 0x%x%s%s'%(
        s['slot'],s['rate'],s['bits'],'stereo' if s['channels']==2 else 'mono  ',s['samples'],s['samples']/s['rate'],lp,
        s['volume'],s['pitch_range'],s['detune'],s['detune_random'],s['flags'],
        '  pair' if s['pair'] else '','  TRUNCATED' if s['truncated'] else '')

def main(a):
    if len(a)>=2 and a[0]=='info':
        for f in files(a[1]):
            d=open(f,'rb').read(); sl=parse(d)
            print('%s  %d bytes, %d slots'%(os.path.basename(f),len(d),len(sl)))
            for s in sl: print(line(s))
    elif len(a)>=3 and a[0]=='export':
        for f in files(a[1]):
            d=open(f,'rb').read(); sl=parse(d)
            name=os.path.splitext(os.path.basename(f))[0].upper()
            out=os.path.join(a[2],name); os.makedirs(out,exist_ok=True)
            meta={'bank':name,'slots':{}}
            for s in sl:
                fn='%s_%03d.wav'%(name,s['slot'])
                open(os.path.join(out,fn),'wb').write(wav(d,s))
                m={k:v for k,v in s.items() if k not in('data','offset','slot')}
                m['file']=fn; meta['slots'][str(s['slot'])]=m
            json.dump(meta,open(os.path.join(out,name+'.json'),'w'),indent=1)
            print('%s: %d slots%s'%(name,len(sl),'  (%d truncated)'%sum(s['truncated'] for s in sl) if any(s['truncated'] for s in sl) else ''))
    else: print(__doc__)

if __name__=='__main__': main(sys.argv[1:])
