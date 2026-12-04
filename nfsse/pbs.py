"""PBS car specs (SIMDATA/CARSPECS/*.PBS): decode, field map, JSON export and rebuild.

A PBS file is EA Huffman (0x30fb) packed; unpacked it is 1912 bytes of little-endian 32-bit
values, most of them 16.16 fixed point, plus two 512-byte grip curves. Loader: code 0x50d50. It sums
bytes 0..0x757 and compares the sum with the u32 at 0x774; on a mismatch it sets the drivetrain
efficiency 0x03c to 0 (the car loses its drive). The physics is described in docs/EXE.md "Car physics".

Notes give the code that reads a field. Names with '?' are not confirmed in the code.

  python3 pbs.py export <dir with *.PBS> <out dir>     one JSON per car
  python3 pbs.py build  <car.json> <out.PBS>           RefPack packed, checksum fixed
"""
import struct,json,os,sys,glob
import qfs

SIZE=0x778
SUM_END=0x758          # checksum covers bytes 0..0x757 (not the last 0x1c bytes of the rear curve)
CHECK=0x774

# offset: (name, kind, note)   kind: fx = 16.16 fixed, int = plain int32, fx[n]/int[n], pair[n], bytes[n]
FIELDS={
 0x000:('mass_front','fx','kg on the front axle; init 0x3fba6'),
 0x004:('mass_rear','fx','kg on the rear axle; init 0x3fbc0'),
 0x008:('mass','fx','total kg'),
 0x00c:('inv_mass_front','int','65536/mass_front'),
 0x010:('inv_mass_rear','int','65536/mass_rear'),
 0x014:('inv_mass','int','65536/mass (= 1/mass as 16.16, truncated: Viper 41 for 41.56); torque table conversion 0x18990, load shares 0x3fba6, drag'),
 0x018:('front_drive','fx','share of the drive force on the front axle (0x40ab7)'),
 0x01c:('brake_front','fx','share of the brake force on the front axle (0x40b13)'),
 0x020:('brake_rear','fx','1 - brake_front'),
 0x024:('weight_transfer','fx','CG height-like: x 1/wheelbase x longitudinal accel moves grip (0x40f80); x1.5 in rally mode'),
 0x028:('brake_max_low','fx','max longitudinal sum while braking (pedal > 100) below 26.8 m/s, before the 1/drive_scale step (0x40ede); /2 in rally mode'),
 0x02c:('brake_max_high','fx','same above 26.8 m/s (0x40eea); /2 in rally mode'),
 0x030:('unk_030','fx',''),
 0x034:('drag','fx','aero drag: accel = drag/mass x surface x floor(v)^2 (0x3f2a2); scaled by 1/mass in place at init'),
 0x038:('top_speed','fx','m/s; above it the resistance is raised to the drive force (0x40cf0)'),
 0x03c:('efficiency','fx','drivetrain efficiency (0x18990); zeroed on checksum failure; x248/256 with the automatic gearbox, x1.2/1.3 in rally mode'),
 0x040:('wheelbase','fx','m'),
 0x044:('inv_wheelbase','fx','1/wheelbase'),
 0x048:('unk_048','fx','? track width'),
 0x04c:('inv_048','fx','1/unk_048'),
 0x050:('unk_050','fx','0.5 for every car'),
 0x054:('rpm_per_mps','fx','engine rpm per m/s at gear ratio 1 (0x3eabd)'),
 0x058:('gear_count','int','R + N + forward gears'),
 0x05c:('final_drive','fx','torque table conversion 0x18990'),
 0x060:('wheel_radius','fx','m'),
 0x064:('inv_wheel_radius','fx','1/wheel_radius (0x18990)'),
 0x068:('gear_ratio','fx[8]','R, N, 1..6 (unused slots hold garbage); car gear -2 = R, -1 = N, 0 = 1st'),
 0x088:('torque_points','int','entries in the torque table'),
 0x08c:('unk_08c','fx',''),
 0x090:('unk_090','fx',''),
 0x094:('unk_094','fx',''),
 0x098:('unk_098','fx',''),
 0x09c:('unk_09c','fx',''),
 0x0a0:('unk_0a0','fx',''),
 0x0a4:('slip_cap','fx','max slip angle, 256 = full circle (31.9 = 44.9 deg) (0x3f879)'),
 0x0a8:('unk_0a8','int','45 for every car'),
 0x0ac:('redline','int','rpm; tachometer 0x2fc51, engine 0x3eee2'),
 0x0b0:('idle','int','rpm (0x3eb25)'),
 0x0b4:('torque','pair[51]','(rpm, torque) in 200 rpm steps, no interpolation (0x18a04); converted at load'),
 0x294:('shift_rpm','int[7]','automatic: upshift above this road rpm, per forward gear from 1st (0x188e3); downshift when the gear below would run under 15/16 of its value (0x18956); entry 1 - 500 = rpm limit of wheelspin (0x3f114)'),
 0x2b0:('gear_torque','int[8]','torque factor per gear R, N, 1.., 256 = 1.0 (0x3efa8)'),
 0x2d0:('yaw_inertia_k','fx','init 0x3fe01'),
 0x2d4:('roll_gain','fx','visual body roll from lateral accel (0x41292)'),
 0x2d8:('pitch_gain','fx','visual body pitch from longitudinal accel (0x412c0)'),
 0x2dc:('grip_front','fx','axle grip limit = 9.81 x load share x this (init 0x3fc63), in the tyre force unit (x drive_scale/256); /2 in rally mode'),
 0x2e0:('grip_rear','fx','same for the rear axle (0x3fc9a); /2 in rally mode'),
 0x2e4:('length','fx','? m, copied to car +0x78'),
 0x2e8:('width','fx','? m, copied to car +0x7c'),
 0x2ec:('unk_2ec','int','keys: centring towards the look-ahead angle below this x floor(v) (0x4843b; that angle is in effect 0)'),
 0x2f0:('steer_table','int[7]','constant 1,1,2,2,4,8,16'),
 0x300:('steer_step_kbd','int','keyboard steering base step, units of 1/256 circle per tick (0x4840b, EXE.md Steering input)'),
 0x30c:('unk_30c','fx','keyboard steering speed factor: step x min(this - min(floor|v| x 0x310, 1.5), 1.6) (0x4847a)'),
 0x310:('unk_310','int','keyboard steering: factor per m/s, 16.16 (2621 = 0.04, 0x48466); 0x314/0x318 (no field): shift counts towards / away from the centre'),
 0x31c:('lat_max','fx','max total lateral accel, m/s^2 (0x40f52)'),
 0x320:('unk_320','int','/2 in rally mode'),
 0x324:('inv_320','int','65536/unk_320'),
 0x328:('drive_scale','int','tyre force unit: engine force x (this >> 6)/4 (0x3f064); /2 in rally mode'),
 0x32c:('inv_drive_scale','int','65536/drive_scale: the longitudinal sum of the axle forces x this/256 gives the acceleration (0x40ff6)'),
 0x330:('unk_330','int',''),
 0x334:('unk_334','fx','0/1: the car has ABS (car +0x492, with the player option; no wheel lock, 0x3f89a)'),
 0x338:('unk_338','fx','0/1: the car has traction control (car +0x48e, with the player option; 0x40a81, 0x3f655)'),
 0x33c:('throttle_rise','int','throttle pedal per tick while the key is held, pedal 0..255 (0x48617)'),
 0x340:('throttle_fall','int','throttle pedal per tick after release (0x48637)'),
 0x344:('brake_rise_low','int','brake pedal per tick x 1.25 below pedal 144 (0x48678)'),
 0x348:('brake_rise_high','int','brake pedal per tick x 1.25 from pedal 144 (0x48699)'),
 0x34c:('brake_fall_low','int','brake pedal release per tick below pedal 144 (0x486de)'),
 0x350:('brake_fall_high','int','brake pedal release per tick from pedal 144 (0x486ec)'),
 0x354:('shift_ticks','int','ticks the clutch stays open on a gear change (0x3ea73); N -> D one more (0x48813), manual downshift half (0x4886a)'),
 0x358:('rev_drop_free','int','rpm drop per tick, clutch open, no throttle (0x3eb3c)'),
 0x35c:('rev_rise_free','int','rpm rise per tick at full throttle, clutch open (0x3ebfc)'),
 0x360:('rev_drop','int','rpm drop per tick in gear (0x3ec6d)'),
 0x364:('rev_rise','int','rpm rise per tick in gear (0x3ecb0)'),
 0x368:('engine_brake','int','engine braking per rpm over the limit (0x3eebf)'),
 0x36c:('menu_36c','fx','cockpit eye height in metres: offset y of camera modes 0 and 10 (0x147b2)'),
 0x370:('menu_370','int','cockpit projection centre: view record 0 y = trunc((v - 108) x 480 / 200) at 640x480, centre row 240 + y (0x147e6 ... 0x14855)'),
 0x374:('curve_front','bytes[512]','front lateral grip by slip angle, 0x80 = 1.0, index = slip/45 deg x 512 (0x3f959)'),
 0x574:('curve_rear','bytes[512]','rear curve; rally mode copies the front curve over it'),
}

def unpack(b):
    d=qfs.decode(b) if b[1:2]==b'\xfb' else b
    assert len(d)==SIZE, hex(len(d)); return d

def checksum(d): return sum(d[:SUM_END])

def _fx(v): return v/65536

def _n(kind): return int(kind[kind.index('[')+1:-1])

def parse(d):
    """dict name -> value (floats for fx). Raw bytes are kept under '_raw' so build() is lossless."""
    out={'_raw':d.hex(),'_checksum_ok':checksum(d)==struct.unpack_from('<I',d,CHECK)[0]}
    for off,(name,kind,_) in FIELDS.items():
        if kind=='fx': out[name]=_fx(struct.unpack_from('<i',d,off)[0])
        elif kind=='int': out[name]=struct.unpack_from('<i',d,off)[0]
        elif kind.startswith('fx['): out[name]=[_fx(v) for v in struct.unpack_from('<%di'%_n(kind),d,off)]
        elif kind.startswith('int['): out[name]=list(struct.unpack_from('<%di'%_n(kind),d,off))
        elif kind.startswith('bytes['): out[name]=list(d[off:off+_n(kind)])
        elif kind.startswith('pair['):
            n=struct.unpack_from('<i',d,0x88)[0]
            v=struct.unpack_from('<%di'%(2*n),d,off); out[name]=[list(v[i:i+2]) for i in range(0,2*n,2)]
    out['gear_ratio']=out['gear_ratio'][:out['gear_count']]
    out['gear_torque']=out['gear_torque'][:out['gear_count']]
    out['shift_rpm']=out['shift_rpm'][:max(out['gear_count']-3,0)]     # the top gear has no entry
    return out

def build(car):
    """Apply the (possibly edited) values of a parse() dict onto its raw bytes; fix checksum."""
    d=bytearray(bytes.fromhex(car['_raw']))
    def put_fx(off,v): struct.pack_into('<i',d,off,int(round(v*65536)))
    for off,(name,kind,_) in FIELDS.items():
        if name not in car: continue
        v=car[name]
        if kind=='fx': put_fx(off,v)
        elif kind=='int': struct.pack_into('<i',d,off,int(v))
        elif kind.startswith('fx['):
            for i,x in enumerate(v): put_fx(off+4*i,x)
        elif kind.startswith('int['):
            for i,x in enumerate(v): struct.pack_into('<i',d,off+4*i,int(x))
        elif kind.startswith('bytes['):
            d[off:off+len(v)]=bytes(max(0,min(255,int(x))) for x in v)
        elif kind.startswith('pair['):
            for i,(r,t) in enumerate(v): struct.pack_into('<ii',d,off+8*i,int(r),int(t))
    # keep the derived reciprocals consistent, but only where the base value was edited
    # (the originals are rounded differently, an untouched car must rebuild byte-identical)
    orig=parse(bytes.fromhex(car['_raw']))
    for base,off in (('mass_front',0x00c),('mass_rear',0x010),('mass',0x014)):
        if car[base]!=orig[base]: struct.pack_into('<i',d,off,int(65536/car[base]))
    for base,off in (('wheelbase',0x044),('wheel_radius',0x064)):
        if car[base]!=orig[base]: put_fx(off,1/car[base])
    for base,off in (('drive_scale',0x32c),('unk_320',0x324)):
        if car[base]!=orig[base]: struct.pack_into('<i',d,off,int(65536/car[base]))
    if car['brake_front']!=orig['brake_front']: put_fx(0x020,1-car['brake_front'])
    struct.pack_into('<I',d,CHECK,checksum(d))
    return bytes(d)

def main(a):
    if a and a[0]=='export':
        files=sorted(glob.glob(os.path.join(a[1],'*.PBS')))
        if not files: sys.exit(f'no *.PBS files in {a[1]} (they are on the CD only: SIMDATA/CARSPECS)')
        os.makedirs(a[2],exist_ok=True)
        for f in files:
            car=parse(unpack(open(f,'rb').read()))
            car['_name']=os.path.basename(f)[:-4]
            assert build(car)==bytes.fromhex(car['_raw']), f   # round trip must be lossless
            json.dump(car,open(os.path.join(a[2],car['_name']+'.json'),'w'),indent=1)
            print(car['_name'],'ok' if car['_checksum_ok'] else 'CHECKSUM MISMATCH')
    elif a and a[0]=='build':
        out=build(json.load(open(a[1])))
        open(a[2],'wb').write(qfs.pack(out)); print(a[2],len(out),'bytes, checksum',hex(checksum(out)))
    else: print(__doc__)

if __name__=='__main__': main(sys.argv[1:])
