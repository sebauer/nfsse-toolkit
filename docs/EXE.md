# NFS.EXE internals and patch catalogue

Reference for the DOS executable of *The Need for Speed Special Edition* (English/German
release, `NFS_DOS.EXE` on the CD, dated 1996-06-19) and for every change `nfsse/exe.py` makes.

## Supported input executables

| SHA-256 | Source | Note |
|---|---|---|
| `7d2104a9eae01ca7b74807ab66334e3ce806d7a9ca3057a9f886932533c6f815` | CD `NFS_DOS.EXE` = clean install `NFS.EXE` | English and German installs use the same EXE; language comes from `NFS.CFG` |
| `86f80829727fd311387a69c55613a3332de4a2df27a350502d9bce1d1011df6a` | an installed copy seen in the wild | differs in one byte: file 0x607e6 (code 0x341e6, video player mode set) `push 0` → `push 8`. Origin unknown. All in-game testing so far used this variant. |
| `057de87c3b7588dd10d25d34a3c572ecf5980100d71e7efb9ab0638697536186` | DE/EN release (archive.org) | 414 bytes differ from 7d21 (video byte as 7d21), all in the network code, see below. Not tested in game. |

All three are 1,254,591 bytes. Other releases (other languages, re-releases) are untested and
are refused by the patcher.

The differing byte is the third argument of the mode-set call `0x84d74(w, h, bpp)` in the video
player `0x341a4` (320×200). `bpp = 0` means the default, 16 bpp (`0x84df1`), so the CD EXE asks for
320×200 hicolor; the 86f8 variant asks for 320×200×8, presumably a fix for cards without a
320×200×16 mode. `patcher.py` sets this byte on the CD EXE before patching, so both variants
produce byte-identical (tested) executables.

**057d** differs from 7d21 only in the network control-word consumer `0x494d0` (works on network mode `[0x7d136]`)
and a string. At `0x494ef` `mov dword [edx],0xffff87a0` became `mov dword [edx],0x7a0; or byte [edx+1],0x80` (+4
bytes); the rest of that function and the next function (`0x49574..0x49676` → `0x49578`, where one `0x87a0`
became `0x803f`) move by +4 into the padding. Two jumps inside the function (`0x494d7`, `0x494e4`), the fixup
records of that page (file `0x129b9..0x12a7b`) and the call at `0x4904e` follow the move. The string
`Keine Verbindung` (file `0xece14`) reads `Verbindung Keine`. `patcher.py` normalises its video byte too
(sha256 then `45e53d6e…`); the builds then differ from the 86f8 builds in exactly these 414 bytes. Only
`analog` touches the moved code: its consumer hook sits at `0x49558` instead of `0x49554` (chosen by the bytes).

## Layout

- DOS stub + **LE** executable (DOS4GW). LE header at file offset `0x2c80`.
- Object 1 (code): vaddr `0x10000`; file offset = `0x3c600 + v - 0x10000` (`le.cfo`).
  Slack at the end of obj1: `0xba9fd..0xbb000` (0x603 bytes, zero). `analog` uses `0xbaa80..0xbae56` and raises
  the obj1 virtual size to `0xab000` (whole last page); `0xbaa00` belongs to the disabled `extend_detail_table`.
- Object 4 (data): vaddr `0xE0000 + raw`; file offset = `0xE9600 + v - 0xE0000` (`le.dfo`).
  Virtual size `0x89a10`; the initial stack top equals it. Zero-initialised memory can be
  appended above it (`exe.add_obj4_block`).
- At runtime code is loaded at `v + 0x1E9000` (useful with the DOSBox-X debugger).
- Compiler: Watcom C/C++32 (1995). Sound library build string: `Mar 07 1996`.

### Fixups

Absolute references go through LE fixup records. **Never patch bytes that are fixup targets
or sources**: `exe.build` asserts against the fixup source set. To move a table, retarget
its fixups with `exe.relocate_target(d, old_obj4_offset, new_obj4_offset)`. Only 32-bit
target offsets can be retargeted; 16-bit ones (e.g. the detail table `0xd284`) cannot.

## Patch catalogue (`exe.build`)

Values in the left column are code vaddrs unless marked *data*.

### Resolution and video mode

| Site | Change |
|---|---|
| `0x5b9c1/0x5b9c6`, `0x2e9bc/0x2e9c1` | race mode width/height → W/H |
| `0x5ba5a` | `75 4a` → `nop nop` (accept the new mode) |
| *data* `0xf7d68 + 16*10` | VESA mode table: unused 1280×1024×15 entry → W×H×8, mode `0x22B` (1280 build only; 1024 uses the stock `0x105` entry) |
| `0x58082/0x580d6`, `0x58087/0x580db`, `0x5806d`, `0x580af`, `0x56ced`, `0x56d63` | pause menu / video mode switch back to 640×480 and restore |
| `0x1af80`, `0x1bfb4`, `0x3cf7a`, `0x3e2cc` | `je` → `nop nop`: menus/videos always switch mode |
| `0x49bd0` | `jle` → `jl` (4 KB table bound) |
| `0x2f9b0`, `0x2fac6`, `0x308d2` | `add reg,8` → `xor reg,8`: three tile loops that indexed a 640-wide table |
| `0x92ed3` | memory pool request 16 MB → 48 MB (`0x3000000`) |

The bank switch routine (`0x9d7f8`) honours the card's window granularity (`[0x1990c]`), so
real VESA cards with 4 KB granularity are fine.

### Screen layout (via `layout.L`)

The HUD keeps its original pixel size and is spread over the wider screen using the 1024×768
reference layout scaled to W×H. `L.SX = W/640`, `L.DXR = W-640`, `L.DY = H-480`. The cockpit
(rows 32..479 of the 640×480 art) is scaled uniformly by `SX` and anchored at the bottom;
`L.my(y) = CY0 + (y-32)·SX` with `CY0 = H - 448·SX` maps a 480-line cockpit y. The rows between the
HUD bar and the cockpit (32 at 1280×960, 19 at 1024×768) are filled by `cockpit.fill_top`: a dark
neutral band, a fade to the desaturated average colour of the cockpit's first row, a fade into
that row. Up to v0.9 the cockpit was stretched to rows 32..H-1 instead (`L(W, H, uniform=False)`,
vertical scale `(H-32)/448`, about 3.6 % taller than wide at 1280×960).

| Site | Meaning |
|---|---|
| `0x2d913…0x2da3e` | acceleration display (F8) groups, `+k*DXR/4` |
| `0x2dd47`, `0x2dd99` | start-light step `×SX` |
| `0x2f8ef`, `0x2f90b`, `0x2f905`, `0x31619`, `0x31bc5`, `0x300e6`, `0x2fa19`, `0x3160e`, `0x31bbb`, `0x300dc` | map and gear strip anchored bottom-right |
| `0x2fdd9…0x2fdf8` | cockpit digital speedometer |
| `0x2d345`, `0x2d37a` | cockpit bottom strip / exterior frame height |
| `0x30ea3…0x30fa7` | HUD bar value positions (group deltas) |
| `0x3194b/0x31967`, `0x31950/0x3196c` | HUD clear rectangle |
| `0x5e505…0x5ff07`, `0x7f483…` | replay bar: 1×, bottom anchored; `0x5fd11` forces the full redraw path |
| `0x67018`, `0x67044`, `0x66ba9…0x66bff` | opponent markers above cars `×SX` |
| *data* `0xe8868`, `0xe88e0` | view records (viewport/buffer rectangles) |
| *data* `0xe8c80`, `0xe8cb4` | view configs |
| *data* `0xe8edc + 12*i` | per-car cockpit render heights → `L.my` |
| (none) | rear-view mirror: its viewport comes from the cockpit's `dash` point list, not from the EXE; see `docs/FORMATS.md` (cockpit archives) |
| `0x4b0ec…0x4b1fa` | cockpit horizon quad x-guard ±1280 → ±2W (otherwise black/smeared area on the right) |

### Above 768 lines (1280×960 build)

- Column table `0x4df40` (one entry per screen column, room for 1024) is moved to a new
  obj4 block behind an enlarged stack (`grow_obj4_and_move_column_table`).
- Three polygon fillers (`0x90b30`, `0x91360`, `0xb5b50`) keep six per-scanline arrays of 768
  dwords on the stack (`esp + k*0xc00`). `stackfix.SITES` lists all 459 displacement fields;
  `stackfix.remap` rewrites them for 1024 rows. The table was generated with capstone
  (`stackfix.regen`) and is checked against the original bytes at patch time.
- Edge-table builders `0xa7814/0xa7964/0xa797a/0xa7a24`: `cmp ebx,0x300` → rows.
- Resolutions above 1024 lines would need these limits raised further.

### Asset names

Patched one letter so new files sit next to the originals:

| Site (*data*) | Original → new |
|---|---|
| `0xe0d75, 0xe0dd9, 0xe0e43…0xe0eb9` | cockpit `DH` → `D<tag>`, tickets/warnings `..H` → `..<tag>` |
| `0xe3651, 0xe3669, 0xe36ab` | `maskhi` → `maskh<tag>` (HUD FSH, blit lists) |
| `0xe368b` | `MASKHI.mmb` → `MASKH<tag>.mmb` |
| `0xe2974`, `0xe4454` | `title.qfs` → `titlee.qfs` (title screen with credit line) |

Tags: `J` = 1024×768, `K` = 1280×960.

### Optional: keyboard steering (`steer`)

`0x483e4` builds the digital steering angle towards ±0x1b0000. The step is the car's PBS value
at `+0x300` (4 for every car) × a speed factor. `steer=2` replaces the three loads
(`0x4840b`, `0x4841d`, `0x48425`) with `mov edi, 4*steer`. 2× was chosen in testing; 3×/4× scrub
too much speed in corners.

### Optional: joystick steering resolution (`analog`)

The joystick reader `0x4e0b8` scales raw X to a step of −32..31 (`(range+1)/35` raw counts per step, 3 steps
dead zone), `0x48bec` packs it into the 6 steering bits of the 16-bit control word (all 16 bits are used), and
`0x4853c` maps the step to an angle through the table `0xec538` (0.2–1.5° per step). The rate limiter takes most
steps in one physics step, which is the visible and noticeable jump. `analog=True` (patcher default `--analog fine`)
carries the position inside the step next to the control word and interpolates between neighbouring table values:
4096 positions per step, monotone, same dead zone, full lock at the same raw value, never more than one step away
from the original stair (stretched by 31/30 resp. 32/31 so both ends stay continuous). Only for the local player
with steering device 1 (joystick) on a single machine; keyboard (`0x483e4`), mouse, network and two-human games are
unchanged. Details, entry format and all patch sites: docstring of `exe.analog_steering`.

- Producer: `0x4e174`/`0x4e1a4` keep the product before the shift, `0x48c10` wraps the reader call, `0x49035`
  stores the entry in a 64-entry ring parallel to the control word ring (same index).
- Consumer: `0x494d0` clears the current entry, `0x49554` (057d: `0x49558`) takes the ring entry with the word, `0x48544` jumps to the
  interpolation (back at `0x4856e`, rate limiter unchanged). Init: `0x47c6d`, `0x6388e`.
- Replays: with one human, player 1's control word streams (`0x1c20`, `0x5460` in the buffer `[0xf6b98]`) and key
  frames are unused. The recorder (`0x5da42`, `0x5dab1`) stores the 16-bit packed value there and the magic
  `NFSEANA1` at buffer+`0x8ac0`; the reader (`0x5dc7d`) uses it only with that magic and one human. The magic is
  cleared at allocation (`0x5dde4`). File size unchanged. Old replays, keyboard/mouse recordings and two-human
  replays play exactly as before; a joystick replay from an `analog` EXE plays back slightly differently (up to
  about 3°) in an EXE without it.
- Verified byte-for-byte and in Unicorn emulation (relocated); tested in game (live, replay, keyboard).

### Optional: car level of detail (`lod`)

`0x66d08` compares the car's view depth `[car+0x399]` with `0x1900` (ahead → low-poly),
`0xa00` (behind → low-poly), `0x2100` (behind → cull). Immediates at `0x66d5e`, `0x66d6a`,
`0x66d82` are multiplied by `lod` (release: 2).

### Optional: car visibility (`segs`, `cardepth`)

Cars ahead are only processed within 35 track segments (`cmp …,0x23` at `0x6839f`) and a
flag table `0x6e5d0[35]` that is directly followed by another table. `car_draw_segments` moves
the table to a new 0x80-byte block (fixups at `0x678ab`, `0x67916`, `0x6792a`, `0x683a1`), raises
the limit (release: 80) and replaces the global depth cull `0x5a00` (`0x66d26`; release:
`0x7fff0000` = off). Behind stays at 11 segments (`0x6e5c5`). The rear-view mirror is unchanged.

### Optional: track draw distance and detail (`draw`, `near`, `detail`)

- Draw distance `[0x56618]`: originally 28 blocks, release 44. It is set at track load
  (immediate at `0x4f04e`) and **again at race start** (`0x5bbd3`) from the setting `[0x4d9d5]`:
  0 → 28 (immediate at `0x5bbe9`), 1 → 18, 2 → 13, via the pending value `[0x16b48]`. The F key
  (`0x480f2`) cycles the setting and sets 28/14/9 through `0x5b19c`, as does `0x633d2` (function
  `0x63304`). The options menu and the saved configuration use the same three-valued setting. In the
  patch the stages are 44 / 28 / 14 (key, `0x633d2`) and 44 / 28 / 18 (race start): immediates `0x48121`,
  `0x4812d`, `0x48139`, `0x633e2`, `0x633f8`, `0x63412`, `0x5bbe9`, `0x5bbfa`, `0x5bc0b`. In v0.9
  `draw=32` only patched the track-load site and therefore had no effect.
  See "Draw distance above 28" below.
- Textured near zone: `cmp`/`mov` at `0x5a502`/`0x5a506` (4 blocks; release: 12).
- Detail table *data* `0xd284`: 20 rows (one per node mode 0–19, see FORMATS.md TRI node `+0x07`) × 32 dwords,
  original pattern hi×3, med, lo…; a second table at data `0xdc84` (6 dwords per mode, read at `0x4ff43`) picks
  the vertex structures for tunnel roofs and galleries (structure numbers up to 29);
  entries 28..31 are 0 (see "Draw distance above 28"). Walls and roadside objects only exist in the
  hi/med variants. `detail=6` → 5 hi + 1 med. Readers at `0x4f73f`, `0x4f851` (`shl 7`).
- Track vertex buffers `0x57434` (12 B), `0x58c58` (12 B), `0x5a47c` (8 B), 515 entries each, no
  overflow checks → moved to a new block with 4× capacity (`grow_track_vertex_buffers`).
- Scenery object window cap `0xb4` (180) at `0x597ee` → 440. Above the cap the engine drops
  *all* objects. The object vertex arrays hold 900 vertices; emulation counts about 4 per object, so
  roughly 225 objects (not 450 as assumed when 440 was chosen). See the maxima below.
- An FPS-based adjustment (`0x5b0cc`, `0x5b17c`) exists, but its flag `[0x622dc]` is only ever cleared
  (single caller of `0x5b128`). `0x5b19c`, inside it, is also the entry used by the F key; limits 8..28.

### Optional: traffic window (`traffic`)

`0x77f98`, per player segment s: spawn at `s + front + rand(0..10)` (front imm8 `0x77fb9`, 43),
inner rear `s - 12` (`0x77fbc`), outer front `+11` (`0x7808b`), outer rear `-8` (`0x7809f`).
Release: front 50, inner rear 6, outer rear 13 → recycled 19 behind. The police car is placed
at s−12/s−18, so the rear limit must stay ≥ 19. Originally six traffic cars (`0x36dd9`, imm of `mov ecx,6`), only on
open-road tracks (`[0x4da12] ≤ 2`). Of the six, four are on the road at a time. Release:
`traffic_cars=7`, `traffic_active=7`, see "Car slots".

### Car slots

Read from the code (86f8) and checked with the Unicorn harness where noted. `traffic_cars=7`, `traffic_active=7`
are release options of the extended view and tested in game: noticeably more traffic (impression, not counted), new
replays work, loading an old replay crashes. Network games are untested. Addresses are *data* unless marked otherwise. Cars in an open-road race against one opponent: player (0),
opponent (1), police (always 2, pointer `0x5c254`), traffic from 3 on. Counts: `[0x4da30]` humans, `[0x4da2c]`
racers, `[0x4da34]` police, `[0x4da3c]` traffic, `[0x4da38]` total = racers + police + traffic (computed at code
`0x496f7` / `0x499a8` through a pointer to the race description `0x4da0c`, 0x348 bytes, which is also what a network
game sends and a replay file stores). The loops over the cars use the total, not a constant. Cars themselves are
heap blocks of 0x79a bytes (`0x513b1`); the car number is at `+0x516` and `+0x47d`.

**How many traffic cars are on the road.** Six slots exist (`0x36dd9`), but `[0x7d2f0]` = 4 limits how many are
active: a car that leaves the traffic window gets state 6 (`+0x512`), a random delay and `[0x7d480]` (cars waiting)
is incremented (code `0x7cef5`); when the delay ends it only returns if `traffic - [0x7d2f0] < [0x7d480]` (code
`0x7e1ad`), so once two cars are waiting, two of the six stay parked and four drive. The 4 is the default written by `0x63f50` (immediate at
code `0x63fb1`, `mov [eax+0x34],4`; the struct is `0x7d2bc`). The parser for a `traffic.cfg` (code `0x7e20c`) that
would overwrite it is never called and the file does not exist.

**The engine is laid out for 10 cars**, one more than it uses: per-car palette ranges `0x16ea0` / `0x16ec8` /
`0x16ef0` (10 entries; car 9 = colours `0x90..0x97`), shape pointers `0x693a4` (10), the tables copied by code
`0x80ab0` / `0x80ad4` (10), `0x17798` (11), and a replay key frame has room for 2 x 10 list entries. Everything
else that is indexed by car number or list position has 9 slots:

| Table | Slots | Fixups | Behind it | `traffic_cars=7` |
|---|---|---|---|---|
| `0x5c224` drawn cars (count `[0x5c220]`) | 9 | 3 | `0x5c248`, a car pointer | moved, 16 slots |
| `0x5c24c` car pointers | 9 | 193, plus `0x5c250`..`0x5c268` addressed one by one | `0x5c270`, pointer to car 1 | grows in place over `0x5c270` |
| `0x5c270` pointer to car 1; also rank - 4 (code `0x51ea2`, `0x5d3af`) | | 6 | | moved, stays 4 bytes below the rank list |
| `0x5c274` rank (with `0x5c26c` = rank - 8, `0x5c278`, word `0x5c290`) | 9 | 13 | `0x5c298` | moved, 16 slots |
| `0x5c298` order (with `0x5c294` = order - 4, `0x5c29c`) | 9 | 20 | `0x5c2bc`, unrelated | moved, 16 slots |
| `0x4dce4` car models (inside the race description) | 9 | 14 | `0x4dd08` "police present", 14 fixups | `0x4dd08` moved, list grows in place |
| `0x6e5bc` bytes, palette entry per car | 9 | 10 | `0x6e5c5`, flags cleared every frame | moved |
| `0x4bd33` bytes, position per car (code `0x2e440`) | 9 | 2 | `0x4bd3c` | moved |
| records of 0x1d2 bytes from `0x6ea80` (times, position at `+0x1ca`); `0x6ea74`..`0x6ea7c` in front are variables *and* biased bases | 9 | 99 in `0x6ea74`..`0x6fadf`, 22 targets | `0x6fae2` (the fixup to `0x6fae0` is `word 0x6fae2` read as a dword) | moved as one range, 10 records |
| replay key frame (162 bytes, 20 from `0x63eec`): order at +0, rank at +0x24, next field at +0x50 | 9 + 9 | `0x63f10` reader, `0x63f0c` writer (base - 4) | | rank at +0x28 |
| replay key frame, cars that are not human: 8 x 0x172 bytes per key frame (stride `0xb90`, code `0x5d07c`, `0x5d28a`), 16 key frames, buffer `[0x16b98]` 0x15e00 bytes (code `0x5ddcb`, saved/loaded at `0x5c443` / `0x5c562`) | 8 | none | end of the heap block | stride `0xd02`, buffer 0x17520 |
| stack of code `0x7a040` (traffic AI): lane masks, one per list position, at `[esp]`, 8 lane counters at `[esp+0x24]`; the masks are read by `0x78c88` | 9 | none | the counters | frame 0x9c -> 0xc4, masks at `[esp+0x9c]` |
| `0x7d490` AI data pointers (cleared for every car at code `0x7dec5`) | 9 | 9, base - 4 mixed with the variable `0x7d48c` | `0x7d4b4`, written once before that loop and never read | left alone: the tenth zero lands on `0x7d4b4` |
| `0x693a4`, `0x16ea0`, `0x16ec8`, `0x16ef0`, `0x17798`, tables in `0x80ab0` / `0x80ad4` | 10 or 11 | | | fit |

Only indexed by racers or humans (at most 8), so not affected: participants `0x4da48 + 0x4b*i`, `0x4dca0`, `0x4dcc0`,
`0x5c194` (9, constant loop), `0x4d950`, the dots of the track map `0x5d5e8`, result records `0x7cb68 + 0x95*i`,
the replay data of human cars. Traffic cars read past some of them (`0x4da53 + 0x4b*i` at code `0x51290`), which
they already do today; nothing is written there.

`exe.more_traffic` (build option `traffic_cars`, 6 = off, 7 = maximum) makes the changes in the last column and sets
the count at `0x36dd9`. All moves are fixup retargets (169 fixups, 36 targets) into two new obj4 blocks; code
changes: `0x36dd9`, `0x5c444`, `0x5c563`, `0x5d07e`, `0x5d28c`, `0x5ddcc`, `0x7a048`, `0x7aeab` (immediates),
`0x7a0bb`..`0x7a0d5` (the loop offset `edx` starts at 0x9c instead of 0) and `0x7abda`..`0x7abf4` (argument set-up
for `0x78c88`, rewritten shorter with the mask pointer `esp+0x9c`). `traffic_active` (4 = off) patches `0x63fb1`
and works without `traffic_cars` too: `traffic_active=6` alone is a one-byte change.

Emulated with the built EXE and 10 cars: list sort `0x518c0`, key frame snapshot and restore (frames 0, 15, 19),
the position loop `0x2e40e`, model selection `0x653a4` (7 different traffic models out of 12), the per-car replay
record `0x5d0e4` (last byte written = buffer size), the first loop of `0x7a040` (masks and counters separate, saved
registers intact). No fixup is left that points into a vacated range.

Known consequences and open points:

- Replay files and network games are not compatible between an EXE with `traffic_cars=7` and any other: the key
  frame layout, the replay buffer size and the car count differ. Loading an old replay crashes (tested). Network games are
  untested. "Police present" (`0x4dd08`) is no longer part of
  the race description, so a replay loaded from a file takes it from the last race of the session.
- Not analysed in the code beyond the tables above: limits inside the renderer (polygons, sprites, shadows for one more car),
  per-car sound, memory for the tenth car model, the palette range `0x90..0x97` on every track.
- Car 9 is released by the start logic a little later than car 8 (code `0x7e19d`: leading racer past segment
  `16*n + 15`).

### Track rendering internals

Read from the code unless marked otherwise. A block is 4 track segments. Addresses in brackets are *data*.

**Per frame** (around `0x5bd00`..`0x5bf31`):

| Step | Function |
|---|---|
| apply a pending draw distance (`[0x16b48]`, -1 = none) and invalidate the block list | `0x5bcf5`, `0x5004c` (sets `[0x56610]` and `[0x56614]` to -1) |
| load blocks around the car; requeue if the car's block changed or the list is invalid | `0x50070` (calls `0x4ee30`, then `0x4ffbc`) |
| queue `draw + 1` blocks: `draw - 1` with 4 rows, one more with 4 rows, one with a single row | `0x4ffbc` → `0x4f7d4` per block |
| transform the queued vertices; copy them to `0x62578` and clamp the near ones | `0x59a74` (copy at `0x59b76`) |
| draw: far, flat blocks from the back to the near zone, then the textured near zone | `0x5a4f0`, far part `0x59d3c` |

The detail index of a block is its distance from the car, so `0x4f7d4` also reads entry `draw` of the
detail table (index 28 at the stock distance).

**Data:**

| Address | Content |
|---|---|
| `[0x57430]` | segment table, 36 bytes per segment = the node table of the TRI file, unchanged (FORMATS.md "TRI track files"); byte +7 of a block's first segment = track type (row of the detail table) |
| `[0x5bb88]`, `[0x5bb90]` | masks for segment and block numbers |
| `[0x565e8]` | decoded block ring: 64 slots of 540 bytes = 12-byte header + 4 rows of 11 vertices of 12 bytes; slot = block mod 64 |
| `[0x565ec]`, `[0x565f8]`, `[0x565f4]` | streaming state; blocks ahead (30); that + 5 |
| `0x56604`, `0x56608` | pointers to the packed track data and its block table (per-block offsets from +0x2c; loader at `0x4edbe`) |
| `[0x5bb74]` / `[0x5bb78]` | write index / total of the queued track vertices |
| `0x56620` | 6 bytes per block: detail value u8 (+0), first vertex u16 (+2), vertex count u16 (+4); written at `0x4fe94` |
| `[0x565c4]`, `[0x565c0]` | scenery object vertex and object counters (buffers `0x4f540`/`0x51f70`/`0x549a0`) |
| `0x60cd8` | texture pointers, indexed by the ids in the block headers (header use: from emulation) |
| `0x61ed8` | 256 texture pointers of the roadside bitmaps, 4 per object slot: index = prop description byte `+2` (slot × 4) + LOD copy (see "Animated props") |
| `[0x63df4]` | current view object; first dword = field of view, halved and passed to `0x83c5b` |

**Detail structures:** the values of the detail table (*data* `0xd284`) index 76-byte structures at `0x161d4`,
three per track type: hi/med/lo = 5/6/7 (type 0), 13/14/15 (1), 8/9/10 (2), 0/1/2 (3 and 6), 4/11/12 (4 and 5),
16/17/18 (7). They start with one list of vertex indices per row, each ended by `0xff`. Low detail has 11 vertices
per block, high detail 36 (types 4, 5 and 7: 44).

Track vertices per frame, counted from these lists (515 fit into the original buffers):

| Stock, 28 blocks | `detail=6`, 28 blocks | `detail=6`, 32 blocks, entries 28..31 = 0 |
|---|---|---|
| 403..427 | 453..493 | 597..637 |

### Terrain textures

Static reading (CD EXE 7d21, same addresses as 86f8), 2026-12-06. Verified unless marked.

- **Table** `0x60cd8`: 0x90 terrain texture ids × 8 dword pointers (one per mip level), zeroed at `0x5b3a2`.
- **Loader** `0x5b34c`: part 0 of the FAM (`[0x63de4]`). With one FSH (circuits) it looks up, for n = 0 ... 47 and
  letter A, B, C, the name `%02d%c0` (data `0x32d8`) and stores it at id 3n + letter; with one FSH per group (open
  roads) it looks up `%c000` (data `0x32e8`) in entry g for id 3g + letter. `0x5b2f8` fills the 8 levels: the name's
  last character counted up per level (`A000`, `A001`, ...); a name not found at level 0 leaves NULL, at a later level
  the level before is copied. `0x5b1dc` looks a name up in upper case first, then in lower case. Before that
  `0x5b270` relabels every shape that has a pixel 255 (name not starting with `!`) to type `0x45` (transparent).
  The circuit path also fills the fence ids from `ga%d0` (data `0x32e0`), see "Fences" below.
- **Draw sites** `0x593df`, `0x59f27`, `0x5a404`, `0x5a738`, `0x5ac47` (and the helper `0x58484`) read
  `[0x60cd8 + id × 32 + level × 4]` and **skip the polygon when the pointer is NULL**.

So a terrain strip whose id names a letter its group lacks is not drawn at all (FORMATS.md "Terrain chunks" lists
them: 577 strips on 10 tracks; `track_glb.py drawn_by_game` follows this rule). No group in the data has mip
levels without level 0, so "not drawn at level 0 but at a far level" does not occur.

### Fences

Static reading (CD EXE 7d21), 2026-12-06; not traced in the emulator and not yet compared in the game. Verified in the
code unless marked *inferred*. `track_glb.py` (`_fences`) follows these rules; the converter's rule (left A7, TR3 A8,
height fixed per track, TR7 0.2 m inwards) was wrong on AL1 and TR6 and is no longer reproduced.

- **Fence byte.** The block decoder `0x4eb00` copies TRKD bytes `+0x0c..+0x17` as the 12-byte header of the ring slot;
  header `+1` is the chunk's fence byte f (FORMATS.md "Terrain chunks" `+0x0d`).
- **Draw.** Far blocks `0x59f51`, near zone `0x5a266` and `0x5a783` (same code): if bit 7 is set, the left fence
  is drawn with the pair table of the block's detail structure at `+0x10`; if bit 6, the right fence with `+0x08`.
  Texture id = `(f & 0x1f) + 0x20`; bit 5 clear passes 1 as the height flag. Both call `0x59294` once per row
  (pair index = segment & 3), where a row record of the detail structure says so (`+0xa` of the `0x14880` record ≠ 0).
- **`0x59294`.** Height = `0x20000` (2.0 m) if the flag is set (bit 5 clear, `0x592a8`), else `0xe666` (0.9 m,
  `0x592af`), added to y of copies of the pair's two vertices (`0x57434`, the queued block vertices); one quad per
  row pair: the two bottom vertices and the two raised ones, textured with `[0x60cd8 + id × 32 + level × 4]`, skipped
  when that pointer is NULL (`0x593df`), drawn through `[0x4c0d8]`. One texture per quad (= per segment) and v = 0 at
  the top are *inferred* (the polygon / texture mapping of `[0x4c0d8]` was not followed).
- **Which terrain point.** A pair is two vertex indices into the block's queued vertices (the per-row lists of the
  structure; an index ≥ the vertex count is the next block's row 0). Detail structures: data `0x161bc` + n × 0x4c
  (the row lists at `+0x18` = `0x161d4`), chosen by the detail table `0xd284` from the mode of the block's first node
  (`0x4f841`). High detail (the near blocks), as points of the 11-point row (A2 right, A6..A10 left):

  | Node mode | right | left, rows 0, 1, 2, 3, next 0 |
  |---|---|---|
  | 3, 4, 5, 6, 8, 10, 11, 19 | A2 | A7 |
  | 1, 14, 15, 16, 17, 18 | A2 | A8 |
  | 0 | A2 | A7, A8, A8, A8, A8 |
  | 2 | A2 | A8, A8, A8, A8, A7 |
  | 7, 9, 12, 13 (tunnels) | none | none (medium detail: A8 over two rows) |

  Medium / low detail draw over two rows (pairs 1 and 3; pairs (0, 0) are empty). No fence of the 17 tracks lies in
  modes 0, 2, 7, 9, 12 or 13 on the left; `track_glb.py` uses the high-detail table.
- **Circuit textures.** `0x5b505`: base = TRI header `+0x28` // 3 × 3; ids base, base + 1, base + 2 get `ga00`,
  `ga10`, `ga20` when the FAM has them (only `ga00` exists); every other fence id keeps the circuit terrain
  texture `%02d%c0`. Open roads do not read `+0x28`.
- **Effect on the data** (against the converter): left fences of AL1 chunks 68–84 (mode 1) move from A7 (the road
  edge, 5 m) to A8, 8–15 m further out; TR6 chunks 137–146 (mode 18) up to 9 m (mean 4 m); TR3 is unchanged (all its fences are
  in A8 modes). Height 0.9 m on every fence with bit 5 set (all except TR2, TR6 and 82 of AL1's 161). Texture: TR3
  chunks 0–1 (id 57) show `0/19A0`; TR4 chunks 48–156 left (id 55 = `18B0`, missing in `TR4_001.FAM`) are not drawn
  (*inferred* from the NULL rule; only ETRACKFM 001 checked, not seen in the game). AL1's ids 45 / 48 are the
  converter's too. With these rules every fence point of the 17 tracks lies 0.6 m or more outside the node barrier
  (the invisible wall); the converter's AL1 fence stood up to 6 m inside it.

### Draw distance above 28 (`draw` > 28, `exe.far_track`)

Why raising `[0x56618]` alone fails (static reading, confirmed with the Unicorn harness on the real track files):

1. **Streaming window.** Track blocks are decoded into a ring of 64 slots (`[0x565e8]`, 540 bytes each) by
   `0x4ee30`; `[0x565f8]` = 30 (immediate at `0x4f0f5`) blocks ahead of the car and `[0x565f4]` = that + 5 behind
   are kept loaded, i.e. blocks car-5..car+29. `0x4ffbc` queues blocks car..car+draw, so from `draw` = 30 on the
   farthest blocks are stale ring slots: uninitialised memory at race start (bad texture ids in the block header
   -> `convertshapedepth`), later the block 64 before (stretched polygons).
2. **11 vertices per far block.** `0x5a52e` (and `0x5a0b7`) compute the first vertex of the textured near zone as
   `total - 11 - (draw - near) * 11`. Detail entries 28..31 are 0 = structure 0, the 36-vertex high-detail
   variant of types 3/6; at `draw` = 29 block 28 gets it and the near zone reads 25 vertices too far (broken
   polygons close to the camera). At 28 only its first row (11 vertices in every structure) is used.
3. **View vertex copy** `0x62578`: 515 entries, followed by the camera globals; more vertices overwrite them
   (divide by zero at `0x83cdb`).
4. **Other setters.** The F key (`0x48120`) and a second routine (`0x633e1`, in function `0x63304`) set the
   distance for setting 0 through `0x5b19c` with their own immediate 28. Earlier test builds did not patch them;
   "clean after the first pause menu" most likely meant: back at 28 (which of the two runs after the pause menu
   was not traced).
5. Texture level by block distance: table `0x14708` has 32 entries (readers `0x59d76`, `0x5a068`).

Symptoms seen in the game while the causes were unknown (Coastal 1, 1280×960), useful for recognising them:

| Build | Result | Matches |
|---|---|---|
| 29 blocks | starts, huge stretched terrain near the camera until the first pause menu | 2, 4 |
| 30 and 32 blocks | divide by zero at `0x83cdb` (view object overwritten, field of view 0) | 3 |
| 32, entries 28..31 = own low detail | `convertshapedepth - SOURCE SHAPE TYPE UNRECOGNIZED ($20)` | 1 |
| 29, only `0x62578` moved | same as 29 | 2, 4 |
| 32 (both variants), only `0x62578` moved | runs, sometimes broken polygons or `convertshapedepth` ($00, $30) at race start | 1, 2 |

The matches are conclusions from the analysis, the individual crashes were not traced in a debugger.

`far_track(d, draw)` therefore patches: all distance immediates (`0x4f04e`, `0x5bbe9`, `0x48121`, `0x633e2`,
limits `0x5b0d9/dd`, `0x5b19e/1a6`, `0x5b1bd/1c5`); the window `0x4f0f5` = `draw + 2`; the detail reader
`0x4f83e..0x4f855` rewritten in place so that the distance index is clamped to 27 (own-type low detail; no
fixup byte touched); the two texture-level readers (`0x59d67`, `0x5a055`) clamped to index 31; `0x62578` moved
to a new block (4 fixups); the block loader `0x4edf2` returns 0 for a block without the `TRKD` tag instead of
waiting for a key (past the end of an open road).

Limits, `DRAW_MAX` = 44:

- Scenery-object vertex buffers `0x4f540`/`0x51f70`/`0x549a0` hold 900 entries. Maximum over all 17 tracks and
  every car block: 651 at 32 blocks, 795 at 40, 847 at 44, 919 at 48.
- Open roads: the race length is `blocks*4 - 181` segments (`0x63959`), the finish line is 45 blocks before the
  end of the data. With the car at block b the queue needs blocks up to b + draw; behind the finish line the
  farthest blocks do not exist (stale slots are drawn). Stock has 15 blocks of margin there, 44 has none.
- Ring: 64 slots >= 5 + draw + 2. Block offset table: 600 entries (longest track 578 blocks).

Emulated (scratch scripts, not in the repo): the game's own streaming + queueing over every car block of every
track with the built EXEs (no stale slot inside the track, 11 vertices for every block >= 12, counts above) and
its polygon emission `0x5a4f0` with stubbed draw calls: 10 flat polygons per block for every distance 12..draw-1,
texture level 3 from distance 21 on. Nothing in `0x59d3c` limits the distance; the projection `0x94c80`
normalises z. Tested in game with 44 blocks and the stages 44/28/medium.

### Polygon drawing path (GPU research, shelved)

Static reading only, nothing patched or run. Written down for a possible Glide (3dfx) back end.

All 3D drawing ends in a small set of polygon routines of EA's shape library (`0x8fad0`..`0x91c68`). They take an
FSH shape (type `0x7b`; shapes of type `0x45` are relabelled to `0x7b` for the call and back again) and a vertex list.
They are called from two places only:

| Caller | Route |
|---|---|
| Track | four function pointers `[0x4c0d8]`, `[0x4c0dc]`, `[0x4c0e0]`, `[0x4c0e4]`, called from `0x593fc`, `0x596f5`, `0x59772`, `0x352cc`, `0x5964c`, `0x59f3d`, `0x5a41a`. Filled with `0x35090`, `0x34ed8`, `0x34f1c`, `0x350d4` at `0x58bca`, `0x58c17`, `0x58dab` (three setters, probably detail or texture modes, not traced). The wrappers at `0x34e00`..`0x35118` choose the library routine. |
| 3D objects (cars, scenery objects) | `0x98482` dispatches per polygon through the table `[0x465d8]` (15 entries, `0xaaae7`..`0xab76b`), index = bits 3..6 of the polygon flags; flags `0x1000`/`0x2000` select a second group from `[0x465f0]` |

`0x91cee` is a clip/visibility test on the screen-space vertices before the draw (`0x593b8`). There is no z-buffer: the order of the calls is the painter's order (far track blocks from the back, then the near zone), so a back end that draws in call order keeps the visibility.

A Glide back end would replace these routines (about 20 entry points) with triangle submission, upload the FSH
shapes as 8-bit paletted textures, and draw HUD, cockpit and menus through the linear frame buffer.

Shelved, because the target hardware does not help (state of 2026-11): DOSBox-X (`voodoo_card`) and DOSBox Staging
emulate a Voodoo 1. No documented option renders Glide above the resolution the game requests, and OpenGL mode in
DOSBox-X is reported to stay at 640×480. Higher resolutions would need DOSBox-X Glide passthrough (`glide=true`) and a
Glide wrapper on the host: dgVoodoo or nGlide on Windows, OpenGlide compiled by hand on macOS (SDL1 build only). Glide
itself is under the 3DFX GLIDE Source Code General Public License; shipping `GLIDE2X.OVL` was not checked.

## Horizon (research, nothing patched beyond the x-guard)

Read from the code, not compared with the running game. `0x4a9d0` draws the horizon of a view
(caller `0x5bf00`); the picture is the shape `horz` of the track's FAM (docs/FORMATS.md). Its values
come from a per-track table of 0x84 bytes (33 dwords) at *data* `0xec5dc`, picked by the track name at
`0x4a251` (cl1, cl2, cl3, al1, al2, al3, cy1, cy2, cy3, tr1 ... tr7); `0x49dc0` can read the same
values from a text file instead (development leftover).

| Table offset | Use |
|---|---|
| `+0x38` | 1 = 3D ring (`0x4ace8`), 0 = scrolling picture (`0x4a8b4`). 1 for tr1 ... tr7, 0 for the open roads |
| `+0x3c`, `+0x40` | vertical values of the ring (−20 ... −100 and 112, in 480-line units: scaled by 200/480 in low resolution, `0x4a592`) |
| `+0x80` | mirror flag `[0x4efc4]`: 1 for tr3, tr5, tr7 |

**Open roads (scrolling picture, `0x4a8b4`).**

- Horizontally the picture is a cylinder panorama. Scroll position = view heading `[view + 0x44]`
  (2^24 = full turn) × `0x50000` >> 32, modulo the image width (`0x4a8f0`): **1280 px per full turn, so
  640 px cover 180° and the picture is seen twice around.** Heading 0 looks along +z of the TRI and
  grows towards +x (sine table `0x18448`, same sense as the node orientation), and the scroll position
  is the image x in the middle of the screen: the column table `[0x4df40]` built at `0x49a78` is
  antisymmetric about the screen centre, entry k = atan(k / f) scaled so that the screen edge is
  fov × 1280/360 / 2 px away (f = half width / tan(fov / 2), fov = first dword of the view object in
  degrees; caller `0x141da`).
- Vertically there is no projection: the rows are drawn flat, scaled by `[0x4efbc]` = view record
  `+4` × width / 320 (`0x14191`; 2.0 at 640×480, 0.85 at 320×200). The row given by the shape's y
  centre (header `+0x0a`) is put on the screen line of the projected horizon (a far point straight
  ahead, `0x4a9fc` ... `0x4aad4`).
- Above the picture the view is filled with the colour of the picture's first pixel (`0x4a94a`), below
  it with the colour of its last pixel (`0x4a9a2`).
- View objects (initial values, *data*): `0xe8de8` fov 85, `0xe8e08` fov 96, `0xe8e28` fov 70. The camera
  mode picks one (see "Camera"): the cockpit uses 85, the chase views 96, `0xe8e28` is the rear-view mirror.
  No code writes the fov directly (static search of the fixups); a run-time change is not ruled out.

**Circuits (ring, `0x4a64c` builds, `0x4ace8` draws).** 32 points on a circle (16 sectors of 22.5°,
stored twice) around the camera; 7 sectors are drawn, starting from the heading. Each sector shows
1/8 of the image width, so one image width again covers 180°, whatever its pixel width. With the
mirror flag every second half circle uses the mirrored texture coordinates (`0x4b20e`).

*Vertical placement of the ring* (read from the code, not compared in the game). The ring ignores the
shape's y centre (header `+0x0a`), unlike the open roads. The texture coordinates (`0x4a741`) use the
picture rows 1 ... h−2 (h = height). Every ring quad (`0x4ae07` ... `0x4b067`) spans, in the screen space of
480 lines and turned by the camera roll, from the ring line − (hi − lo) to the ring line + (hi + lo), with
lo = table `+0x3c` and hi = `+0x40`. The picture therefore always covers 2 × hi = 224 lines, whatever its
height; the horizon line (the ring line) lies at picture row 1 + (h − 3) × (hi − lo) / (2 × hi), and one
picture row is 2 × hi / (h − 3) screen lines (480-line units). Values from the table at `0xec5dc`
(`+0x40` is 112 for all):

| Track | tr1 | tr2 | tr3 | tr4 | tr5 | tr6 | tr7 |
|---|---|---|---|---|---|---|---|
| lo (`+0x3c`) | −60 | −80 | −20 | −100 | −50 | −20 | −50 |

Above and below the picture the first and the last pixel colour fill the view as on the open roads
(`0x4ab18`). nfsse-reloaded (`main.gd`, `HORIZON_RING_LO` / `HORIZON_RING_HI`) uses these values for
tr1 ... tr7; the picture's y centre from `fam.py horizon` is only right for the open roads.

*Open question: mirrored T horizons.* The `T01` pictures (evening / weather variant) of cl3, tr1 and tr2 have half a
sun cut exactly at the left edge (x = 0): drawn as a plain repeat, half a disc sits at the seam; mirrored, the two
halves meet as one whole sun at heading 0. tr5's standard picture has the same half sun at x = 0 and is mirrored by
the table (`+0x80`), so these were very likely painted to be mirrored too. But the table is picked by the track name
only (the T variant does not select another entry), its mirror flag is 0 for cl3, tr1 and tr2, and no mirroring is
found yet on the open-road path (`0x4a8b4`, scroll position modulo the width) or in the ring's texture coordinates
for these tracks (`0x4b20e`). Not checked in the game. nfsse-reloaded mirrors them by an override table
(`main.gd` `HORIZON_MIRROR`, panel "Horizon mirror" / `--horizonmirror=auto|on|off`); it also mirrors tr6's `T01`
picture (no half sun, a sunset glow in the middle; the author's choice, so the plain seam at the edges closes).

Scaling with the resolution. The quad offsets are scaled at `0x4adeb` ... `0x4ae2b` by view record `+4` × record
width / screen width `[0x63e30]` (16.16), which is 1 for the full views at 640×480 (record 3: 640 / 640). The
projection works in whole pixels (`[0x1456c]` = 0). The ring points (`0x4a64c`) lie at table `+0x04` = 0 height with
radius `+0x1c` = 96 around the camera (the translation by the camera position >> 18 is negligible), so the ring
line is the projected horizon line. In the enhanced hi-res builds (NFS1024 / NFS1280) the records and `[0x63e30]`
both grow with the width, so the factor stays 1 and the picture still covers 2 × hi = 224 pixels: relative to
the screen it is only half as tall at 1280×960 (0.625 at 1024×768) as in the original, and with the unchanged
32-row top bar the chase centre moves to row 496 of 960 (51.7 % instead of 46.7 %). Measured on TR7 against an
in-game screenshot of NFS1280.EXE (a tower 65 px high instead of 130 px, same width) and confirmed against the
original NFS.EXE at 640×480 by Sebastian, which matches nfsse-reloaded's derivation. The smaller ring of the
hi-res builds is a side effect of the hi-res patch and is left as it is.

## Camera (research, nothing patched)

Read from the code (static, not compared in the game or the emulator). Ported to nfsse-reloaded's `main.gd`.

**Camera struct** (player 0 at *data* `0x49ecc`, the current one in `[0x63df4]`): `+0` mode, `+4` next
mode, `+0x0c` easing counter, `+0x1c` position, `+0x28` pointer to the followed position (the car), `+0x2c`
offset turned into the world, `+0x38` the camera's own track segment, `+0x40`/`+0x4c` angles (pitch, heading,
roll; 2^24 per turn), `+0x58` pointer to the car's angles (car `+0x0c`), `+0x6c` current offset, `+0x78`
camera heading, `+0x7c` offset step, `+0x88` view object, `+0x8c` mirror view object (`0xe8e28`), `+0x90` car.
`+0x0c` counts updates; the look-at types 1 ... 4 set it to 2 on every update, so for them it never runs out.

**Mode table** at *data* `0xe80f0`, 0x58 bytes per mode (set by `0x14b00`, F-key cycling `0x1494c`;
`0x482b0` is a developer key handler that moves the offsets of the current mode):

| Offset | Meaning |
|---|---|
| `+0x00` | view object index: `0xe8de8 + 32 × i` (0 = fov 85, 1 = fov 96) |
| `+0x04` | offset x, y, z in metres in the car's frame (y up, z forward; x right assumed from the cockpit's −0.4 for the driver's seat) |
| `+0x10` | pointer to the target heading, written by the update (car `+0x10`; type 4: the road heading) |
| `+0x14` | look-ahead distance for the look-at modes (20 or 12 m) |
| `+0x18` | behaviour type: 0 cockpit, 1/2 road-following with a sideways shift, 3 rigid chase, 4 road heading |
| `+0x1c`, `+0x20`, `+0x24` | next mode for the view key (other car / not racing / own car in a race) |
| `+0x2c` | easing shift (offset and heading move by 1/2^n of the gap per update) |
| `+0x30` | step flag of `0x13630`: 0 = step (target − current) >> shift, else / shift (0 in all modes) |
| `+0x38`, `+0x3c` | copied to camera `+0x68` and `+0x0c`; `+0x3c` = 0 also makes `0x14b00` copy the table offset as the current one (mode 0 only), all other modes ease from the camera's current offset |
| `+0x40` | mode to switch to when the move ends (−1 = none) |
| `+0x44` | the move ends when the current offset z >= this (modes 8, 10, 11: −3.5 m), `0x13cfe` |
| `+0x48`, `+0x54` | start offset and its flag: copied as the current offset by `0x14b00` only when switching from a mode <= 3 (or to mode 8), with the crash timer at 0 and a good attitude (`0x14c02` ... `0x14c52`) |

| Mode | View | Offset (x, y, z) m | Type | fov |
|---|---|---|---|---|
| 0 | cockpit | −0.4, 0.9 (per car: PBS `0x36c`), 0 | 0 | 85 |
| 1 | in the car, centre | 0, 0.9, 0 | 0 | 96 |
| 2 | chase, close | 0, 1.7, −4.0 | 3, shift 3 | 96 |
| 3 | chase, far | 0, 2.8, −6.2 | 3, shift 3 | 96 |
| 4, 5, 6, 7 | road cameras (view key outside a race) | 0, 4.0, −16 / 0, 3.8, −8 / 0, 3.8, −8 / 0, 3.0, −6.2 | 1, shift 5, look 20 / 12 / 20 / 12 m; 6, 7 start offset 0, 1.5, −3 | 96 |
| 8 | start camera (see "Race start"), then mode 0 | −0.4, 0.9, 0 | 4, shift 5, look 20 m, start offset 0, 9, −38, ends at z −3.5 | 96 |
| 9 | fixed | 0, 3.0, −12 | 0 | 96 |
| 10, 11 | move back into the seat, then mode 0 / 1 | −0.4, 0.9 (mode 10: PBS `0x36c`), 0 | 3, shift 4, ends at z −3.5 | 96 |
| 12 | road camera | 0, 6.0, −16 | 4, shift 5, look 12 m, start offset 0, 1.5, −3 | 96 |
| 13 | crash camera (see "Crash camera") | 0, 2.8, −10 | 4, shift 4, look 12 m | 96 |

[s; the rows read from the EXE's table at *data* `0xe80f0`, 2026-12-07.] Mode 2 also has the start offset
0, 1.3, −2.7.

With the own car in a race the view key follows `+0x24`: 0, 1, 2, 3, then 10 (a 40-update move back to the
driver's seat) and 0. Which of these the manual calls "chase" is not checked.

**Update `0x136b0`** (called once per world step at `0x51f0f` in `0x519d8`, right after the crash camera check
`0x6324c` [s]; also from the frame routine `0x5bc40` under the flags `[0x65c8c]`/`[0x63e1c]` (not traced when), and
at a mode change `0x14c6a`). For modes 2 and 3:

- Camera heading `+0x78` += (car heading − camera heading, wrapped) >> 3 (`0x13cc3`); the offset `+0x6c`
  moves towards the table offset by the same shift (`0x13630`, only visible after a mode change).
- `0x13544` turns the offset by the car's pitch and roll and the camera heading (matrices `0x58500`,
  `0x585b8`, `0x5855c`). Position = car position + turned offset (`0x13805`).
- Slope term (`0x13dbe`): the slope of the car's node and the next one, weighted by the car's progress in the
  segment (car `+0x39d`, out of 0x600), × 1.5, halved when positive (uphill); y += sin(that) × z offset / 2:
  the camera rises behind the car downhill and drops uphill. Confirmed by disassembly (`0x13dbe` ... `0x13e74`):
  node slopes << 10 to 2^24 per turn, weights out of 0x600, × 1.5 via `>> 2` and `>> 8`, halved if > 0, sin
  `0x80b00` takes 65536 per turn, × (offset z >> 9), i.e. × z / 2. With the offset turned by the car's pitch
  the chase-far camera sits ~3.9 m above the car at −10 %, 2.8 m level, ~1.95 m at +10 % (static reading).
  NFSSE Reloaded interpolates the inputs (car pitch, roll, position for the slope term) between physics ticks
  for drawing; the game's values are per tick.
- 6 m clamp (`0x13e85` ... `0x13eb4`, all types 1 ... 4): when the car's `+0x88` → `+0x512` is 4 the camera y is
  kept at most 6 m above the road plane of the camera's segment (`0x14c9c`). Car `+0x88` is the car itself (set
  in the car init, `0x50ae6`) and `+0x512` the car mode: 4 = the crash mode. So the clamp acts only while the
  car crashes [s]. Ported (nfsse-reloaded `crash_camera.gd`).
- Walls (`0x13eb7` ... `0x14067`): the camera tracks its own segment (`0x4f534`; it jumps to the car's
  segment if more than 16 apart) and its offset across the road is clamped to the barrier distances of that
  node (node `+2`, `+3`).
- Angles (`0x1406a`): heading = camera heading, pitch = 1.25 × car pitch, roll = car roll. There is no
  look-at point in these modes: on a level road the horizon is on the projection centre, row 224 of 480
  (see "Projection").

**Types 1 ... 4** (`0x138e3` ... `0x1414c`) [s]: the camera segment jumps to the car's (and the position to the
car's) when they are more than 16 apart (`0x13930`). Road direction: node seg + 12 − (seg − 12), blended with
the next segment's by the progress `+0x39d` / 0x600 (`0x13968` ... `0x13a45`, atan2 `0x3e7ec`). Look point =
car + that direction × `+0x14` m, at the car's height; its heading and pitch are taken from the camera position
of the last update (`0x13ad0`, `0x13ae2`: horizontal distance `0x13368`). Type 1 / 2 write the sideways shift
−1.5 × / −0.5 × the car's offset from the middle between the verges (node `+0`, `+1`; 0 where node `+0x16` >> 6
≠ 0) into the table's own offset x; types 3 / 4 make the target heading the car's / the road's. Offset step
(`0x13630`) and heading step by the shift, then the end check (`0x13cdb` ... `0x13d4c`). The offset is turned by
the camera heading (types 3, 4) or the road heading (1, 2), by the car's pitch and roll for type 3, and by the
look pitch for mode 13 only (`0x13d92`); slope term, 6 m clamp, walls as above. View (`0x1406a`): heading =
camera heading (types 3, 4, modes 10, 13) or the look heading; pitch = 1.25 × car pitch (type 3) or the look
pitch; roll = the car's (type 3) or 0. The types are ported for modes 10, 11 (type 3) and 13 (type 4); modes
4 ... 7, 9, 12 (other cars, outside a race) are not.

**Crash camera** [s, unless marked] (ported: nfsse-reloaded `crash_camera.gd`, `verify/crash_camera.gd`).

- Attitude `0x14de8(car)` → 1 = ok: (car `+0x10` − node `+0x18` << 10 of the car's node), wrapped once by 2^24,
  strictly within ±0x1e0000 (30/256 turn, 42.2°), and |roll `+0x14`| <= 0x240000 and |pitch `+0x0c`| <= 0x240000
  (36/256 turn, 50.6°). So also facing the wrong way. [emulated: `verify/emu/crash_cam.py`, 24 attitudes equal]
- Timer `[0x65c98]`: 0 at the race init (`0x635c8`); every crash tick sets it to 60 (`0x1d7db`, in `0x1cfe0` before
  the countdown, whatever happens); the end of the crash clears it (drive on `0x1cfa7`, put back `0x1da5d`).
- `0x6324c(car)`, once per world step from `0x51f05` (car `[0x5c24c + 4 × [0x4dd54]]`), before the camera update
  `0x51f0f`: timer − 1 if > 0. If mode `+0` ≠ next mode `+4`, or mode <= 3 or = 10: a bad attitude sets the timer
  to 60 and, from modes <= 3, 10, 11, switches to mode 13 (`0x14b00`); a good one with mode ≠ next and the timer
  at 0 switches back: next 0 → mode 10, next 1 → mode 11, else the next mode. Mode 10 / 11 has mode ≠ next, so
  this switch (and with it a second camera update) repeats on every tick of the move back after a crash: it runs
  twice as fast as after the view key (Reloaded: ~8 ticks from mode 13).
- `0x14b00(cam, mode)`: a switch to a mode <= 3, 10 or 11 with a bad attitude becomes mode 13 with the camera
  heading = the node's orientation (`0x14b16` ... `0x14b52`); the next mode `+4` is not written (only the view key
  and the end of a move do; with `[0x7d13a]` or `[0x65c90]` set, mode 0 / 10 turn into 1 / 11). Then `+0x5c`,
  `+0x60`, `+0x64` = 0 and one update at once.
- View key `0x1494c`: next = table `+0x24` of the current mode (own car in a race); a next mode <= 3, 10 or 11 is
  refused while the timer runs (`0x14aa9`: `+4` restored, nothing switched).
- In effect: a crash in any view with the car past the limits shows mode 13 until the crash ends, then the view
  comes back at once (cockpit and centre seat through 10 / 11); without a crash (wrong way, a spin, a hard tilt)
  mode 13 holds 2 s after the attitude is good again. Unconfirmed in the game.

**Projection.** `0x14154` sets the view: `0x83c5b(fov/2, fov/2, width, height)` with the screen rectangle of
the view (`0xe85c0 + 0x2a8 × resolution + 40 × index`; 640×480 for the full view). It computes
fx = width/2 / tan(fov/2) and fy = height/2 / tan(fov/2), but the polygon paths (`0x83b5c`, the loop at `0x94d1a`,
`0xaa5f7`) use the reciprocal table of fx (`0x83af4`) for x and y; fy is used only by `0x83d4f`. So the fov
is horizontal across the 640 px width with square pixels: 96° horizontally = 79.6° vertically at 4:3.
The half-width view (`index 1`, 320×480 drawn ×2) gives the same angles.

**Projection centre** [s; the cockpit value matches a screenshot of the game, c]. `0x14284`/`0x1486c` call
`0x83c18(x + x2, y + y2)` and `0x83c5b(fov/2, fov/2, w, h)` with the view record (40 bytes: `+0` index, `+4`
scale, `+8` x, `+0xc` y, `+0x10` w, `+0x14` h, `+0x18` x2, `+0x1c` y2, `+0x20`/`+0x24` w/h of the drawn area);
the centre is `[0x17a28]` = x + x2 + w/2, `[0x17a2c]` = y + y2 + h/2 (read by `0x83bec`/`0x83c06`: screen y =
centre − y·f/z). The main pass (`0x1486c` with edx = 0) adds `[0x49ec0]`/`[0x49ec4]` (written only by
`0x14860`, no caller found: 0). The view object's config index (`+0xc`) picks the record through the view
configs (*data* `0xe8b10 + 0x16c × resolution + 0x34 × config`: `+0` ?, `+4` record indices by detail, `+0x14`
screen rectangle, `+0x24` drawn rectangle). At 640×480 (records *data* `0xe8868`, configs `0xe8c7c`):

| View object | Config | Record | Rectangle | Centre (x, y) |
|---|---|---|---|---|
| `0xe8de8` fov 85 (cockpit) | 0 | 0 | 640×480 at 0, 0 + y from the PBS; drawn rows 32 ... 352 | 320, 240 + y |
| `0xe8e08` fov 96 (modes 1 ... 13) | 1 + `[0x4c30c]` (screen size option, 0 = full) | 3 | 640×384 at row 32 | 320, 224 |

The car setup `0x14722` (`0x147cf` ... `0x14855`) sets y of records 0, 1, 2 (config 0) per car:
y = trunc((PBS `0x370` − 108) × 480 / 200) at 640×480 (× 200 / 200 at 320×200). Viper (76): y = −76, centre
row 164 = 34 % from the top; the cockpit horizon is well above the middle (Supra 85: 185, F512TR 87: 190).
The same routine copies PBS `0x36c` into the offset y of camera modes 0 and 10 (`0x147be`, `0x147c4`): the
cockpit eye height (Viper 1.05 m, Diablo 0.94 m) replaces the table's 0.9. NFSSE Reloaded does both with an
off-centre frustum (`_game_projection` in nfsse-reloaded's `main.gd`).

## Cockpit view (research, nothing patched)

Static reading of the code, not compared in the game or the emulator, unless marked. Archive format and the
export tool: docs/FORMATS.md "Cockpit archives". Ported to nfsse-reloaded's `cockpit.gd`.
Marks: **[c]** confirmed (checked against the data), **[s]** static reading, **[a]** assumed.

**Loader `0x2e990` ... `0x2f1c5`.**

- `[0x4c308]` = high resolution: loads `<car>DH`, else `<car>DL`. [s]
- Palette `[0x4b5ec]`: `!pal` (a 0x24 palette is reduced >> 2), else the first attachment of `dash`. [s]
- Shape pointers: `dash` `[0x4b4d8]`, `tach` `[0x4b4dc]`, `sped` `[0x4b4e0]`, `smlt`/`smdk`/`bglt`/`bgdk`
  `[0x4b5d8]` ... `[0x4b5e4]`, `gate`/`gbak` `[0x4b5c0]`/`[0x4b5c4]`, `nob1`, `lth3`, `lth2`, `lth1` from
  `[0x4b5c8]` (count `[0x4b5e8]`). [s]
- Wheel frames by name tables (*data* `0xea828` high res: `str`, `06`, `14`, `22`, `32`, `45` per side; `0xea8b8`
  low res: `str`, `06`, `12`, `18`, `26`, `34`, `45`). Six pointer arrays: wheel left `[0x4b4e4]`, wheel right
  `[0x4b500]`, tach left `[0x4b51c]`, speedo left `[0x4b538]`, tach right `[0x4b554]`, speedo right `[0x4b570]`.
  A missing frame takes the last one found (`[0x4b980]` left, `[0x4b984]` right). [s]
- Digits `num0` ... `num9`, `numb` (names at *data* `0xea960`) only for car type (car `+0x48a`) 3 or 0xb; flag
  `[0x4b5bc]`. [s]
- Points are converted to screen as point + shape centre + shape position (`0x2ee4b`). [c: the mirror rectangles
  match their frames in the art, the needle centres the gauge hubs]
  - `dash` → `0x4b604`: p0, p1 = mirror rectangle (inclusive), p2 = big light, p3 ... p7 = small lights; p8, p9 are
    made relative to p2/p3 but never read. [s]
  - `tach` → `0x4b65c + 8i` (count `[0x4b5f8]`), `sped` → `0x4b74c + 8i` (count `[0x4b5fc]`); the last point is
    the needle centre. Speedo point 12 is replaced by the average of 11 and 13 (`0x2f0d1`). [s]
  - `gate` → 9 points at `0x4b83c`. [s]
- The window mask `<car>DH.FMM` goes to `[0x4b8b4]`. Its windows are a subset of the index-255 pixels of
  `dash` (the rest: the top 32 rows and the mirror). [c]
- Car type by archive: TSUPRA 0, LDIABL 1, P911 2, CZR1 3, F512TR 4, DVIPER 5, ANSX 6, MRX7 7 [s, order of the
  sound banks]; TRAFFC 11 [a: its `sped` shape sits exactly at the type-0xb digit position].

**Draw `0x31684`** (called from `0x5c03a` only in camera mode 0). Order:

1. Steering wheel frame from |car `+0x18`| (1/256 turn, 16.16) against 0x21999 (2.1), 7, 12.5, 0x133333 (19.2),
   27 → frames 0 ... 5 (`0x31789`, high res). Negative = left table; the cheat flag `[0x4dd28]` swaps the
   sides. The wheel and its tach/speedo parts are blitted into the cached dashboard only when the frame changes
   (`[0x4b8d0]`, `0x815e4`). [s]
2. Mirror (`0x31916` → `0x5b040`): blits the buffer `[0x1457c]` to p0 if `[0x63e08]`. [s]
3. Tach face (`0x81230`), speedo face (`0x81580` for type 0xb), needles (`0x2fc40`), the wheel's tach/speedo
   frames (`0x81580`), gear lever (`0x2e4f0`), lights (`0x30214`). Then `0x2f644` (key toggles: F7, F8, F9, map
   key) and `0x30d8c` (bar values), then the map buffer at (518, 304) while the map is on (see "Game HUD", Map;
   the cockpit's map background is the darkened dashboard crop of `0x30094`). [s]

**Needles `0x2fc40`.** [s]

- Tach: rpm = min(car `+0x3c1`, PBS redline `+0xac` + 980); point = rpm >> 10, the fraction rpm & 1023
  interpolates to the next point; the line runs from the last point (centre).
- Speed: |car `+0x68`| × 0x23d70 (2.24, mph) or × 0x39999 (3.6, km/h if `[0x7d140]`); 10 mph or 20 km/h per point
  (the dial is printed in one unit, so the metric needle reads off).
- Line `0x8b195(x0, y0, x1, y1, colour, w0, w1)`: a tapered quad, widened along x for steep lines, along y
  otherwise. Table *data* `0xea710` + 20 × type: r, g, b, w0, w1; default (255, 0, 0), widths 2.0/2.0 (low res
  minus 1); type 3 (255, 64, 0). The colour is matched to the palette at load (`0x8a390` at `0x2e838` →
  `[0x4b5f4]`). NFSSE Reloaded draws with float positions; the game snaps to pixels. [a]
- Digital (types 3 and 0xb, `0x2fdb6`): three digits, leading zeros as `numb` in the first two places; type 3 at
  high res x 0x131, y 0x16d, step 9; type 0xb at x 0xb0, y 0xeb, step 14. [s; the type-0xb position matches
  the `sped` art, c]

**Gear lever `0x2e4f0`.** Returns at once while the map is on (`[0x4b988]`, `0x2e522`). Runs only while the counter car `+0x421` > 0 (16 at a shift; `[0xa800]`, the other
condition, is always 0). Otherwise `gbak` restores the art (`gbak` is identical to that crop of `dash`, c).
Knob position by counter: ≥ 14 at the old gear (`+0x41d`, set to the previous gear at `0x40c55`); 13 at the old
gear's column in the neutral row; 12 at the new gear's column in the neutral row (waits there while the clutch
`+0x3bd` ≥ 1); 11 ... 1 at the new gear (`+0x3ed`). Gate points 0 = R, 1 = N (also the pivot), 2 ... = gears.
Drawn: `gate`, then `lth1`, `lth2`, `lth3`, `nob1` centred at pivot + k × trunc((knob − pivot) / 4); without
boot shapes `nob1` alone at the knob. [s]

**Radar detector `0x30214`.** Level `[0xa814]` = (64 − |segment distance to a car with `+0x512` = 4 (police?
`+0x512` is the car mode, 4 = the crash mode, see "Car physics": not resolved)|) / 8,
clamped 0 ... 6 (`0x80164`), halved when the police car is behind. The big light blinks via `[0x4b9f8]`
(`0x803fe`); the first *level* small lights use `smlt`, the rest `smdk`. [s] NFSSE Reloaded has no police: all dark.

**Camera modes 0 and 1** (`0x13780` ... `0x1387c`, angles `0x140ef`). The offset (eye point) is turned by the car's
pitch, heading and roll only (`0x13544`), no easing. The view angles get offsets on top: pitch = car `+0x0c` +
camera `+0x5c`, roll = car `+0x14` + camera `+0x64`, heading + `+0x60` (0), each masked to 1/16384 circle
(`and 0xfffc00`). Per camera update (`0x1378c` ... `0x137ee`, `[0xa70c]` = 1.0):
- `+0x5c` = lean `+0x369` + shake `[0x4ba20]` − `0x3e900(+0x42d, +0x428)` (the body's pitch shake, subtracted:
  the view moves against the body);
- `+0x64` = lean `+0x365` / 2 − `0x3e900(+0x429, +0x427)` (the body's roll shake).
The lean is computed in the car tick (`0x41285`, after the integration): when `+0x68` + `+0x60` > 0.1 m/s (signed
sum) each lean moves half way (truncated) to its target, roll −(`+0x411` >> 8) × (PBS `0x2d4` >> 8), pitch
−(`+0x415` >> 8) × (PBS `0x2d8` >> 8); else both lose half. Gains are 0.15 for the Viper: about 1° of lean at 1 g.
The car drawing uses the same leans (`0x66dd9`: pitch + `+0x369`, roll + ¾ `+0x365`). [emulated: the leans tick by tick
against the port, flat ground, throttle / steering / braking, within 1 %]
The shake `[0x4ba20]` is written by the dashboard draw `0x31684` (`0x3169a` ... `0x316e6`), i.e. per frame and only in
camera mode 0; mode 1 keeps the last value (0 after the race start, `0x2f23e`): −0x8000 (−0.5 unit, 0.7°) while
the landing counter `[0x4ba24]` > 1 (5 after a landing from more than 10 ticks, −1 per `0x38808` call), else
rand(128) × 256 − 64 (0 ... 0.5 unit, up to 0.7°, `0x52580` = rand16 × n >> 16) while car `+0x4a6` ≠ 0 (traction
flag of the surface, i.e. on the gravel shoulder) and |`+0x68`| > 1 m/s, else 0. Chase modes (`0x1406a`) have none of
this. Ported (main.gd); NFSSE Reloaded rolls the random per rendered frame and the mirror follows the view. [s]
Mode table `+0x38` (→ camera `+0x68`, mirror on) is 1 only for mode 0:
mode 1 has neither dashboard nor mirror. [s]
**Mirror pass** `0x5be1c`: `0x1486c(cam, 1)` with the mirror view object (camera `+0x8c` = `0xe8e28`, fov 70,
scale 0x8000) and the matrix at camera `+0xb8` (not traced: NFSSE Reloaded puts the mirror camera at the driver's
eye looking back and flips the picture, [a]). With `[0x4d9d7]` the mirror is drawn every other frame. The
cockpit's 3D view config (*data* `0xe8c7c`, drawn rectangle at `+0x24`) covers rows 32 ... 352. [s] Its
projection centre is not the middle: row 240 + trunc((PBS `0x370` − 108) × 480 / 200), and the eye height is
PBS `0x36c` (see "Camera", "Projection centre"; [c] for the Viper against a game screenshot).

## Car model (research, nothing patched)

The car's 3D model comes from `SIMDATA/CARFAMS/<car>.CFM` (format: FORMATS.md "Car models"). Static reading:

| Address | What |
|---|---|
| `0x65a91` ... `0x65b55` | load the CFM's palettes: `!PAL` (8-bit ones reduced to 6 bit), `!xxx` kept at car `+0x526` |
| `0x65160` | model box from the shape vertices (count ORIP `+0x14`): (max − min) << 9 into `+0x64a` (z, length), `+0x64e` (x, width), `+0x652` (y, height); the sign hit test `0x1ee80` uses it |
| `0x65e30` ... `0x65f1d` | if the car's detail `[0x4dce4 + 4 × car +0x516]` ≥ 200: texture entries of the slots `frntires` / `rertires` (`+0x5fe` / `+0x606`) and of `tire1` ... `tire4` (`+0x5ee` ... `+0x5fa`, table data `0x16f48`); both slots start with `tire4` |
| `0x65f27` ... `0x6605c` | player only: morphs `left_turn` / `right_turn` (`+0x60e` / `+0x612`), effect point `smok` (`+0x616`, looked up at `0x65f8b`; a model without it hangs in the endless loop `0x65f9d`; used for the crash smoke, see "Crash mode"), labels `lt_frnt` ... (`+0x61a`..), effect points `fl0` ... `rr1` (`+0x62a`..) |
| `0x66148` | per frame, player only: tyre texture per axle (`+0x602` front, `+0x60a` rear): 0 = `tire1` below 0.1 m/s (abs `+0x68`) or with axle flag bit 0 (`+0x425` / `+0x426`), 3 = `tire4` above 30 m/s or with flag bit 1, else 1 / 2 alternating (every frame from 10 m/s, every second frame below; toggles `[0x16fe0]`, `[0x16fe4]`); front: also 0 when the car moved less than 0.1 since the last call (not for car types 1 and 10) |
| `0x6634c` | per frame, player only: front wheel morphs, amount −(`+0x18` >> 5); `0x662e0` = bearing of the car seen from the camera ([`0x63df4`] `+0x10`/`+0x18`) minus its heading `+0x351`: `left_turn` only for 0x0a0000 ... 0x760000, `right_turn` only for −0x760000 ... −0x0a0000, i.e. the wheel on the camera's side, none within 10/256 circle (14°) of straight behind or ahead. Both morphs are the wheel turned left (a turn about the tyre quad's centre, 23 ... 37° by car and side) |
| `0x66d08` | draw a car (only caller `0x6840a`, edx = 0): camera-space position (car − camera) >> 9 → `+0x391/+0x395/+0x399` (1/128 m, `0x67f1c`); not drawn if depth `+0x399` < 0x20 or > 0x5a00 (0.25 / 180 m) or 2 × depth < \|x\|; `+0x78e` = low-poly when depth > 0x1900 (50 m), never for car slot `+0x516` = 2 (police; with edx ≠ 0: 20 m, not drawn beyond 66 m). Matrix: pitch `+0xc` + shake (`0x3e900`) + lean `+0x369`; roll `+0x14` + shake + `+0x365` − `+0x365`/4 (¾ lean); heading `+0x351`; or the crash matrix `+0x24` while `+0x20` ≠ 0. The whole model, wheels included |
| `0x66880` | `+0x78e` set: draw the low-poly ORIP `+0x666`, skipping the tyre pictures and morphs; else (player: `0x66148`, `0x6634c`, then) tail lights, police lights, the ORIP `+0x52e` |
| `0x66971` | slot 2 with `+0x176` & 0xc: police lights, palette 250, 4 entries from data `0x16de0` or `0x16dec`, toggled every 15 ticks of `[0x65c94]` |
| ORIP render order | groups `inside` (drawn first: inner discs `circ`, `shad`, wheel wells), `surface` (the body), `outside` (the four tyre quads, drawn last, so always over the body; the Warrior's tyres lie 6 ... 22 cm inside its sides) |
| `0x66921` | per frame: tail light palette entry (`[0x6e5bc + car]`, player 71, set at `0x64fc4`) = data `0x16f83 + 3 × type` while the brake pedal `+0x3b9` > 10, else `0x16f5c + 3 × type` (6-bit RGB) |
| `0x56004` | texture loader: palette index 254 → the car's tail light entry; 250 ... 253 kept as the police light entries only for slot 2 while `[0x4dd08]` ≠ 0 (remap table `0x19520`, its defaults for other cars not read) |
| `0x1ee80` | sign hit: \|across\| ≤ `+0x64e` / 2 and \|along\| ≤ `+0x64a` / 2 about the car's origin (the box's full extents, halved here) |

## Car physics (research, nothing patched)

Read from the code. PBS fields: `docs/FORMATS.md` and `nfsse/pbs.py`. Float port: nfsse-reloaded's `car_model.gd`.
All values are 16.16 fixed point unless noted; angles use 2^24 per full circle (as 16.16: 256 = 360°).

**Checked by emulation** (Unicorn, `emu.py`): `0x408e0` runs on a car struct prepared like the loader does it
(PBS in memory, `0x18990`, car init `0x3fb90`, a flat one-node track, the wall call at `0x4169d` removed). The
port follows it tick by tick: straight line (automatic and one gear, standing start from idle and with revs,
part throttle, coasting, three brake levels), steering with throttle and with brakes, rally mode. Speed stays
within 0.1 m/s, lateral speed and yaw rate within about 1 %, gear changes on the same tick (a rev limiter or a
shift can run one or two ticks out of phase). The steering input is emulated too (see "Steering input"). Not
emulated: ABS, traction control, the pedal input code. On a real track (the AL1 node table at `[0x57430]`,
`[0x5bb88]` = −1 and `[0x5bb80]` = 0 for an open road, then per tick `0x408e0`, `0x4f534` as `0x5056c` calls it,
`0x38808` with edx = 1 as `0x382d0`; sound calls `0x5c6d4`/`0x52ea8` stubbed) see "Vertical motion".

**Call chain.** `0x382d0(car)` calls `0x408e0` (physics), `0x5056c`, `0x38808`. Car struct fields used here:

| Car offset | Meaning |
|---|---|
| `+0x00/+0x08` | world position x/z (`+0x04` y), in the coordinates of the TRI file |
| `+0x04`, `+0x58` | height y; vertical speed (m/s, positive up), see "Vertical motion" |
| `+0x10` | heading, same sense as the node orientation (compared directly at `0x401e2`); `+0x0c` pitch (positive = nose down) and `+0x14` roll (positive = left side lower), smoothed towards the road plane (`0x3871c`); `+0x18` steering angle |
| `+0x48` | track segment index (table `[0x57430]`, 36-byte entries). The code reads the 14-bit angles as the high word of a dword two bytes below, `sar 16`, `shl 10`: `+0x12` gives the slope (word `+0x14`), `+0x14` the slant, `+0x16` the orientation (word `+0x18`) |
| `+0x54/+0x5c` | world velocity, m/s: **the persistent velocity state**. `+0x54` is positive towards −x: the position update subtracts it (`0x4127c`) |
| `+0x60/+0x68` | velocity in the car frame (lateral, longitudinal), recomputed every tick |
| `+0x6c` | road speed the engine sees (differs while the wheels spin) |
| `+0x74` | yaw rate, 1/256 circle per second, clamped to ±150 |
| `+0x3b1/+0x3b9` | throttle / brake pedal 0..255 |
| `+0x3c1/+0x3c5` | engine rpm / rpm from road speed (min 700, max 11000; above 11000 `+0x3f5` = 1) |
| `+0x3cd/+0x3d1` | grip limit rear / front, m/s² |
| `+0x3c9` | grip bonus from the vertical curvature of the road and the roll (`0x4071c`) |
| `+0x3e1`, `+0x3d9` | slope force along / across the car, m/s² (`0x38b6f`); `+0x3d9` is always 0 |
| `+0x36d..+0x381` | the points one car length ahead and one car width to the left, their y = height of the road plane there relative to the car's point (`0x38434`, `0x382f0`) |
| `+0x385..+0x38d` | copy of the position; `+0x389` = height of the road plane under the car |
| `+0x78/+0x7c` | length / width (PBS `0x2e4`/`0x2e8`), used for the wall distance (`0x401d8`) |
| `+0x3ed` | gear: −2 R, −1 N, 0 = first |
| `+0x3e9` | gearbox: 0 = manual, automatic 1 = R, 2 = N, 3 = D (from the player option `[0x4da57 + 75 × player]`) |
| `+0x3f1`, `+0x3bd` | clutch engaged; shift countdown (PBS `0x354` ticks, −1 = none, `0x3e9c4`) |
| `+0x3f9`, `+0x3b5` | gear change running: the rpm code zeroes the throttle; the pedal saved for the end of it |
| `+0x3fd` | wheels on the ground; 0 = the axles deliver no force (`0x3f7de`); set by `0x38808` |
| `+0x401` | ticks in the air (`0x38917`); −2 → −1 → 0 after a landing from more than 10 ticks |
| `+0x3e5`, `+0x415`, `+0x411` | engine force of the tick; longitudinal and lateral acceleration |
| `+0x40d` | how far the rear axle was over its limit under power (`0x3f7a8`), lowers the wheelspin threshold |
| `+0x425/+0x426` | axle flags front / rear: 1 = slip angle capped, 2 = over the limit under power, 4 = sliding |
| `+0x405/+0x409` | slide amount front / rear: how far the axle is over its limit (see "Car sound") |
| `+0x419`, `+0x421` | gear of the previous tick; countdown of the gear lever animation (16 at a change) |
| `+0x43d/+0x441` | load share front / rear = axle mass × PBS `0x014` (Viper 0.4933 each, not 0.5) |
| `+0x48e/+0x492` | traction control / ABS available (PBS `0x338` / `0x334` and the player option) |
| `+0x49a/+0x49c` | downforce terms: cleared by the loader (`0x510bc`), so 0 for every car |
| `+0x479` | PBS pointer |
| `+0x4a2` | surface index into `0x4cc00` |
| `+0x427/+0x429`, `+0x428/+0x42d` | body shake roll / pitch: counter (byte) and amplitude (angle units); drawn only (see "Walls, crashes, props") |
| `+0x512` | car mode, dispatch `[0x5c1b8 + 4 × mode]` (filled at `0x50526`): 2 = `0x382d0` (this physics), 4 = `0x1cfe0` (crash, rigid body), 3 = `0x7b34c` (kinematic AI car), 5 = `0x7d9e4` (AI after a crash), 6 = `0x7e0c8` (parked traffic), 1 = `0x7ea20` (stopped by the police); see "Opponent AI" |
| `+0x64a/+0x64e` | length / width of the 3D model's bounding box (set at `0x651fc`), used for the prop hit test |
| `+0x506/+0x50a` | dt = 1/30 s (`0x888`) / ticks per second 30 (network games adjust both) |

**Per tick (`0x408e0`).**

1. Rotate world velocity by −heading into the car frame (`0x3e918` = 2D rotation).
   The rotation is at `0x40d60`, *after* steps 2–4: rpm, gearbox, engine and resistances still use the
   car-frame speeds the previous tick left.
2. Drive train, see below: rpm (`0x3ea98`), automatic gearbox (`0x3e9c4`), engine force (`0x3ed68`). The force
   comes out in the **tyre force unit**: × (PBS `0x328` >> 6)/4, 2.5 for most cars. Grip limits, brake forces
   and PBS `0x28`/`0x2c` are in the same unit.
3. Brake force (`0x40aec`): pedal × 330/256 × (front + rear grip limit), split by PBS `0x1c`; pedal > 240
   gives a fixed 20 per axle. Rolling against the selected gear (`0x40b48`) the driven axle brakes with PBS `0x28`.
4. Resistance per axis (`0x3f260`): PBS `drag/mass` × surface drag × floor(v)² + surface rolling decel; never
   more than stops the car in one tick; /8 when strongly rolled on circuits (track number `[0x4da12]` > 2). Above PBS top speed the
   longitudinal resistance is raised to the size of the drive force (`0x40cf0`; not on track number 6, tr3): the
   resistance is not scaled in step 7, so the car slows down until it is under the top speed again.
5. Each axle (`0x3f7b8`, front with the steering angle): the demand is the acceleration that stops the contact
   patch in one tick: −v × 30 × load share − resistance/2, plus the yaw term ± yaw × 30 × wheelbase × π/256,
   which is *not* multiplied by the load share. Laterally it is limited to curve(slip angle) × grip limit,
   the curve being PBS `0x374` (front) or `0x574` (rear), 512 bytes over 0..45°, `0x80` = 1.0, slip capped by
   PBS `0xa4`. Longitudinally the demand is replaced: under power (|brake| < |drive|) by drive ± brake, else
   it is cut to |drive ± brake|. `0x3f60c` applies the friction circle with max + min/4 as the length: over
   the limit the grip drops by the excess (at most 1/8), the longitudinal force is scaled to it and the
   lateral one only clamped to the limit (both scaled while braking with pedal > 150). A locked axle (brake
   pedal > 245, or brake force > 1.25 × limit; never with ABS) slides with 5/8 of the limit (`0x3f56c`).
   In first gear with wheelspin (`[0xc288]`) the lateral force of an axle over its limit is divided by 8.
   The steering angle used (`0x40e05`): × 1.5 below 12 m/s without brake, × 0.5 with brake pedal > 200, else
   steer − steer × v/128. The 32-bit product steer × v (16.16 × 8.8, `0x40e3c`) overflows from |steer × v| =
   128 (1/256 circle × m/s) on and wraps, so the term is (steer × v mod 256)/128: it never changes the angle by
   more than ±1 unit, and the speed reduction is in effect absent (seen in emulation with 6 units at 27 m/s).
   With the real input it is reached in normal driving: a held key always (27 units), a 3-tick tap from about
   100 km/h, the joystick from about half deflection at 100 km/h.
6. Sum the axles; with the brake pedal > 100 the longitudinal sum is capped at PBS `0x28` (< 26.8 m/s) /
   `0x2c` (< 40 m/s) / the larger of both; lateral at PBS `0x31c` + bank bonus.
7. Next tick's grip limits: (g × load share × PBS grip − / + PBS `0x24`/wheelbase × longitudinal sum) ×
   surface grip; then `0x4071c` adds the bonus `+0x3c9` to both limits and downforce (v² × car `+0x498/+0x49a`,
   always 0). Then the longitudinal sum goes **back from the tyre force unit: × PBS `0x32c`/256** (`0x40ff6`;
   `0x32c` = 65536/`0x328` = 102, so × 0.398). The lateral sum is not scaled.
   Bonus = sin(slope of the next segment − slope of this one) × longitudinal speed × 4 (× 1.5 when positive,
   so 6 in a compression and 4 over a crest), the difference taken in steps of 1/1024 circle, plus
   |roll `+0x14`| (1/256 circle) × |speed| / 64. It is the *slope* (`+0x12`), not the heading.
8. Integrate v += (resistance + force) × dt, the longitudinal one also + the slope force `+0x3e1` of the last
   vertical update (`0x410c0`; the lateral `+0x3d9` is 0). Below 0.3 m/s without resistance and slope force, and the car stands still in
   neutral or without throttle; below 10 m/s in neutral or without throttle both components lose 1/64 per tick.
9. Yaw: front and rear lateral force × arm / (wheelbase² × π/256), clamped ±150.
10. Rotate back to world. Position advances by **1.25 × v × dt**, heading by **1.25 × yaw × dt**: the world
    runs 25 % faster than the speedometer.
11. **Road assist** (position only): the world velocity is turned into the road direction of the segment;
    its component across the road loses 1/2^k per tick and is added along the road, k from a speed table
    (per 8 m/s): data `0xc320` = 16,10,6,4,4,4,3,3,3,3,3,2,1… and `0xc36c` = 16,16,8,4,2,1… (mode M).
    This is the "on rails" feel at speed. The stored velocity is not changed. Only while the component along
    the road is positive (`0x411c5`); the table index is (|along| + |across|) / 8 (`0x411a7`).
12. When `|+0x14|` > 3 (rolled), the heading changes by sin(roll) × (orientation of the next segment − this
    one) × speed / 128 (`0x41565`..`0x4166e`).
13. Road edges and walls (`0x40230`, called at `0x4169d`), against the node of the current segment only:
    offset to the right = (car − node) · right vector, from the node orientation. Left of −verge (node `+0`)
    or right of the verge (`+1`) the surface index `+0x4a2` becomes the shoulder nibble of node `+6`, else
    `[0xab08]` (0). The wall is at barrier (`+2` / `+3`) minus the half extent of the car across the road
    (`0x401d8`: between width/2 and length/2 by the angle between car and road). Beyond it (`0x40461`): the
    position is moved back by the penetration + 0.3 m; in the road frame the across speed is clamped to ±2
    (divided by 4 from 24 m/s), the along speed loses 1.25 × |across| (mode M 0.625; backwards 1.25 / 0.5),
    never past 0; the velocity is rotated 2/256 circle away from the wall; `0x3fed4` sets the heading to
    5/256 circle (3.5 when the fence nibble of node `+5` is set) away from the wall if the car pointed into it
    by less than 19/256 circle, or starts a crash at high speed (see "Walls, crashes, props").

After the physics, `0x5056c` updates the segment (`0x4f534`): with m(i) = midpoint of nodes i and i+1, the
index goes up while the car is closer to m(i+1) than to m(i), else down while closer to m(i−1) (not below 0 on
open roads, `[0x5bb80]` = closed track; `[0x5bb88]` = index mask: −1 on open roads, nodes − 1 on closed ones,
`0x4f0ab`). Then `0x38808` (see "Vertical motion").

**Vertical motion (`0x38808`, called by `0x382d0` with edx = 1).** Emulated on AL1 unless marked.
- Road plane (`0x38548` with edx = 0 → `0x38434`, `0x382f0`): through the node, node + 2 × the side vector
  word `+0x1c` (1 m to the right) and the next node, of the *new* segment. Evaluated at the car (`+0x389`), one
  car length (`+0x78`, PBS `0x2e4`, copied by the loader at `0x50ffa`) ahead and one width (`+0x7c`) to the left.
- atan2 `0x8bb7c`: table `0x4572c` = round(atan(i/256) × 512/π), ratio rounded to 1/256, result in 1/1024 circle.
  Sines come from the table `0x18448` (1/1024 circle steps), used >> 8.
- Pitch/roll `0x3871c(car, a, b)`: targets atan2(a − dy_ahead, length) and atan2(−dy_left − b, width); each angle
  moves 1/4 of the difference per tick (rounded towards zero).
- Gravity: `+0x58` −= g × dt (`0x9cf5c` = 9.81 × 65536, 0.3269 m/s per tick), and once more half of it unless
  bit `0x20` of `[0x4da28]` is set: 1.5 g in a normal race. `[0x4da28]` is copied from `[0x7d12a]` (`0x36cd3`);
  the code only sets bits 4 and 8 of it (cheats at `0x44c72`, `0x44ba4`), nothing sets `0x20` (static).
  The unreferenced cheat string `LUNAR` at data `0xc4c7` suggests a removed low-gravity cheat (assumed).
  Then y' = y + 1.25 × `+0x58` × dt (dt >> 4 = 136/4096 s).
- On the road (y' − 1/1024 ≤ road): y = road height, `0x3871c(0, 0)`, and the vertical speed becomes the road's
  rise along the velocity: `+0x58` = −(sin(pitch target) × `+0x68` + sin(roll target) × `+0x60`) (`0x389f3`).
- Less than 0.25 m above the road (`0x4000`): y = y', `0x3871c(0, 0)`, on the ground (`+0x3fd` = 1); the vertical
  speed keeps falling with gravity, so small crests make the car float a few ticks with full grip.
- From 0.25 m on, **airborne**: y = y', `+0x3fd` = 0 (no axle forces: no grip, no drive, no braking; steering
  without effect; resistances and the slope force still act), clutch `+0x3f1` = 0 every tick (the engine
  revs freely), `+0x401` += 1, `0x3871c(n × 0x3d7, ∓n × 0x28f)` with n = `+0x401`: the pitch target drops the
  nose by n × 0.015 m at the front point, the roll target grows by n × 0.01 m away from level on the side the
  car already leans to (`0x38921`). The yaw rate is kept (no lateral forces), the road assist still moves the
  position.
- Landing (the road branch with `+0x401` > 0): over 20 ticks the car bounces, `+0x58` += (n / 4) × 0.327 m/s
  (n / 6 when the low-gravity bit is set and the track file is `tr6`, `0x38a1e`); over 10 ticks pitch and roll
  are set to the road at once, `+0x401` = −2, `0x5c6d4(0x54)` (records an event with the time `[0x65c94]` into
  `0x64da8` when `[0x16b74]` = 1: replay marker? assumed), body shake (`+0x428` = 0x1d, `+0x42d` = 9.0), for the
  player car `[0x4ba24]` = 5 (counted down per call; read at `0x3169a`, camera?), and on the same tick the sound
  `0x52ea8(−1, 4, 1, |+0x58|)` = collision bank slot 37 (see "Car sound"). Clutch closed again unless in N.
- No velocity is lost at a landing: the horizontal speed is untouched, only the vertical speed is replaced.
- Emulated on AL1, same start state and driver on both sides (seg 340 at 67 m/s, seg 295 at 66, seg 160 at 60):
  airborne 38 / 8 / 4 ticks in the EXE, 38 / 9 / 4 in the port; heights 2.25 / 0.58 / 0.34 m against 2.32 / 0.61 /
  0.36 m; the bounce after the long jump (−12.1 + 9 × 0.327 m/s) matches. A full run (40 s from the start) shows
  the same three jump sites with airtimes 6 / 12 / 37 (port 5 / 11 / 42) ticks. Below 50 m/s AL1 has no jumps.
- Slope force (`0x38b6f`, every tick): `+0x3e1` = (sin(pitch) >> 8) × 2511 = g × sin(pitch), × 0.15 (`0x2666`)
  while `+0x58` > 0 (climbing), in full downhill; `+0x3d9` = 0. So hills slow the car very little and descents
  speed it up. Without it the NFSSE Reloaded car was 2 m/s off after 10 s on AL1; with it 0.1 m/s.
- `0x41565` (in `0x408e0`, after the heading update): with |roll `+0x14`| > 3 units the heading changes by
  −sin(roll) × `+0x68` × (orientation of the next node − this one) / 128; the two orientations are taken in
  ±180° each, and the difference **is wrapped** by the game's 16-bit angle arithmetic (emulated one tick with roll
  10 on the ±180° and 0/360° wrap nodes: the EXE applies only the real 1°–3° step; `verify/emu/heading_wrap.py`;
  an unwrapped step of about 357° was the phantom push on TR1–TR4). Emulated one tick, roll 10 / −6 units on four
  segments: exact; at the ±180° wraps the EXE is about 0.01 unit off the formula.

**Walls, crashes, props.**
- Wall extras in `0x40461` (static, NFSSE Reloaded ports them): body shake amplitude min(|across| / 4, 10) units
  (`0x4065e`), at the right wall `+0x429` = +a, `+0x42d` = −a, at the left one the reverse, both counters 0x1e;
  `+0x58` > 0 is set to 0 after the call to `0x3fed4` (`0x40702`): no upward speed off a wall. `0x5c6d4(0x32)`
  (replay event) when |across| > 20 m/s, force feedback `0x4d878` when `[0x7d144]` is set.
- Body shake: drawn pitch = `+0x0c` + `+0x369` + `+0x42d` × T[`+0x428`] / 16, drawn roll = `+0x14` + ¾ `+0x365` +
  `+0x429` × T[`+0x427`] / 16 (car drawing `0x66dc3`, `0x3e900`; the cockpit camera does the same at `0x137a5`),
  T = data `0x4c28c`: 0, 0, −1, −2, −2, −1, 0, 1, 2, 3, 4, 5, 5, 4, 3, 2, 0, −2, −4, −6, −7, −8, −7, −6, −5, −3, 0, 4,
  8, 12, 16, 16. The end of `0x408e0` (`0x419f2`) counts `+0x427` down by 2 (while > 1) and `+0x428` by 1, so
  the roll shake lasts half a second, the pitch shake one second. A landing from more than 10 ticks sets the pitch
  shake to 9 units, counter 0x1d (`0x38ac1`).
- Crash trigger in `0x3fed4` (static): |across| ≥ 24 m/s and `+0x70` > 35 m/s (mode M: 34 and 45). Then, instead of
  setting the heading: rates from min(|across| − 6, 14) and (heading − target) / 8 go to `0x78204` (eax =
  `+0x88`), which adds angular velocity to the rigid body `[+0xc0]` (`+0x3c..+0x44` through its matrix). The car
  is switched to mode 4 by `0x1cb14`: position and velocity into the body (`+0x24`, `+0x30`), gravity `+0x4c` =
  −9.81, `+0x4f2` = 1, `+0x512` = 4, event `0x5c`, `0x531dc` for the player. Mode 4 (`0x1cfe0`..`0x1e307`, with
  `0x2c9c0`) integrates the body, collides it with the road and ends at `0x1cf4e` (`+0x4f2` = 0). Not read
  further, not ported: NFSSE Reloaded only flags the hit (`wall_spin`).
- Car against car (static, not ported): `0x1c878` → `0x1c6a4(a, b)` → `0x1e314` (box test `0x2b864`, impulse
  `0x2afb8`); see "Car-to-car collisions" below.
- **Props** (`0x1ebf4(car)`, called at `0x1c97a` in `0x1c878`, after all car ticks, `0x51e40`; static, ported).
  A cursor into the prop list (`+0x4ea` node, `+0x4ee` index) walks to the car's node `+0x48`; every prop of that
  node that still stands (byte `[0xa5d8]` + 2 × index = 0; the array is zeroed at the race start, `0x1c630`) is
  tested by `0x1ee80`: prop point = node position + offset; in the car frame |across| ≤ `+0x64e` / 2 and |along|
  ≤ `+0x64a` / 2; the height is ignored. The first hit sets its byte to race time `[0x65c94]` / 1800 + 1, redraws
  (`0x5004c`), calls force feedback `0x4d730` when `[0x7d144]` is set, and within 9 segments of the view car
  `[0x49f04]` plays `0x52d2c(−1, 2, 0xa, 1.0, distance, angle)` = collision bank **slot 33** (`0x52c38`). One hit
  per call; the return value is ignored: **no effect on the car**. Every prop type counts (no sign check): the
  wall keeps the car off everything outside the barriers; on AL1, 60 of 998 props lie inside them, all 1.5 × 3 m
  bitmaps (signs). Gate in the caller (`0x1c918`): only while `+0x80` > right lanes × lane width or < −left lanes
  × lane width (node `+4` nibbles; lane width = whole metres of the right verge / right lanes, table `0x7d15c`
  built at `0x7df41` for 1..3 lanes, 0 lanes: 0). `+0x80` is not written by `0x408e0`; its writer `0x786d4`
  (dot product with the vector at `+0x8c`) is in the traffic code: taken as the offset from the road centre
  (assumed). Knocked-over bitmaps (`0x4f9c2`..`0x4fbac`, types 4 and 6) are drawn with the height vector laid
  flat at angle −rotation' + 90° − node orientation, rotation' = −rotation folded into ±90° (`0x4fb1a`): the
  sign falls flat across its own plane (along the road for rotation 0); 3D models (type 1) are drawn unchanged.

**Engine rpm (`0x3ea98`).** Road rpm `+0x3c5` = `+0x6c` × PBS `0x54` × gear ratio, at least 700. Clutch open:
rpm falls by PBS `0x358` (half in neutral) towards idle, or rises by throttle × PBS `0x35c` up to redline ×
pedal/256. In gear it follows the road rpm: falls by PBS `0x360` (1/8 of it while the rear axle is over its
limit under power), rises by PBS `0x364`. Capped at 11000, which also sets `+0x3f5` for the rest of that tick. That field is also the **handbrake**
(confirmed in the emulator): the input routines `0x489e0` / `0x48ad2` copy control word bit `0x8000` into it on
every input call (other writers: `0x51862` start grid, `0x5d02a` / `0x5d22a` replay and network, `0x5090b` init).
See "Driving aids and handbrake" below.

**Engine force (`0x3ed68`).** Clutch open: 0. Road rpm above engine rpm: drag, (road − engine) × 8 ×
PBS `0x368` × ratio. Engine rpm above redline × pedal/256: engine braking (PBS `0x368`), at most 16 × v;
this is also the rev limiter. Else torque table `0x18a04` (200 rpm steps, no interpolation) × gear ratio ×
PBS `gear_torque/256`, capped at 7.0, × pedal/256. In first gear at full throttle, when the engine rpm
is more than 3 m/s away from the road speed, the force is 1.25 × that speed difference instead. All of it then
× the tyre force unit. The torque table is converted once at load (`0x18990`): T × final drive × efficiency
(`0x3c`) / wheel radius / mass = m/s² per unit gear ratio; with the automatic gearbox the efficiency is × 248/256.
**Wheelspin** (`0x3f0e6`): with the pedal > 240, rear-wheel drive, the force above the rear grip limit and the
rpm under PBS `0x298` − 500, `+0x6c` follows the engine rpm instead of the car; else it falls back to the
car's speed by 15/128 × data `0xc270[gear]` per tick.

**Nitro (`0x3ed8e..0x3eea8`).** The block that looked like a "burnout / forced throttle" is a nitro boost; the
burnout is its side effect. It only runs with the clutch engaged (`+0x3f1` ≠ 0): not in N, during a gear change or
in the air. Emulated tick by tick (`verify/emu/nitro.py` in nfsse-reloaded).
- *Path A, cheat NITRO* (`[0x4cca0]`, set at `0x44ace` when the menu cheat is typed; local player
  `[0x4dd58] == +0x47d`, single machine `[0x7d136] == 0`). The cheat strings at data `0xc48c..0xc4d0` are each
  byte − 0x63: SKCART, EARALLYE, EXPLODE, CASINOVILLE, CONCEPTCAR, TURBO, NITRO, LUNAR, ROCKYROAD. Trigger: N
  (scancode 0x31) held with LShift (0x2a), RShift (0x36) or B (0x30) while no boost runs (`[0xc31c] == 0`); key
  table `[0x17ac8 + scancode]` (`0x46e94`, `0x91d60`, table `0x17b74`). Then `[0xc31c] = 1`, `[0xc314] =
  timer + 200`, `[0xc318] = timer + 400`, rpm `+0x3c1` = PBS `0xac` (redline) + 1200. The timer `[0xd100]` is
  incremented by the IRQ0 callback `0x4c454` (PIT at `[0x17940]` = 100 Hz, set at `0x81078` / `0x8111f`): the
  boost lasts 2 s (61 physics ticks), then nothing until timer > start + 400 (2 s lockout), then `[0xc31c]` is
  cleared. `[0xc31c]` is also cleared while the timer is under 100.
- *Path B, no cheat:* a human player's car (`+0x47d < [0x4da30]`) while `[0x4ccac + 4 × index]` is set. The
  control-word reader `0x49445` sets it when both shift bits `0x3000` are in the word and clears the bits (no
  gear shift that tick). The input encoder sets both bits (`0x48dfc`) only when B + R + W are held and the
  player's gearbox option `[0x4da57 + 75 × p]` is automatic. Boost on every tick it is held, rpm = redline +
  1200 on every tick.
- *Boost tick:* pedal `+0x3b1` = 255 (stored, the input code ramps down from it), the engine-braking / rev-limiter
  branch is skipped, the torque-path force is × 4 (`shl ecx, 2` at `0x3f05b`, after the pedal scaling or the
  first-gear launch formula; not in the drag branch or with the clutch open). Nothing is written to sound or
  skid marks: the effects come through rpm, pedal, wheelspin and slide amounts (from standstill with path B the
  rear slide amount stays at 150 with flag 2, so the game draws skid marks).
- Unknown: whether `[0x4cca0]` is reset between races (only `0x44ace` writes it).

**Gearbox.** Automatic in D (`0x3e9c4` every tick, selection `0x188a0`): up when the road rpm passes PBS
`0x294[gear]` (Viper 5900), down when the gear below would run under 15/16 of its entry. A change opens the
clutch for PBS `0x354` ticks (3: three ticks without drive) with the throttle cut. Only the automatic's
up/down shifts in D are in `0x3e9c4`; the shift keys and the manual gearbox are in the input code `0x48714`
(see below).

*Start and shift keys* (`0x50901` race start, `0x48714`, `0x40a3e..0x40a6c`, verified tick by tick in the
emulator, `verify/emu/gearbox.py` in nfsse-reloaded). The car starts in N (gear −1, clutch open, selector
`+0x3e9` = 2); a manual car starts in N too. `0x48714` gets 0 = none, 1 = down, 2 = up (control word bits
`0x2000` / `0x1000`) and acts on a new press only (the previous key state is in `+0x3d5`).
- Automatic: up goes R → N → D, down D → N (at any speed) → R. N → D engages 1st with the clutch open for
  `shift_ticks + 1` ticks and saves the pedal in `+0x3b5`. Every tick the selector forces the gear in R (−2)
  and N (−1) (`0x40a56`); only in D does `0x3e9c4` shift. There is no automatic reverse: reverse has to be
  selected, the throttle then drives backwards and the brake stays the brake.
- Manual: up opens the clutch for `shift_ticks`, down for `shift_ticks / 2`; down goes from 1st to N, then R.
  The manual's clutch countdown runs in the input code (`0x48941`), not in the car tick.
- During a shift the rpm code zeroes `+0x3b1` itself; the end of the shift puts back the pedal saved in
  `+0x3b5`. Quirk: down within the 3 ticks of an automatic shift leaves the throttle cut in N until D is
  selected again.
- Race clock `[0x65c94]` under 300 (start countdown): `0x48714` only stores the key state `+0x3d5` and skips the
  clutch countdown; a key held through 300 does not count as a new press, it has to be pressed again (emulated,
  `verify/emu/start_lights.py`). Not ported: cars with `+0x48a` = 4 sometimes take 3 ticks more for an up shift.

**Pedals.** The input code moves the pedals at fixed rates per call. Keys (`0x48990`): throttle + PBS `0x33c`
(25) / − `0x340` (17); brake + 1.25 × PBS `0x344` up to pedal 144, then 1.25 × `0x348` (2 per call: full
braking builds up slowly), release by `0x34c`/`0x350`. Analog axis (`0x48a80`): throttle + 76 / − 51 (− 12
with the clutch open). Read only.

**Steering input.** `0x10400` (per-car control callback, `[0x5c1e4]`) runs once per tick in the same loop
function as the physics callback (control loop `0x51b15`, physics loop `0x51dfd`, no return in between), before
it; it calls `0x483e4` (keys, `[0x4d974 + 12 × player]` = 0) or `0x4853c` (joystick) with the 6 steering bits
j = −32..31 of the control word (j ≥ 1 is taken as j + 1), then the pedal code. It also passes the angle to a
point six segments ahead (`0x10010`) but zeroes it unless |angle| ≤ 0x40 raw (0.001 units): in effect 0.
The game's positive angle turns right (keys: first configured key → j = −32, second → 28, `0x48c36`; the
joystick X grows to the right; the key order of the config at `0x36b12` is assumed to be left, right).
- Keys (`0x483e4`): target ±27 units for |j| > 15, else 0. Step = PBS `0x300` (4) × min(PBS `0x30c` (2.2,
  CZR1 2.5) − min(floor|v| × PBS `0x310` (0.04), 1.5), 1.6): Viper 6.4 units up to 15 m/s, 4.8 at 25 m/s, 2.8
  from 38 m/s on. Moving forward, the step is << PBS `0x314` (× 2) when steer moves towards the centre and
  >> PBS `0x318` (/ 2) when it moves away from it, and once more × 2 / 2 without a key (centring). So turning
  in takes 3.2 / 2.2 / 1.4 units per tick at 50 / 100 / ≥ 137 km/h (full lock after about 9 / 13 / 20 ticks),
  centring is 8 × faster. Standing or reversing: the plain step. `steer=2` doubles PBS `0x300`.
- Joystick (`0x4e0b8` → `0x4853c`): j = floor(x × 35 steps) ∓ 3 dead zone; angle from the table `0xc538`
  (0.2 … 28.5 units: j = 0 gives +0.2, full lock 28.5 = 40°). Towards the centre the angle follows at once;
  away from it at most 1.5 units per tick (4 when more than 12 away), less (v − 18 m/s)/128 above 18 m/s.
- Emulated (`0x483e4` / `0x4853c` called directly, 20000 random states, all PBS files): the float model of
  nfsse-reloaded's `car_model.gd` agrees within 0.0002 units. Emulated with `0x408e0`: keys tapped / held at 50–200 km/h,
  full braking, standing start: steering angle bit-equal, axle flags equal on every tick but the first
  (standing still, where the game's atan of (0, 0) sets flag 1), slide amounts within 0.3, speed within 0.13 m/s.

**Slide amount, squeal, skid marks.** Each axle (`0x3f7b8`) leaves flags in `+0x425/+0x426` (cleared per call)
and a slide amount in `+0x405/+0x409` (cleared by the tick at `0x40e5e`, capped at 150): flag 1 when the slip
angle exceeds PBS `0xa4` or, on a locked axle, |longitudinal demand| > limit; laterally beyond 8 × curve × limit
at a slip over 15 units the axle slides: over 30 units flag 1 and amount = excess, else flag 4 and excess/4.
Under power flag := 2 (byte store) when |drive ± brake| + |lateral| > limit, amount = max(8 × friction-circle excess,
lateral amount); otherwise friction-circle excess OR (bitwise, 16.16) the lateral amount; locked: magnitude −
5/8 × limit; with ABS active (`+0x4b6`) 0. Tyre squeal (`0x41709`, sound 0x28): any amount, `+0x70` > 20 m/s and
flag 1 on either axle. Skid marks (`0x671dc`, called from `0x68243`/`0x6836b`, skipped while `[0x4d9d7]` ≠ 0):
per axle amount ≥ 60 and flags & 3; the record (wheel positions, segment, time `[0x65c94]`, surface type) goes
into a ring of 0xa0-byte entries at `0x69574`. Emulated: full braking (locked) marks on both axles every tick,
steady cornering and a standing start (Viper, flat road) none.

**Units and statistics.** The speedometer shows |`+0x68`| × 3.6 km/h or × 2.24 mph (`0x2fd74`), without the
1.25 of the position update. The acceleration statistics (`0x417a2`, only on track number 3, tr1, near the start line)
start the clock while the car is under 0.2 m/s and take 0–60 and 0–100 mph at 26.786 and 44.65 m/s; the
quarter mile is 84 track slices from the slice of the start, a world distance, so about 403 m of
speedometer distance. Emulated Viper, full throttle from standstill on flat ground: 0–60 mph 4.9 s, 0–100
10.8 s (automatic) / 10.6 s (manual, shifting at 5900), 403 m in 13.3 s at 113–114 mph. Measured in the game
(Rusty Springs): 4.8 s, 10.6 s, 13.2 s at 111 mph.

**Surface table** `0x4cc00` (16 bytes per entry: grip 8.8, drag factor 8.8, rolling decel 16.16 m/s², traction
flag), three entries: 0 = road, 1 and 2 = the shoulder surfaces of the track nodes (node `+6` nibbles; every AL1 node
uses 2, 24 use 0). Filled only by `0x3f364`, called from the car init `0x3fb90` (`0x3fb98`); every other access
reads (`0x3f09e`, `0x3f26e`, `0x40f97`, `0x672ea`, `0x7fd7c`). The branch depends on the track number `[0x4da12]`
and the stage `[0x4da0e]` (`0x47b58` returns both; the stage is 0 on circuits). The track number indexes the name
table at `0x36290` (cy 0, cl 1, al 2, tr1 3, tr2 4, tr6 5, tr3 6, tr7 7, tr4 8), the file name is prefix + stage + 1
(`"%s%d"`, `0x3786b`), so **AL1 = track 2, stage 0**. [s]

| Branch | Entry 0 (road) | Entries 1 / 2 (shoulder) |
|---|---|---|
| track 2, stage 2 (AL3) | 1.0 / 1 / 0.2, no flag | 0.297 (`0x4c`) / 1 / 0.1, flag 1 on entry 1; entry 2's flag is not written (stays from the last race, 0 in the first race after the start: BSS, beyond the initialised pages of the data object; 1 after a race on any other track, whose branch sets it). All AL3 snow nodes use entry 2, so the gravel tyre sound and the cockpit shake in the snow depend on the race before. nfsse-reloaded takes 1 |
| track 3 (TR1) | same | 1.0 / 20 / 0.2, flag |
| track ≥ 4 | same | 1.2 (`0x133`) / 1 / 0.2, flag |
| default (CY, CL, AL1, AL2) | same | 0.797 (`0xcc`) / 15 (`0xf00`) / 0.35 (`0x5999`), flag |

Mode M afterwards overwrites all three with 1.5 / 0.5 / 0.1 and the flag. How the values enter, all against the
surface `+0x4a2` that `0x40230` set at the end of the previous tick (a car's centre beyond the verge of its node:
no wheel positions, no partial "one side on gravel"; the whole car gets the shoulder values):
- Grip: both axle limits × grip/256 (`0x40fa2`, `0x40fcd`), so the car has 20 % less grip on the AL1 shoulder.
- Resistance `0x3f260`, called for the longitudinal and the lateral speed: (PBS `0x34` × drag >> 8) × floor(v)²
  + rolling decel, at most |v| × 30. On the AL1 shoulder the air-drag term is 15 times the road's and the rolling
  decel 0.35 instead of 0.2 m/s², on both axes: sliding sideways on gravel brakes very hard.
- Traction flag: `+0x4a6` = 4 (else 0) on every resistance call (`0x3f281`), read by the cockpit shake (`0x316af`);
  the tyre sound picks the gravel slots by it (`0x7fd7c`); in mode M the wheelspin path (`0x3f09e`).
- Wind/road noise: louder and lower whenever `+0x4a2` ≠ 0 (`0x535d7`), independent of the table.

Emulated on AL1 (`0x408e0` with the walls `0x40230`, segment update and `0x38808`, the table filled by `0x3f364`
with `[0x4da12]` = 2, `[0x4da0e]` = 0; Viper on the straight from node 208, gear settled, 12.5 m right of the node,
i.e. on the shoulder between verge 10 m and barrier 16 m), km/h after 0 ... 5 s:

| Start, pedal | EXE road | EXE shoulder | port shoulder |
|---|---|---|---|
| 100, coasting | 100, 92.4, 85.1, 74.6, 64.2, 55.2 | 100, 82.9, 64.5, 51.0, 40.7, 26.2 | 99.8, 82.9, 64.5, 51.1, 40.9, 26.7 |
| 100, full | … 151.8 after 5 s | 100, 100.2, 99.9, 99.8, 99.9, 100.1 | 100.4, 100.3, 100.1, 100.1, 100.2, 100.6 |
| 180, coasting | … 138.1 after 5 s | 180, 140.8, 112.6, 91.6, 74.3, 58.8 | 179.7, 140.8, 112.7, 91.8, 74.6, 59.0 |
| 180, full | … 205.4 after 5 s | 180, 154.8, 137.7, 126.3, 113.0, 109.2 | 180.3, 154.8, 137.8, 126.5, 113.3, 109.5 |

The same with a closed-loop driver steering from the road onto the shoulder (node 150 → 12.5 m right from node
210) agrees within 3 km/h. So the strong braking on the AL1 shoulder is the game's car tick: with full throttle the
Viper just holds 100 km/h there, coasting it loses about 15 km/h per second. The port only had grip 0.8 instead of
`0xcc`/256. Not compared with the running game. [s; emulated]

**Mode M = rally mode** (global `[0x4dd2c]`): a cheat, 0 in a normal race. The menu code at `0x449f1` sets it
when the key sequence stored at data `0xc493` (each byte − 0x63: `EARALLYE`) is typed, and the track selection
(`0x4287c`, `0x42984`) then cycles through it as a track variant; `[0x4dd28]` next to it is the same for the sequence
`SKCART` at `0xc48c`. When set, the loader (`0x50e79`) halves PBS grip front/rear, `0x328` (and recomputes
`0x32c`), `0x320`, `0x28`, `0x2c`, multiplies `0x24` by 1.5 and the efficiency by 1.2 (1.3 on track number 3),
copies the front grip curve over the rear one; every surface becomes 1.5/0.5/0.1 with the traction flag;
the stronger road assist table is used; a yaw-rate controller at `0x41365` steers yaw towards a target from
steering and speed; on a surface with the traction flag the engine force is × 4 with free wheelspin while it
exceeds the rear limit (`0x3f09e`), and from second gear on below 25 m/s at full throttle it doubles.
Emulated Viper: 0–60 mph 4.4 s.

Open: the crash mode `0x1cfe0` (ported, see "Crash mode"), car against car (read, not ported: "Car-to-car collisions"), the writer of
`+0x80` for the player car (prop gate), the yaw controller of the rally mode, (ABS and traction control: emulated, see "Driving aids and handbrake"), the pedal rates (not emulated),
(the statistics clock `[0x65c94]` is 1/60 s: +2 per race tick at `0x63551`).

## Driving aids and handbrake (ported in nfsse-reloaded `car_model.gd`, `verify/emu/aids.py`, 14 cases)

- **Options:** `[0x4da57]` gearbox = word `[0x76ca1]`; `[0x4da5b]` traction control (TC) = (word `[0x76ca3]` == 0);
  `[0x4da5f]` ABS = (word `[0x76cad]` == 0); option values 0 on / 1 off / 2 not available. Menu defaults from
  `0x73a80` (tables `0x6fa4c` / `0x6fa64`): ABS on, TC off, for cars that have the aid. The loader sets car
  `+0x492` = ABS option and PBS `0x334` > 0 (`0x51046`), `+0x48e` = TC option and PBS `0x338` > 0 (`0x51083`).
- **The aids run every 4th tick only:** `+0x4b6` (ABS active) and `+0x4b2` (TC active) become "available" only
  when the tick flag bit `0x10` is set (race clock % 8 == 0, `0x6348c`; the clock counts 2 per tick) and
  `+0x3f5` == 0 (`0x409e5`); otherwise they are 0.
- **Handbrake `+0x3f5`:** `0x40944`: in rally mode the handbrake becomes `+0x3f5` = 0 and brake 250. `0x40b2b`:
  rear drive 0 and rear brake 40, the front brake unchanged (it also calls the debug routine `0x78c30`, dead
  because `[0x174f8]` is never 4). `0x3f6fd`: the friction circle scales the forces if handbrake or (brake > 150
  and no ABS), otherwise it clamps. `0x3f88e`: locked = (brake > 245 and no ABS) or (1.25 × limit < |brake| and
  (no ABS or handbrake)). `0x40ec2`: brake > 100 or handbrake caps the **longitudinal** force; on TR1 (track number
  3), segment ≤ `0x61` or ≥ `0x1d1`, the lateral sum is also capped at bmax (`0x40f1d`).
- **TC:** `0x40a81`: in gear 0 drive × 3/4. `0x40bc0`: |drive| > 7 and pedal > 83 → pedal − 12; pedal < 40 → TC
  off. `0x3f655`: TC trims the longitudinal force to the friction circle. `0x3fa82`: the wheelspin lateral
  division by 8 only without TC.
- **ABS:** `0x40c05`: brake < 40 → ABS off. `0x3fb2c`: ABS active → slide amount 0 in the braking branch.
  `0x48b23`: with ABS the analog brake sets the pedal directly, without the ramp.
- **Input every 2nd tick:** the input code and the in-gear rpm run only when tick flag bit 4 is set (clock % 4 == 0,
  every 2nd tick); the port and the emulation harness run them every tick (open, see the race tick notes).

## Crash mode (car mode 4; ported in nfsse-reloaded `crash_body.gd`, `verify/emu/crash.py`)

Rigid-body crash / roll-over, entered from the trigger in `0x3fed4` (|across| ≥ 24 m/s and `+0x70` > 35 m/s; mode
M 34/45; `0x3fed0` is a bare `ret`; `[0x5c270]` points to car 1). Compared with the EXE tick by tick: trigger and
kick exact, body within millimetres for 10–15 ticks, then the runs diverge (chaotic tumbling; the port's
`integrate` is float, about 1e-4 per tick, and flips a 1/256 truncation sooner or later); the end of the crash
(drive on or reset) is the same in 25 of 28 runs, the reset lands at the same place (EXE 132.48/888.11, port
132.47/888.17).

- **Body** (car `+0xc0`): rows m0/m1/m2 of the rotation matrix, position `+0x24`, velocity `+0x30`, angular
  velocity w `+0x3c`, mass `+0x60`, inertia `+0x64`, inverse `+0x68`/`+0x6c`, half extents `+0x74..+0x7c`, timer
  `+0x80`. Mass, inertia and half extents come from the car's `.PDN` (Viper: half 0.962/0.574/2.2617, mass 1.0395,
  inertia 2.0345); without it Reloaded uses the model box, mass 1, inertia 2.
- **Start** `0x1cbb0`: matrix = Rx(−pitch) · Rz(roll) · Ry(−heading). **Kick** `0x78204`: w += row0 · k0 − row1 · k1
  + row2 · kb (target angle rounded to 1/64 units).
- **Integrate** `0x2c9c0`: dt `0x888`, damping vel >> 6, g `0x53b6`.
- **Plane** `0x2a334` (push active, `[0xa678]` = 1) and **impulse** `0x2a918`: restitution `0x7333`, friction
  `0xcccc`, with the >> 8 truncations and an in-place cross-product bug (the second cross product reads values
  already overwritten).
- **Road frame** `0x7dbd8` in fixed point: the normalisation through `0x2c25c` comes out about 2 % short.
- **Crash walls** (`0x1d173`, `0x1d293`, `0x1d364`): barrier << 13 plus 1.0 m (`[0xa5c8]`, with a fence or node
  mode 5 = bridge) or 3.25 m (`[0xa5cc]`); mode 4 adds the ceiling plane P + 7B.
- **End** thresholds `0xf70a`, `0x8f5`, `0xb333`, `0xe666`. **Reset** uses the lane width table `0x7d15c` (built at
  `0x7df41`, half lane width as offset). **Drive on** `0x1ceb4`: yaw = (−w.y · 40.74 − yaw) / 2.
- **Crash camera:** every crash tick sets `[0x65c98]` = 60 (`0x1d7db`), drive on (`0x1cfa7`) and put back
  (`0x1da5d`) clear it; the camera side is in "Camera", "Crash camera" (mode 13, not "mode 60"). Ported.
- **Not ported:** the traffic check `0x1d7fd`, car-to-car contact in mode 4, other cars than the player in mode 4. `crash_sound` / `crash_impact` are set by the port; the sound code plays them
  separately (see Car sound).
- **Crash smoke** (ported in nfsse-reloaded `particles.gd`, for every car; static reading 2026-12-12, CD EXE 7d21, not traced) [s]: the CFM effect
  point `smok` is used, but only for smoke after a crash, not as engine smoke while driving. One shared particle
  system of 100 puffs at *data* `0x664d0` (positions 12 bytes each at `+0`, age 16.16 at `+0x4b0` (−1 = free), sideways
  drift `+0x7d0`, ring index `+0x960`, emission accumulator `+0x964` / threshold `+0x968`, random). In mode 4
  (`0x1d70e`): once the crashed body's |v.x| + |v.y| + |v.z| (`+0xc0` `+0x30..+0x38`) drops below 8 m/s (`0x80000`), car
  `+0x175` bit 1 is set and `0x64804` emits at the body position (`+0xc0` `+0x24`, jittered) with rate `0x5555`, then on
  every later crash tick with `0x888`; `0x64978` (rate `0x888`) ages the puffs, lets them rise and drift. Crash start
  (`0x1cb6e`, with `+0x512` = 4) and drive on (`0x1cfa2`) clear the bit and the system (`0x64588`), as does the reset
  (`0x1da62`). Drawn in the car draw `0x66d08` after the body (`0x66ef6` ... `0x66fab`): only for the view car (`[0x4dd58]`),
  not with `[0x7d13a]` (network), only while `+0x175` bit 1 is set; `0x591a4` and the `smok` vertex (index `+0x616`, ORIP
  `+0x52e` vertex table `+0x7c`: x at `0x66f2f`, y at `0x66f61`) give a screen offset (0 with the low-poly model,
  `+0x78e`), then `0x64a74` projects the 100 puffs, sorts them by depth and draws each live one with `0x96f70` (sprite
  `[0x16db0]`, size growing with the age, divided by the depth). Not resolved: what exactly `0x591a4` returns (so
  whether the offset puts the puffs on the bonnet or only shifts them), where `[0x16db0]` is loaded, whether a crashed
  opponent ever smokes (its own crash mode is `0x7d9e4`, which was not read for this).
  **Why only a car on its roof or side smokes** (the author's memory of the game, explained by the code; disassembly
  `0x1d708` ... `0x1d7cb`, `0x1dd85` ... `0x1ddbd`, `0x1cfa2`, `0x1da62`): the start test has no attitude check, only
  `[0x4da30]` > car index `+0x47d` ≥ 0 (a human player), `+0x4f2` ≠ 0 and the speed sum < `0x80000`. The attitude
  decides the end: once the body is slow (`0x1dc3d`, every axis < 1.5) and its up axis is within `0xf70a` of the road's
  normal with the car facing along the road (−m2 · forward > `0xb333`), `0x1ceb4` lets it drive on, and the drive on
  (`0x1cfa2`) clears the bit and all 100 puffs at once (`0x64588`). On its roof or side (or upright but facing the wrong
  way) it never drives on, so the smoke keeps rising until the timer `+0x80` resets the car (`0x1da62` clears it too).
  A car that lands on its wheels may show a few puffs between the 8 m/s mark and the drive on.

## Car sound (research, nothing patched)

Read from the code; the BNK format is in `docs/FORMATS.md`, the port is nfsse-reloaded's `car_sound.gd`.

**Checked by emulation** (Unicorn): the car tick `0x408e0` followed by the sound pass `0x53338` and `0x7fcbc`,
with the calls into the sound library replaced by a log. Against the port over five drives (acceleration with
lift-off, standing start with wheelspin, cornering, full braking, slalom; 2030 ticks): shift sounds on the same
ticks and channels, engine and tyre voices with the same slot, volume, pitch and pan apart from single steps
where the float physics is a tick early or late. Read only, not run: walls (`0x404f0`), the horn, outside views, everything about opponents, traffic and car-to-car crashes, and the
library below its entry points (so: how volume and pitch values become samples).

**Banks.** `0x52774` loads four banks per race (`0x52718` → library `0x8b820`, `0x958f5`): the player car's
(names at code `0x524c0`, by car number: `Supra_sw`, `Diablosw`, `911_sw`, `ZR1_sw`, `tr512_sw`, `Vipersw`,
`NSX_sw`, `RX7_sw`), the opponent's (`0x524f0`: `O…mb.bnk`, `traffcO.bnk`), the collision bank (`0x52550`:
`COLLSWWT`, on track 7 (`[0x4da12]`) `COLLSWMT`; with sound setting `[0x4da6f + 75 × player]` = 2 the 8-bit
`COLLSBWT` / `COLLSBMT`) and `NFS_FMmb.bnk`. `COLL_SW`, `COLL_SB`, `TESTBANK` and the `…3D` banks are not named
in this code. The slot numbers of the four banks do not overlap; a sound is addressed by its slot alone.

**Library** (EACSNDF, 16 channels of 0x28 bytes at data `0x80fa4`). All values are 0..127.

| Call | Meaning |
|---|---|
| `0x95a7a(slot, pan, volume, pitch)` | start a slot; returns the channel or a negative error. The channel comes from `0x98bf5`: a free one out of the slot's channel mask, else one of the mask whose sound has a priority ≤ the new one, else the sound is dropped |
| `0x8169b(ch, volume)` | channel level = header volume × volume × master `[0x199e6]` / 127² (`0x9ea7d`) |
| `0x8179e(ch, pitch)` | cents = header detune + (pitch − 64) × header range × 100 / 64 (`0xa2181`); rate × 2^(cents/1200) (`0xa2196`). Range 12 = one octave down at 0, almost one up at 127 |
| `0x8171b(ch, pan)` | 64 = centre; below it one side falls to 2 × pan / 127, above it the other to (127 − pan) × 126 / 62 / 127 (`0xa1fbb`) |
| `0x81814(ch)` / `0x8193c(ch)` | stop / 0 while the channel plays |

The game keeps (channel, slot) pairs in 16 "voices" at `0x5c2dc` (`0x531ac` stops one). Every write is scaled by
the effects volume `[0x4da67 + 75 × player]` / 127; 0 skips the whole pass.

| Slot | Bank | Channel (mask) | Use |
|---|---|---|---|
| 1 | car | 6 | engine under load, loop (voice 7) |
| 2 | car | 1 | engine off the throttle, loop |
| 3 | car | 14 | horn, loop (`0x5316c`, while car `+0x4ba` is set) |
| 32 | car | 4 | gear shift, one-shot, priority 30 |
| 33..37 | collision | 4 or 5 | crashes, one-shots, priority 80, random detune ± 250..300 cents: 35 = wall; 33 / 34 / 36 car against car, picked by the force (`0x52c38`, see "Car-to-car collisions"); 33 also = prop knocked over (`0x1ef94`); 37 = from `0x38b44` with the vertical speed `+0x58` (landing ?) |
| 38 / 40 | collision | 4 / 12 | front / rear tyres on a surface with the traction flag (gravel) |
| 41 | collision | 5 | wind and road noise, loop, priority 90 |
| 42 / 43 | collision | 4 / 12 | front / rear tyre squeal, priority 50 |
| 62 | collision | 11 | roadside loop (61 on track 7: bank COLLSWMT, pitch 0) |
| 80 | collision | 15 | track 5 (TR6) tunnel: one-shot on voice 15, chance 2185/65536 per tick (`0x53471`), volume and pan random 0..126 |
| 39, 45..58 | collision | | opponents and traffic (`0x52b10`, `0x800a0`), not read |
| 63 | collision | 4 | traffic horn, loop; pitch by the `.PDN` horn kind (`0x80974`, see "Horn") |
| 65 | opponent | 4 | horn of the racers, always placed at car 1, pitch 64 (`0x80974`) |

Channel 4 is shared: a crash takes it from the squeal (80 ≥ 50), the shift sound does not get it while the front
tyres squeal (30 < 50), and the squeal waits until a one-shot there has ended (`0x52fcb`).

**Per tick.** The world step calls, after the car ticks, `0x7fef8` → `0x53338(car, pan angle, distance)` and
`0x7fcbc` (`0x51f72`). In the cockpit views distance = 1 (16.16 metres) and angle = 0; else both come from the
camera (`0x7fb58`). Distance volume `0x7fb2c` = 127 × (32 m − distance) / 32 m.

- **Engine** (`0x5369f`). pitch = rpm (`+0x3c1`) × 127 / (PBS redline `0x0ac` + 2000), at most 127. The throttle
  is smoothed in `[0xe368]`: towards a higher pedal (`+0x3b1`) by half the gap per tick, towards a lower one by an
  eighth. i = smoothed / 2; slot 1 gets curve[i], slot 2 curve[128 − i], curve = 129 dwords at data `0xdf50`
  (0, 3, 7, 10 … 127, 127; steep at the bottom). Both × master / 128, master = (pitch + 20) × (distance volume
  + 1) / 128, at most 127: the engine gets louder with the revs. Both loops always run with the same pitch: a
  crossfade, no switch. During a gear change the rpm code holds the pedal at 0 (`0x3eab0`), so every shift
  fades to the off-throttle loop for its three ticks.
- **Wind / road noise** (`0x53434`), slot 41: volume = 2 × speed (`+0x70`, m/s), pitch 64. On a shoulder
  (surface `+0x4a2` ≠ 0) volume × 1.25 and pitch 24; in a tunnel (`+0x4aa`, node types 4, 7, 9, 12, 13)
  volume + 20 and pitch 94; on node types 5 and 18 (`+0x4c6`) the pitch swings between 64 and 94 by speed / 2
  per tick. Outside the cockpit views × 0.6. At most 127. In tunnels there is no × 0.6 (volume 2 × speed + 20,
  pitch 94). The swing direction `[0xe36c]` starts as 1 (data) and is not reset per race. **Track 5 (TR6) bridge**
  (mode 18, nodes 547..585): the pitch is not swung; `0x5356d` plays slot 33 through the one-shot path of `0x52ecc`
  on voice 4 **every tick** (restart, pitch 64, pan 64), volume by band i = 2 × speed / 10 − 2 through the jump
  table at code `0x5331c` (10–14 m/s 25, 15–24 30, 25–29 40, 30–34 50, 35–39 65, 40–44 75; below 10 or from
  45 m/s 2 × speed, at most 127); the front squeal (voice 4) waits behind it. The game has no tunnel echo or
  reverb: the flags of `0x4008c` are read only in `0x53338` (and by the police code `0x80533`). Ported in
  `car_sound.gd`, emulated (`verify/emu/sound.py ambient`, 1140 ticks on three tracks).
  *Reloaded-only* (nfsse-reloaded `car_sound.gd` `smooth_tunnel`, not EXE behaviour): the game switches the tunnel
  values (and the TR6 slot 80 one-shots) on and off within one tick at a portal. Reloaded can crossfade volume and
  pitch of slot 41 between the open-road and the tunnel values over a set time (default 0.25 s) and fade slot 80
  in and out with the same ramp (stopped after the exit instead of playing on). Off gives the game's values.
- **Roadside loop** (`0x5337a`), slot 62: on node types 14 / 17 (`+0x4ca`) panned fully to one side, on 15 / 18
  (`+0x4ce`) to the other; the volume rises by 5 per tick up to 125 and falls by 5 after, on voice / channel 11,
  pitch 64. Stretches: TR2 14, TR3 14 and 15, TR6 18 (the waterfall on the bridge), TR7 17. **Track 7:** its bank
  COLLSWMT has slot 61 but not 62: the left side (mode 17) plays slot 61 at pitch 0; the right side and the
  fade-out ask for 62, the library returns −8 for a slot no loaded bank has (`0x95a7a`, `[0x161224 + 4 × slot]`
  = 0), so slot 61 keeps its last volume for the rest of the race (literal reading, emulated, not heard).
- **Tyres** (`0x7fcbc` → `0x52e1c` → `0x52d2c`), only while the engine sound runs (`[0xded4]`). Input are the
  slide amounts of the axles, car `+0x405` front and `+0x409` rear (see below). Front, channel 4: playing
  while the amount is > 0, pitch = its integer part every tick, volume = amount × distance volume / 128, which
  is full volume for any amount above 1/512. Rear, channel 12: volume = distance volume, the pitch is the amount
  at the moment the squeal starts and stays (`0x52cf0`). Both stop at once when the amount is 0. Slot 42 / 43,
  or 38 / 40 on a surface with the traction flag (`0x4cc0c`). In the cockpit views the front squeal is panned
  by the lateral acceleration `+0x411` × 6 (in 1/256 circle, `0x7fd1b`), the rear one is centred.
- **Gear shift** (`0x40c18`, in the car tick): a gear change sets the counter `+0x421` (gear lever animation
  of the cockpit) to 16. It counts down one per tick, waits at 12 until the clutch countdown `+0x3bd` is over,
  and when it reaches 11 slot 32 is played through `0x52d2c` (type 13): four ticks after the change with
  PBS `0x354` = 3. Only for the car of the camera and only in view 0 (`[0x49ecc]`, the cockpit), at pan 79
  (angle `0xf0`: slightly to one side, where the lever is).
- **Wall** (`0x404f0`): at a wall with type nibble 0 (node `+5`), hit with more than 6 m/s across the road,
  `0x52e40` plays slot 35 (type 2 / 9). Pan 104 or 24 by the side in the cockpit views. Other walls are silent,
  and there is no scraping loop. Above 20 m/s `0x5c6d4(0x32)` is called as well (not read).
- One-shots (`0x52d2c` with voice −1) always play with pitch 64 and the distance volume; the force only picks
  the slot.

**Slide amounts** (`0x3f7b8`, cleared before the axle calls at `0x40e5e`, at most 150; also the input of the
skid marks at `0x41709`). Locked axle: friction circle length − 5/8 limit (`0x3f600`). Else e = length − limit
if positive (`0x3f6a1`) and x = the lateral demand above 8 × (curve × limit), taken only at a slip angle above
15/256 circle and divided by 4 up to 30/256 (`0x3f99e`). Under power the amount is max(8 × e, x), else
e OR x, a bitwise or of the two fixed point numbers (`0x3fb2a`). ABS (`+0x4b6`) clears it.

Open: the direction of the pans (which side is 0), the horn and track parts in game, the opponent voices.

## Game HUD (ported in nfsse-reloaded `hud.gd`, 640x480 branch)

Pixel layout of the top bar, the tachometer and the map as the EXE draws them (patcher scaling: see Layout).
Not compared with the running game yet except the bar's positions.

- **Top bar.** Art `stat` plus labels: full redraw `0x2f2a4`; values `0x30d8c` (640x480 branch, `[0x4c308]` != 0),
  which calls the digit painters `0x2d5dc` (clock), `0x2ddc0` (speed), `0x2dee8` (gear), `0x2df78` (miles),
  `0x2e100` (laps), `0x2e368` (race position). Fonts: shape names in data `0xf6c84`, grey `gry0`..`gryb` →
  `[0x656b8]`, yellow `yel0`..`yelb` → `[0x656e8]`, red `red0`..`redb` → `[0x65728]`, loaded at `0x5f574`. The
  bar graphic shows from clock tick 360 (redrawn at `[0x4b944]` = last light clock + 10, i.e. 370), the values
  from > 360, the yellow time from 390 (`0x2d5e5`).
- **Start lights** (`0x2dbbc`, called from the bar code `0x3114a` while the clock is < 360, instead of the bar):
  five lights 120×28 at x = 130 × i, y = 1 (320×200: 65 / 0) on a black strip over the 32 bar rows (fill colour
  `[0x5d5c8]`). Lights 0–2 red (`srdd`/`srdl`), 3–4 yellow (`syld`/`syll`); light i comes on at clock 60 × i, so
  the first at once and then one per second; from 300 all five are green (`sgrn`). Shape pointers
  `[0x65768]`, `[0x6576c]`, `[0x65770]`, `[0x65774]`, `[0x65778]`, loaded at `0x5f2d7`. There is **no start
  sound**: the cue routine `0x5257c` (argument 0 per red, 1 per yellow, 2 at green) is an empty `ret` in both
  EXEs. Nothing holds the car apart from N and the locked shift keys; throttle revs the engine in N and there is
  no false start. The displayed time is clock − 300 (`0x2d3ac`, also lap times `0x505c4`, `0x517cf`); opponents
  wait until clock 310 (`0x7d0a7`). The patcher stretches the lights in `hud.py` (step in `exe.py`
  `0x2dd47`/`0x2dd99`).
- **Race init and tick:** `0x6356c` sets the clock to 0 and arms six cue flags `[0x65c9c..0x65ca6]`. `0x6348c`
  sets the tick flags `[0x4f1bc]` (bit 1 every tick, bit 4 when clock % 4 = 0, bit 0x10 every fourth), calls
  `0x519d8` and adds 2 to the clock (`0x63551`). Bit 4 steers the loop at `0x51b07` and the rpm update `0x3ea98`
  in gear (`0x40a2a`; in N it runs every tick). The emulation harness sets bit 4 permanently: whether the
  player's input and rpm really run at 15 Hz in the game is unchecked.
- **Start camera:** the race setup `0x5bb47` selects camera mode 8 unless `[0x63e14]` holds a mode 1…13 (not
  traced): type 4 with the cockpit eye (−0.4, 0.9, 0) as target and start offset `+0x48` = (0, 9, −38) m; per
  update offset and heading approach by >> 5 (road direction from node seg − 12 to seg + 12, look point 20 m
  ahead, `0x13968..0x13af4`, step `0x13630`); ends when offset z ≥ −3.5 m (`+0x44`, `0x13cfe`, about 75
  updates), then mode `+0x40` = 0 (cockpit).
- **Digit positions** (x, y, step; each moves with a bar group, see the layout table above): yellow clock
  (144, 5, 19), grey reference time (31, 8, 13), speed red 3 digits (262, 2, 27), gear (378, 5), miles
  (440, 5, 19), laps (448, 5, 19, total at x 498), position (580, 5).
- **Clock.** `[0x65c94]` runs at 60 Hz; the bar shows mm:ss.t (`0x2d3ac`, t = ticks % 60 / 6). Open roads: the
  race clock; circuits: the time of the current lap (`0x30da8`). Grey time: circuits `[0x5c20c]`, the best lap of
  the view car (read 2026-12-11, see "Race positions and results"), open roads the record of the track section from
  the records table `[0x76ce4]`.
- **Speed** mph = m/s × `0x23d70`/65536 (2.24, `0x2de09`); the metric switch `[0x7d140]` selects km/h.
  **Miles left** (open roads) in tenths: segments × 3 × 16 / 1600 (`0x2dfd4`; km: / 1000), finish segment
  `[0x5c164]`. **Laps** (circuits): lap, then the label's "/", total `[0x5c160]`.
- **Race position** (`0x2e368`): the icon at the right end of the bar is the race position ("n/2" or "n/8",
  label `head`), *not* a ticket or police indicator; the bar has no police item. How it is computed: "Race positions
  and results" below.
- **Tachometer** (`0x31168`, outside views only; exterior HUD `0x314e4`; needle `0x5f382` / `0x311b6`): angle
  425 + 600 × rpm / redline in 1/1024 circle (x by cos, y by sin, screen y down: 0 rpm lower left, clockwise),
  rpm clamped to redline + 980 (PBS `0x0ac`); tip at 3/4 of the half size of `tach` from its centre (`0x5f3cf`),
  the needle from the tip to a quarter of the way to the centre, three 1-pixel lines (+0, +x, +y), colour =
  palette nearest to VGA (63, 0, 0) (`0x55abf`).
- **Map** (`0x31cb4`, road lines `0x32074`): heading-up around the node of the car's segment (node angle `+0x16`;
  the car `[0x5c24c + 4 × [0x4dd54]]`), 1 pixel per 8 track units (positions >> 19), every 16th node joined
  by white lines (`[0x5d5c4]` = VGA (63, 63, 63)). The lines are centred at (+0x38, +0x45) of the map buffer
  origin (2, 2); the car is the shape `pos1`. Read from the code (hi-res branch, not emulated; ported in
  nfsse-reloaded `hud.gd`):
  - *Buffer and placement:* `0x31cb4` runs every frame from the 3D pass (`0x5bf36`), in every view, and returns at once
    while the map is off (`[0x4b988]` = 0). It draws into its own buffer `[0x14584]`, 116×142 (320×200: 58×54;
    created at `0x5bb06` by the race display setup `0x5ba1c`), origin (2, 2) (320×200: (1, 1)). The cockpit draw
    `0x31684` (`0x31ba8`) and the exterior HUD `0x314e4` (`0x315fb`) both blit it to the screen at (518, 304)
    (`0x81280`; 320×200: (259, 126)) while `[0x4b988]` is set, after the bar (`0x2f644`, `0x30d8c`). So the map shows
    in **every** view at the same place. `mpbd` is drawn with `0x814e0` at the given (2, 2), not at its header
    position (510, 303): the board's top left is at (520, 306).
  - *Background* (`0x31dad`): outside the cockpit (camera mode ≠ 0, or the dashboard switched off with F9,
    `[0x4ba2c]`, key `0x17b0b` at `0x2f7c1`, modes 0/1 only) the board `mpbd` (name at *data* `0xe0f04`). In the
    cockpit view the buffer `[0x14580]` (113×140; 320×200: 57×52) at (2, 2): the dashboard redraw `0x30094` grabs the
    screen at (520, 306) right after blitting `dash` (`0x84248` at `0x300f9`; 320×200 (260, 127)), sets
    `[0x4ba0c]` = 1 and runs the polygon filler `0x8a0cf` twice over the whole crop with the shade table `0x18118`
    (set at `0x55c60` from `0x89f98(0x9999, palette)`: every colour × 0.6, nearest palette entry [s, `0x89f3c` not
    read]): the dashboard under the map, darkened to about 0.36. Before the first grab (`[0x4ba0c]` = 0) the
    cockpit map has no background of its own.
  - *Frame* (`0x31e34`, `0x31e7f`, both views): 1-pixel outlines (`0x8a0f0` = four 1-pixel bars `0x8a2a0`) at buffer
    (1, 1)–(114, 140) and (0, 0)–(115, 141) in `[0x4ba08]` = nearest to VGA (26, 26, 26) (`0x55c24`): a 2-pixel grey
    frame that also hides the board's last 4 columns and rows.
  - *Map key* (`0x2f644` → `0x2f70f`, called from both HUD draws once per frame): toggles `[0x4b988]` = 1 −
    `[0x4b988]` once per press (debounce `[0xa9a0]`). The key is the configurable word `[0x7cb62]` of the controls
    setup, default `'M'` (`0x39bab`; German too), turned into a scan code at `0x36c05` → `[0x4d950]` and tested in the
    key table `0x17ac8`; with a joystick (`[0x4f1d8]`) also `[0x4f274]` & 2 unless the joystick config of the view
    car (`0x4d978` / `0x4d97c` + 12 × `[0x4dd58]`) is 3 [s, not interpreted]. Two states, one flag for all views
    (it carries over when the view changes); `0x5ba1c` sets it to 1 (`0x5ba52`), so every race starts with the map
    on. Switching off sets `[0x4b8d4]` (the cockpit then redraws the whole dashboard, `0x30094`, over the map's
    place) and outside the cockpit (or with `[0x4ba2c]`) calls `0x2f84c` [not read: assumed to repaint the area].
    The same routine handles F8 (`0x17b0a`: `[0x4b8cc]`, the bar's left label), F7 (`0x17b09`: `[0x4b940]`) and F9
    (`0x17b0b`, above). The message text positions of `0x30b64` depend on the map flag (`0x30c72`), and the cockpit's
    gear lever is not drawn while the map is on (`0x2e522`): the map covers it on all nine dashboards.
  - *Road lines:* through player node + 16·i for i = −29..30 (TR1 −19..20 with 13.5 nodes per step, TR7 −31..32;
    tables `0xa6b8` / `0xa6dc`). Open roads (`0x32099`): nodes below 0 clamped to 0, past E + 60 clamped to
    E + 60, E = word table `0xaab4` + 6 × track + 2 × stage (CY 1740/1580/2020, CL 1740/1660/1660, AL
    1900/2132/1988; on all nine stages node count − 180 = finish segment `[0x5c164]` + 1), so the map ends 60
    nodes past the finish. Circuits wrap. Finish marker: a line across the road at node E (circuits node 0), colour
    `[0x5d5a4]` = nearest to VGA (63, 0, 0); its length (about ±2 px) is not read exactly.
  - *Cars:* racer slots drawn from n − 1 down to 0 (player on top), n = 1 single race, 2 head to head, 8 tournament
    (`[0x4da20]`); traffic is never drawn. Each car at its node (`+0x48`), not its real position; a dot if its node is
    within 480 nodes of the player's (TR1 256, TR7 512; table `0xa694`) and it lands within |x| < 56, |y| < 61 of
    the centre (0x38, 0x46). Dot `0x32ac0`: a 7×5 rectangle at (x − 3, y − 3), 3-px rows at y − 4 and y + 2, then
    the ring `pos1` at (x − 4, y − 5). Off the map: a triangle in the slot colour plus `aro1` at the bottom (y 0x83,
    car behind) or `aru1` at the top (y 0, car ahead), x = 0x5b head to head, else 0x60 − 13 × slot; behind/ahead
    from the race positions `[0x4b8c8]` / `[0x4bd33 + slot]`.
  - *Police* (`0x328ed`): only head to head with `[0x4dd08]` set and car flag `+0x51a` & 4, within 320 nodes and
    |y| < 68; the dot alternates between slot 0's colour and index 252 (counter `[0x4ba04]` 0..10 per map draw,
    > 5 = slot 0); never an arrow.
  - *Slot colours:* palette indices from `[0x5d5e8]` (set at `0x55c6e`): slots 0..7 = 245, 248, 240, 250, white
    (`[0x5d5c4]`), 249, 252, 251. Their RGB: the HUD loader queues entries 240..252 from data `0x16d18` (6-bit
    VGA, `0x5f8cc` → queue `0x55ea0`) after the car loader `0x64e14` (police light entries 250..253) and the cockpit
    palette; all flushed at `0x63791` (`0x55f58` → `0x84080`, 6-bit × 4 into the shadow palette `0x807a4`), so the
    HUD values win. 245 (55,0,0) red, 248 (63,51,0) yellow, 240 (0,47,0) green, 250 (63,32,1) orange, 249
    (36,1,49) purple, 252 (1,1,63) blue, 251 (0,63,63) cyan (6-bit). Not in MASKHI's `!pal`/`!xxx` nor the track
    FAMs. While the police lights run, `0x66971` rewrites 250..253 every 15 ticks (`0x16de0` / `0x16dec`), which
    recolours slots 3, 6 and 7.
- **Open:** what the game draws in rows 416–479 below its 640×384 window in the chase views; split times and
  the other race modes.

## Race positions and results (ported in nfsse-reloaded `race_order.gd`, `race_end.gd`, `hud.gd`)

Static reading of the CD EXE (7d21), 2026-12-11; nothing emulated. Car fields: `+0x48` segment, `+0x4c` progress,
`+0x50` lap, `+0x39d` distance past the node, `+0x47d` car number. Records: 0x1d2 bytes per car from `0x6ea80`
(see "Car slots"). [s] = seen in the code, meaning not read further.

- **Lap counter** (in the segment update `0x5056c`, every car): circuits (`[0x5bb80]` ≠ 0) count a lap when the old
  segment is above `[0x5c164]` − 2 and the new one below 2 (`0x505a6`): the race time (clock − 300) goes to the record
  at + 4 × lap (`0x505d1`), then the lap + 1. Back over the line (old below 2, new above `[0x5c164]` − 2) the lap
  − 1 (`0x506b3`). On circuits `[0x5c164]` = the node count (`[0x5bb8c]` × 4, set with the laps at `0x63971` →
  `0x506dc`), so the line is node 0; the grid (nodes 18 … 32, "Start grid") lies past it and the lap counter starts at
  1 (`0x50846`, `0x50d0b`), so the first lap is shorter by the grid's distance. For the view car the new lap's time
  (record[lap − 1] − record[lap − 2]) below `[0x5c20c]` becomes the best lap (`[0x5c208]` = 1) with a message
  (`0x722b4` with `0x2c9c` / `0x2cac` [s]); on the last lap (lap = total) message `0x2cbc` [s] (data has
  `finallap.eas`).
- **Progress** `+0x4c` = (lap − 1) × nodes + segment on circuits, the segment on open roads (`0x506cb`).
- **Laps** `[0x5c160]` = race description `[0x4dd14]` (`0x63949`), from the menu word `[0x76cc5]` (`0x36ca9`;
  default 4, `0x38f78`; the menu's choices were not traced; string "%d Lap race").
- **Race status** (`0x5162c`, `0x516d4`): circuits by the lap: below 1 → 1, above `[0x5c160]` → 2 (finished),
  else 0; open roads by the segment (see the next section). Status ≠ 0 hands the human's car to the take-over
  `0x10180` on circuits too.
- **Finish time** (`0x51760`, per car): while its finish time (record + 0x1bc) is 0, status 2 writes clock − 300
  there and into the record at + 4 × (lap − 1); status 1 on a car number below `[0x5c190]` writes −999 (`0xfffffc19`)
  [s]. For the view car outside a single race (`[0x4da20]` ≠ 0) its place = 1 + the racers (`[0x4da2c]`) with a
  finish time ≠ 0 below its own, into record + 0x1ca.
- **Order** (list sort `0x518c0`, bubble sorts that swap only on "greater", so equal cars keep their order): the
  order list `0x5c298` by segment `+0x48` (tie `+0x39d`) and the rank list `0x5c274` by progress `+0x4c` (tie
  `+0x39d`), both ascending (index 0 = the last car). `+0x39d` (`0x51598`) = the car's distance along its node's
  direction past the node; at the car reset 10 × car number (`0x50c1b`), so the grid order holds until the first
  update.
- **Positions** (loop `0x2e40e` inside the painter `0x2e368`): every car of `[0x4da38]` (traffic and police too) in
  rank order gets byte `[0x4bd33 + car]` = cars − index and record + 0x1ca the same. The player's shown position:
  finished (`0x516d4` = 2): 1 + the racers with a finish time ≠ 0 below his own (`0x2e396`); else single race / time
  trial (`[0x4da20]` = 0): 1 if `[0x6ea6c]` > 0, else 2 (`[0x6ea6c]` is the signed time difference the bar shows at
  `0x2e20e`, presumably against the record's split [s]); head to head (1): 2 if the player's rank index is at most
  the opponent's, else 1; tournament: cars − index (with traffic in the count; whether a tournament has traffic was
  not checked). Drawn only when it changes (`[0x4b918]`), one yellow digit at (580, 5).
- **Reloaded** (`race_order.gd`): the same lap counter at node 0 and status; order = finished cars by finish time,
  then the running ones by (lap − 1) × nodes + the fractional node (segment + share of the way to the next node, the
  tie-break `+0x39d` folded in); no traffic in the order; time trial 1/1 (no records). Laps default 2. Deviation: a
  reverse over the line takes no lap off (the highest lap reached counts; nfsse-reloaded docs/PORT_STATUS.md).

## Track node modes and the end of the road (ported in nfsse-reloaded `track_modes.gd`, `race_end.gd`)

Static reading of every reader of TRI node byte `+0x07` (nothing run in emulation). No mode changes the
physics, the walls or the camera; the game uses it for sound, geometry, the mirror background and the crash walls.

| Mode | Meaning (judged from screenshots) |
|---|---|
| 3 | normal road; 1 and 16: road with other roadside geometry; 0 and 2: single nodes where those stretches change |
| 4 / 7 | tunnel (7: CL2) |
| 9 | gallery with windows (AL3); 12, 13: covered galleries (TR3) |
| 5 | bridge |
| 8 | CL3 redwood canopy |
| 11 | grandstands (TR2) |
| 14 / 15 | sound source left / right; 17 like 14 near the TR7 start |
| 18 | bridge plus a sound source on the right (TR6 waterfall) |

- `0x4008c` (car tick, called at `0x416b2`) sets car flags: `+0x4aa` tunnel = modes 4, 7, 9, 12, 13; `+0x4ae` =
  tunnel or 8 (never read); `+0x4c6` = 5, 18 (bridge); `+0x4ca` = 14, 17 and `+0x4ce` = 15, 18 (roadside sound
  source, left / right). Only the sound reads them.
- Drawing (`0x4f736`, `0x4f841`, `0x4ff37`) uses the mode as the row of the detail tables (see Layout).
- Mirror background `0x5adbc` (from the mirror block `0x5be3e`, uses the mode of camera segment − 3): modes 4/7/9
  fill grey, 6-bit (32,32,32) at `[0x5d5d4]`; mode 8 dark green (0,32,0) at `[0x5d5b0]`; no horizon in either
  case; colours by `0x55790` (nearest palette entry; the palette entries were not traced). The main-view horizon
  `0x4a9d0` has no check: the tunnel roof covers it.
- Crash mode walls (`0x1d173`, `0x1d293`, `0x1d364`, not ported): barrier + 1.0 m (`[0xa5c8]`) with a fence or in
  mode 5, otherwise barrier + 3.25 m (`[0xa5cc]`); mode 4 adds a third plane, probably a ceiling.

**Race status and the take-over** (`0x5162c`, read by the input routine `0x10400`). Open road: segment < 12 gives
status 1 and the car's z is held at ≥ 18 m (`0x516a2`); segment > `[0x5c164]` (= nodes − 181, `0x63959`) gives
status 2 (finished). Circuits: by the lap counter (lap below 1 → 1, above the race's laps → 2; "Race positions and
results"). A status ≠ 0 hands the car to `0x10180`:
- Phase 1 (state 1): throttle off, handbrake on, full lock (30 units) for 6 ticks towards the nearer barrier,
  then full lock the other way.
- Phase 2 (state 2), once the car is within 11.25° of square to the road: brake 250, steering follows the
  lateral speed by ±3 units per tick up to about 25, yaw rate −1/8 per tick, car-frame `+0x68` set to 0.
- Every tick of the take-over: car-frame `+0x60` and `+0x68` lose 1/8.
- Car fields: `+0x4fa` counter, `+0x4fe` state, `+0x4f6` offset, `+0x502` steering of the take-over.
Not confirmed by emulation or in the game.

### Crash-type one-shots, camera geometry and panning (emulated: `verify/emu/sound.py oneshots`, 400 cases exact)

- **Landing** (slot 37): the only caller of `0x52ea8` is `0x38b44` (inside `0x38808`). It fires on the landing tick
  after more than 10 ticks in the air (`+0x401` set to −2, +1 gives −1), for the view car `[0x4dd58]` only, as
  `0x52ea8(-1, type 4, kind 1, |+0x58|)` with distance 1 and angle 0 in every view. `0x52c38` maps type 4 / kind 1
  to slot 37 whatever the force: no vertical-speed threshold, no volume by impact (the `|vy|` passed is the speed
  after the landing reset, often 0). Full volume, centred, pitch 64 plus the slot's random detune (±250 cents).
  Slot 37 is itself one of the crash samples (33..37). Whether this is the "crash sound after a big landing" is
  not confirmed in the running game.
- **Slot table `0x52c38`** (force = integer part): type 13 → 32 (shift); 2/9 → 35 (wall); 2/10 → 33 (prop);
  4/1 → 37; 2/1 → 36 above 80, 34 above 22, 35 above 16, else 33; other types → 36 above 110, 34 above 60, else
  33; types 12 and 14 → none. Crash mode (`0x1e1e7`): `0x52e40` multiplies the force by 20; type 4 (wheels down) is
  always slot 37, type 2 picks the slot by impulse × 20 (`0x1e1b0` takes the geometry from car `+0x88`; threshold
  `[0xa5d4]` = impulse + 0.5, `[0xa5d0]` = 10, counted down by `0x1c878` / `0x1c881`).
- **Wall** (`0x40509`): cockpit views (`[0x49ecc]` ≤ 1, camera mode `[0x63df4]` ≤ 1) use distance 1 and angle `0xd7`
  for the right wall (lateral offset > 0), `0x28` for the left; other views use the camera geometry `0x7fb58`.
  A type-0 wall above 6 m/s across plays slot 35; a wall with fence type ≠ 0 (or below 6 m/s) is silent.
  **Prop** (`0x1ef72`): camera geometry in every view, within ±9 segments of `[0x49f04]`; slot 33, no force.
- **Camera geometry `0x7fb58`:** distance = octagon estimate (larger of |dx|, |dz| + 1/4 of the smaller, then the
  same with |dy|); angle = camera yaw `[0x49f10]` − atan2 (`0x3e7ec`; 0 = +z, positive towards TRI +x); a source left
  of the camera gets pan 0. Outside views: the engine pans by that angle (`0x537b3`); front and rear squeal and the
  horn (`0x5316c`, centred below distance 2) too; inside, the front squeal pans by −`+0x411` × 6, the rear is
  centred (angle `0x80`). The squeal pan sign: the EXE negates `+0x411` (`0x7fd21`).
- **Track-section sounds:** see "Wind / road noise" and "Roadside loop" above (bridge wind, TR6 tunnel slot 80,
  roadside loops; ported and emulated). `0x52ecc(voice, slot, pitch, vol, [pan])`: slots 0x20..0x25 and 0x50
  always start anew (one-shot path); for other slots the same slot on the voice is updated, a different slot ≤
  0x25 that is still playing blocks the start, anything else starts; `[0xded0]` (global mute) forces volume 0.
  Track numbers (`[0x4da12]`): cy 0, cl 1, al 2, tr1 3, tr2 4, tr6 5, tr3 6, tr7 7, tr4 8.
- **Police sounds** (not ported): `0x800a0` siren slot 98 on voice 9; while the view car is in a tunnel slot 100
  plays on voice 11 every 4 ticks (`0x8053d`); `0x530b0` plays slot 97, driven by `[0xa814]`.
- Open: the mixer's volume-to-loudness curve (assumed linear), car-to-car sounds (`0x1c769`), the wall trigger
  `0x404f0` itself (read, not emulated).

## Animated props (ported in nfsse-reloaded `main.gd`, `verify/emu/prop_anim.py`)

The scenery drawer `0x59490` (one placed prop per call; type 1 = 3D model through `0x66738`, the texture set at
`0x66f14` + 0x138 × byte `+2`) picks the texture of a bitmap (type 4) at `0x595f6`..`0x59639`:

    lod   = byte [0x1458c + arg] if placed prop +8 != 0, else [0x14604 + arg]   (arg = eax of the call; 0..3)
    slot  = descr+2  (+ 4 × ((clock / descr+9) % descr+8)  if descr+0 & 4)
    tex   = [0x61ed8 + 4 × (slot + lod)]

with clock = the race clock `[0x65c94]` (60 Hz, +2 per 30 Hz tick, 0 at the race init; signed `idiv`). So the
frames of an animated description are the next object slots after its own (description `+2` = slot × 4), `+8` is
the frame count and `+9` the clock ticks per frame (1/60 s); the frame runs on the one global race clock, so all
props of a description (and descriptions with equal values) are in step, it loops forward from frame 0 and
does not depend on the distance or the prop's position. Two-sided bitmaps (type 6, `0x59657`) are never animated:
side 1 takes `+2`, side 2 `+3`, both without the flag test (the flag bits 0 / 1 there pick the sides' corner order).
Emulated for every animated description of all TRI files over clock 0 ... 600 with LOD 0 and 2: identical to
`(clock // delay) % frames` (`verify/emu/prop_anim.py`, 29 descriptions). The frames themselves are in the FAM
(FORMATS.md "Track texture families": open roads one FSH per slot, circuits one FSH with shapes `NN00`).

Animated descriptions (`toolkit/nfsse/fam.py anim`; description: what, frames × ticks per frame, placed props in
brackets; none on AL2, AL22, AL3, CL1-3, CY1-3):

| Track | Animated descriptions | Unplaced |
|---|---|---|
| AL1 | 21 steam locomotive, flickering headlight, 3 × 15 (1) | 1 |
| TR1 | 39 fan, 4 × 7 (2) | 12 (no frames in the FAM) |
| TR2 | 24 / 27 red / blue pennant 3 × 9 (4 / 3), 30 EA Racing flag 3 × 9 (3), 38 fountain 4 × 2 (12) | 39 |
| TR3 | 1 / 35 waterfall 4 × 8 / 4 × 7 (4 / 4; 10 × 70 / 80 m; the same frames, so neighbouring planes drift out of phase), 25 spray 3 × 18 (13) | |
| TR4 | 1 neon cowgirl 4 × 15 (1), 6 / 9 blinking lights 2 × 2 / 2 × 3 (20 / 2), 12 neon wheel 5 × 4 (2), 17 light arch 2 × 10 (5), 20 "Cash Cabaret" neon 3 × 2 (2), 23 / 44 neon strips 3 × 14 (6 / 7), 26 barrier flashers 2 × 10 (6), 29 burning oil barrels 5 × 16 (98) | 21 |
| TR5 | none placed | 12, 39 (no frames in the FAM) |
| TR6 | 13 water, 4 × 4 (6) | |
| TR7 | 0 foundry sparks 4 × 7 (13), 29 pouring molten metal 3 × 5 (9), 40 chevron sign with running lights 2 × 18 (25) | |

## Lights in the tracks (research, nothing patched)

The game has **no lighting**: everything is drawn unlit. No light, headlight, darkening or lit-patch effect is
documented in the EXE. The node mode of a tunnel (4, 7, 9, 12, 13, byte +7 of a TRI node, see FORMATS.md "TRI track files") only drives sound, the
roof structure, the rear-view mirror fill (grey for 4/7/9, dark green for 8) and the crash walls. All light is
**painted**: (a) lamp fixtures and glow halos in the tunnel ceiling / wall terrain textures, (b) bright light pools
painted into tunnel road textures, (c) roadside sprites (street lamps, fire, neon, flashers), some animated
(`0x595f6`, global 60 Hz race clock, frame = clock // delay % frames). Car lights: the tail light palette entry
changes with the brake (`0x66921`), the police lights toggle every 15 ticks (`0x66971`); there are no headlights.
The game has no day/night lighting; the evening / weather look is the `T01` texture variant (horizon, backdrops,
some sprites; M = mirror cheat, R = rally cheat, FORMATS.md "Track texture families"). Colours below are from the
001 variant (T not sampled; TR6 T has warm white tunnel lamps instead of blue). Source: TRI files and `ETRACKFM/*_001.FAM` read with `tri.py`, `fam.py`, `fsh.py`;
lamp positions inside tunnels were computed from the UVs of the converted track model. [s]

**Tunnel lamps are texture tiles.** A terrain chunk is 4 nodes, its strips run u = 0..2 along the road, so one
texture tile covers **2 nodes (about 12 m)** and a lamp painted once in a tile repeats every 2 nodes. Strips
k = 0..9 across the road: 0 / 9 ceiling or top, 1 / 8 upper wall, 2 / 7 lower wall or shoulder, 3..6 road. Lateral
values are metres along the node's right vector, heights metres above the node; on the CY tracks the node lies at
one road edge.

| Track | Tunnel nodes | Lamps | Light colour (estimate) |
|---|---|---|---|
| CY1 | 1064-1171 | round ceiling lamp (texture 12/C000), 2 rows (lateral -1.3 / +10.4, h 8.0 m), 108 | cold / neutral white (255,250,240) |
| CY2 | 592-767 | fixture on the ceiling edges (12/B000), lateral -1.6 / +18.2, h 7.9 m, 176 | warm white (255,235,190) |
| CY3 | 276-483, 1596-1843 | transverse light band in the ceiling centre (6/C000, h 7.7-8.0 m), 456; pairs of small lamps on the lower wall (6/B000, h 1.2-2.7 m), 416 (not in the gaps 7/B000 = vent) | sodium: band (255,200,130), wall dots (250,160,70) |
| TR3 | 76-107, 328-351 | brass wall lamp above each window (06B0 left, 07A0 right, h 6.7-10.1 m), 28 + 28 | warm incandescent (255,230,160) |
| TR3 | 492-519 (barn) | no texture lamps; prop slot 34 (truss with one hanging bulb, 15 x 5 m), 6 placed every 4 nodes, lateral -2.4 | warm white (255,245,210) |
| TR4 | 1016-1023 + 0-15 (wraps), 88-91 | 2 x 2 amber ceiling bars per tile (06C0, h 6.1-7.4 m, lateral about ±4; 09C0 at 88-91, h 14-16 m) | sodium orange (255,160,40), the strongest |
| TR6 | 201-324 of the mine 199-546 | barred lamp on the upper wall (09B0, h 7.8-15.5 m, lateral about ±8.5), 124; nodes 325-546 are dark rock | cold cyan (110,235,255) |

**Tunnels without lamps** (nothing painted): AL1, AL3 (the gallery 1488-1559 / 1680-1691 has open windows, so
daylight), CL2, the short CY tunnels, TR1, TR2, TR5, TR6 from node 325, TR7 (it looks like a garage: only reflector
studs in the road, brick pillars and signs; no fixture found). Roads with painted light pools: CY1, CY2, CY3, TR4,
and the AL3 gallery (window light).

**Roadside lamp sprites.** A bitmap prop is a vertical quad centred on its foot point, its width along the node's
right vector (rotation 0: u = 0 at lateral -W/2, u = 1 at +W/2; rotation 128 mirrors it). For the curved street
lamps the pole is at the left sprite edge and the head at u about 0.85: **head = foot + (u_head - 0.5) × W across
the road**, height (1 - v_head) × H; left-side lamps use rotation 0, right-side ones 128, so the arm always points
to the road.

| Track | Slot | What | Placed | Head | Light |
|---|---|---|---|---|---|
| CL1 | 10 | curved street lamp, 7 x 10 m | 42, left | +2.9 m towards the road, 9.5 m high | amber, sodium |
| CY1 / CY2 / CY3 | 10 / 7 / 7 | curved street lamp, 4 x 9 m | 174 / 172 / 163, about every 10 nodes | +1.4 m towards the road, 8.4 m high | amber, sodium |
| TR2 | 5 | floodlight mast, 4 x 15 m | 38 | centred, 13.7 m | white |
| TR3 | 33 | lantern post, 1 x 8 m | 19 | centred, 7.2 m | warm |
| TR4 | 19 | globe lamp post, 3 x 17 m | 4 (start / finish) | centred, about 16 m | warm white |
| TR7 | 28 | curved street lamp, 5 x 14 m | 79, every 5 nodes | +1.7 m towards the road, 12.1 m | dim amber |
| TR7 | 22 | steel truss with 2 hanging lamps, 100 x 10 m | 6, left | at u 0.33 and 0.75, about 0.6 m above the foot | white |

No street lamps on AL1, AL2, AL3, CL2, CL3, TR1, TR5, TR6 (the thin posts on AL2 / CL3 and the plain poles or
truss towers elsewhere have no lamp head).

**Fire, glow and flashing sprites** (animation = frames × delay in 1/60 s):

| Track | Slot | What | Placed | Animation | Light |
|---|---|---|---|---|---|
| TR4 | 29-33 | **burning oil barrels**, 1.5 x 3 m, flame top about 2.3 m, the only fire barrels in the game | 98, nodes 440-832, both sides, about every 2 nodes | 5 × 16, 5 flame shapes (flickers) | white core, orange-yellow |
| TR4 | 26-27 | barrier with two alternating flashers | 6 | 2 × 10 | yellow-white |
| TR4 | 6-7 / 9-10 | blinking light, white (15 Hz) / aircraft warning, red (10 Hz) | 20 / 2 | 2 × 2 / 2 × 3, on-off | white / red |
| TR4 | 1, 12, 17, 20, 23, 44 | neon signs and strips, light arch | 1-7 each | 2-5 frames, colour cycling | magenta, cyan, red, blue |
| TR4 | 11 | lit facade (windows) at the tunnel portal | 6, nodes 1020-1024 | static | yellow-white |
| TR7 | 0-3 | foundry sparks, 5 x 5 m | 13 | 4 × 7 | yellow |
| TR7 | 29-31 | pouring molten metal, 2 x 18 m | 9 | 3 × 5 | white-yellow |
| TR7 | 32 | **foundry ladle with glowing molten metal**, 11 x 20 m, hangs from the crane; glow at u 0.76, v 0.79 (+4.1 m, 4.2 m high) | 9, left | static | white-orange |
| TR7 | 39 | furnace glow behind a steel frame, 62 x 45 m | 1 (node 60) | static | orange (218,137,28) |
| TR7 | 40-41 | chevron sign with running lights | 25 | 2 × 18 | white |
| AL1 | 19-21 | steam locomotive with flickering headlight | 1, node 1836 (inside the second tunnel) | 3 × 15 | yellow-white, +2.2 m, 2.6 m high |

No torches, braziers or cauldrons exist in any of the 16 FAMs; fire only on TR4 (barrels) and TR7 (foundry).

Open: the grey bar in CY1 12/B000 (ledge or light, taken as no light); the green squares on CY3 (slot 4, maybe exit
signs); colours of the T and M variants; which description places the 3D models with lamp textures (TR4 model 3, TR7
model 4); whether the road JSON of `tri.py` should export the prop description index (today only the type).

## Opponent AI (research, nothing patched)

Read from the code (7d21 EXE) unless marked. Nothing was emulated except the decoding of data: the `.PDN` files
through the game's Huffman decoder (`emu.huff_decode`) and the initial values of data tables (`emu.load`). "Racer"
= a computer opponent (car flag `+0x174` bit 2); traffic and the police use the same code with other flags. Segment
= TRI node (about 6 m), "progress" = car `+0x4c` (segments since the start), car `+0x48` = current node.

**Driving model: kinematic, not the car physics.** `0x51200` gives humans (`+0x516` < `[0x4da30]`) mode 2 (the
physics `0x382d0`/`0x408e0`) and every other car mode 3 (`0x7b34c`); in a single-player race the opponent never runs
`0x408e0`. Mode 3 keeps a scalar speed along the road, `+0x15c` (m/s, negative for oncoming traffic), a target speed
`+0x160`, a lateral offset from the node line `+0x80` (positive = right, written by `0x786d4` every 4 ticks), a
target offset `+0x164` and a lateral speed `+0x60`. Velocity = speed × road forward axis (`+0xa4`, road frame
`+0x8c..+0xac` from `0x7dbd8` at every segment change) + `+0x60` × road side axis (`0x7d4aa`..`0x7d8a3`); it only uses
the car's own forward axis while the body yaw differs from its target by 2 units or more (after a hit). Position
update `0x7be0a`: `pos += v × (1/32 + 1/512 + 1/128 + 1/2048)` = v × 0.0415 per tick, i.e. **1.245 × v/30**: an AI
car covers about 25 % more ground than its speed field says (the player moves v × `+0x506` = v/30, `0x4127c`). Gravity
0.407 per tick while not on the ground (`0x7be03`); `0x7bebe` keeps the car on the road plane.
- *Body yaw is cosmetic.* `+0x18` (yaw relative to the road) follows `+0x1c` through a yaw rate `+0x74` (±2.2 racers,
  ±1.2 others per tick, `0x7ba14`). `+0x1c` = `+0x60` × k(speed) (`0x7d815`, k by speed/5 m/s: 1.0, 1.55, 1.35, 1.35,
  1.1, 1.1, 0.8, 0.8, 0.5, 0.5, 0.3, 0.3, 0 from 60 m/s), **0 for oncoming cars**, and yaw is forced to 0 while
  progress < 150 (`0x7b993`). So lane changes are a sideways slide with at most a few degrees of yaw, none at the start,
  at 60+ m/s or for oncoming traffic: the "sliding without steering" seen in game.
- *Lateral control* (`0x7d4eb`, once per segment): error = `+0x164` − `+0x80`; desired lateral speed = clamp(error ×
  gain, ±max) (`0x7cf04`: racers gain/max from the driver record `+0x69`/`+0x65`, 0.30/s and 3.8 m/s for all but
  two records; others 0.25/s, 3.2 m/s); `+0x60` moves towards it by |desired|/16 per step, 0.7 per step when it has
  to change sign.
- *Speed control* `0x7cf98`, called once per segment change with n = ticks since the last call + 4 (racers; police
  chase + 6, others + 8). Below the target: speed += A(v) × r × n, where A is a per-car table of 100 values (m/s
  per tick, index = whole m/s + 1) taken from the car's `.PDN` (`+0x1c`, copied to car `+0x178` by `0x1e9cc`) and r
  the acceleration rubber band (below); A is 0 from the car's top speed on (Viper 71, Diablo 90, F512TR 85 m/s;
  0–60 mph from the table: Viper 4.6 s, Diablo 4.7 s; same numbers ×1/1.245 on the ground). No acceleration while
  the race clock `[0x65c94]` < 310 (**start**, `0x7d0a7`), while airborne (`+0x3fd` = 0), outside the barriers when a
  human is near, and during a fake gear change (`0x79ef5`: crossing a `.PDN` shift speed (`+0x1ac`, 6 values) sets
  a pause of 3–5 updates, table `0x174d0`; the same code makes rpm `+0x3c1` for the engine sound). Above the target:
  speed −= 0.35 × n (racers; 0.7 others); a racer more than 10 m/s too fast shows brake lights (`+0x3b9` = 0x11,
  −4 per update otherwise). Heading error > 6 units at > 7 m/s costs speed (`0x7d120`).
- *Crash triggers*: |`+0x18`| > 32 units (45°) for racers and the police, 22 for traffic (`0x7b8d8`) → crash mode 4
  (`0x1ca9c`, rigid body) with sound 0x52 near a human; |`+0x18` − `+0x1c`| > 10 units at > 9 m/s gives tyre squeal
  (`+0x405/+0x409`). At a barrier the lateral velocity is reflected (`0x7b178`, ×1.25 removed).

**Planner** `0x7a040`, every 4 ticks for all non-human cars (`0x1c8b4`), in list order. Leading human = most
progress, `[0x7d48c]`. Lateral position → **lane bin** 0..7 with the lane width w (table `0x7d15c`): < −3w, −3w..−2w,
−2w..−w, −w..0 (bins 0..3, left of the node line), 0..w, w..2w, 2w..3w, ≥ 3w (4..7). With L/R = node lanes (`+4`
nibbles) the left lanes are bins 4−L..3, the right lanes 4..3+R; bins 3−L and 4+R are the shoulders. Three options
are scored: left (bin − 1), stay, right (bin + 1); highest wins (stay wins ties, `0x7ad14`). The target offset is the
centre of the chosen bin, `(bin − 4) × w + w/2`, clamped to barrier − half width (`0x7adb3`), plus a fixed per-car
offset `+0x33c` (racers: one of four values of the driver record `+0x79..+0x85`, chosen at placement `0x7e5e4`;
0 for Head To Head). Racers get **no racing line**: they drive lane centres. Score terms (in m/s-like units):
- base: left −1 (oncoming: left +1, right −1);
- start hold: Head To Head (`[0x4da20]` = 1), progress < 60, within 5 segments of the player, not on a shoulder: stay
  +70 (`0x7a560`); races with more cars, progress < min(200, 100 + 5 × car model): stay +7000 (`0x7a4ce`);
- Head To Head only (`0x7a71e`): −3 for an option on the left half (bins < 4), −5 on the right half for oncoming cars;
- lane ending within 11 nodes: +40 towards the remaining lanes (`0x7a7fb`, `0x7a8ab`);
- shoulder option: −15 racers, −38 others, another −100 if verge to barrier is narrower than the car (`0x7a8b9`);
  option off the road: −1000 (`0x7ab2c`);
- **speed loss** (`0x78a80`): `0x78c88` scans the cars ahead (sorted list; 27 segments, racers against oncoming
  cars driver record `+0x6d`, 12 for Head To Head) and gives per option two follow speeds of the first car ahead
  in it: F1 = its speed + 1.71 m/s × (gap − 2), F2 = its speed + 5 m/s × (gap − 2). Penalty
  0.8 × (target − F1)⁺ + 0.5 × (target − F2)⁺ + 1.0 × (speed − F1)⁺ + 0.1 × (speed − F2)⁺; the target is then capped
  to F1 of the current lane (**following**). While a lane change runs, `0x7850c` keeps the cap of the car ahead if
  the move would not finish before reaching it;
- **overtaking** (`0x78db9`): own speed > 10 m/s, the car ahead in the own lane is a racer or human 3–15 segments
  ahead, slower, and the neighbour lanes are faster: if moving one lane (5 m at the lateral speed) takes longer than
  half the time to close the gap, F1/F2 of the own lane are set to 0, which makes "stay" lose;
- **blocking** (`0x79b60`, racers only): for each human with the AI node in [human node − 1, human node + record
  `+0x5d`) (Head To Head 15 segments), the human at least record `+0x61` metres behind along the road (5 m) and AI
  progress > 134: +7 to the option towards the human's bin. Records with range 0 (D, G) never block;
- after the finish (`0x79e28`): +100 to the left (even car model) or right (odd) once 10 segments short of
  the stop point (below).

**Horn** (`0x79d0a`, read): a racer honks when it is behind a human (node), in the same lane bin, on an open road
(`[0x5bb80]` = 0), and closing fast: |speed of car 1 (`[0x5c270]`, so always the first opponent)| > 20 × gap in
segments, i.e. gap < 0.3 s at 6 m per segment. Also when it passes a human who has been stopped by the police
(mode 1), 5 segments behind it or 2 behind car 0, at > 15 m/s (`0x79dc6`). The random factor at `0x79d5d` is always 0
(8-bit random × 10 >> 16), so it honks on the first check. `0x80a60` starts a honk only if none is running
(`[0x17778]` = 0): one honk at a time in the whole race, length 5 + random(15) ticks (`[0xdf48]`, `[0xdf4c]`),
played by `0x80974` from the sound pass (`0x51f6d`, per tick: assumed) with distance volume and Doppler (`0x7ff88`).
While blocked the check repeats every 4 ticks, so it is a series of short honks with gaps of 0–4 ticks.

*Traffic honk* (`0x7aca9`..`0x7ad0f`, in the planner, so every 4 ticks per car; read 2026-12-14, not emulated): a car
that is not a racer or police (`+0x174` & `0x404` = 0, `+0x174` bit 3 clear), drives oncoming (`+0x175` bit 4), is in
the inner window of a human (`0x77cfc`, see "Far from the player"), moves (`+0x15c` ≠ 0), while the radar detector
level `[0xa814]` is 0 (no police car near) and the follow value of its own lane from `0x78c88` / `0x78a80`
(`[esp+0x48]`, starts as the target speed `+0x160`, which is negative for oncoming cars) is above −3 m/s (assumed:
something is in its lane in front of it), honks with chance 35/256 (8-bit random < 0x23). It calls
`0x80a60(car number +0x516, horn kind +0x469)`; `+0x469` is the `.PDN` dword `+0x1c8` (copied by `0x1e9cc` at
`0x1eab5`).

*Horn player.* `0x80a60` (nothing while a honk runs): a car number below the racer count `[0x4da2c]` (racers and
humans) is replaced by car 1 with kind 1, so a racer's honk always sounds at car 1; the racer calls (`0x79db1`,
`0x79dff`) pass kind 0 anyway. The length is 5 + random(15) calls (`[0xdf48]` = 5, `[0xdf4c]` = 15). `0x80974`
counts it down once per call and plays on **voice 4**:
- slot = table at *code* `0x7fa80` by car number (copied to the stack by `0x80ab0`, 10 entries): cars 0 and 1 →
  **65**, cars 2–9 → **63**. Slot 65 is the horn of the opponent bank (`O…mb.bnk` / `traffcO.bnk`, 0.32 s loop),
  slot 63 the short horn of the collision bank (`COLLSWWT` etc., 0.18 s loop, range 12). Traffic is car 3 and up
  (see "Car slots"), so **every traffic honk is collision-bank slot 63**; the kind does not pick a sample.
- pitch = table at *code* `0x7faa8` by kind (`0x80ad4`, 10 entries) × Doppler / 256, at most 127 (`0x52ecc`):

  | kind | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 |
  |---|---|---|---|---|---|---|---|---|---|---|
  | pitch | 64 | 64 | 100 | 90 | 80 | 70 | 60 | 50 | 45 | 40 |
  | cents at range 12 | 0 | 0 | +675 | +488 | +300 | +113 | −75 | −263 | −356 | −450 |

  Kinds per traffic model (`.PDN` `+0x1c8`): CRX 2; BMW, JETTA 3; SUNBIRD, WAGON 4; PICKUP, PROBE 5; AXXESS, JEEP,
  LEMANS 6; RODEO, VANDURA 8; COPMUST 0 (the police never takes this path). The racers' `.PDN` hold 5, unused.
- Doppler `0x7ff88`: d = octagon distance (x, z) from the camera, Δ = d − d of the last call (car `+0x3a1`); factor
  = 256 × 27.8 m / (27.8 m + Δ) (`0x1bcccc00 / (Δ + 0x1bcccc)`), so approaching raises the pitch. It is 0 when the
  view changed since the last call (`+0x3ad` ≠ `[0x49ecc]`) or |Δ| ≥ 9.375 m; then nothing is played in that call
  (the length still counts down).
- volume = 127 × (32 m − distance) / 32 m from the camera geometry `0x7fb58` (0 from 32 m on), then through the
  curve at data `0xdf50` (`0x53084`); pan from the same call (`0x52ac8`).
- Voice 4 is shared with the front tyre squeal, crashes and the shift sound (see "Car sound"): `0x52ecc` takes it
  over from slots > 37 (squeal) at once, but waits while a one-shot ≤ 37 (shift 32, crashes 33–37) still plays.
  When the length has run out `0x80974` stops voice 4 if it holds slot 63–65 (`0x80a31`).

The player's own horn (`+0x4ba`) has no effect on the AI unless the cheat EXPLODE (`[0x174a4]`, cheat names
`0xc48c`, bytes − 0x63) is on: then every AI car within 10 segments is thrown into crash mode with a 25/25/25 spin
(`0x7ac03`, `0x78370`).

**Target speed** of a racer (`0x786d4` → `0x7e64c`, every 4 ticks):
`top[chunk] × (0.8 + 0.203 × (K − dθ)/K × rec+0x59) × rb(gap) × topf × rec+0x55 × startboost`, then the
follow cap above and a second start boost (×(1 + 0.123 × (65 − progress)) for progress < 65, `0x7ae59`):
- `top` = byte 0 of the TRI AI record of the 4-node chunk (FORMATS.md "TRI": byte 0 top, 1 police threshold, 2 traffic speed, m/s; table
  `[0x174a0]` = file `+0x15b0c`), scaled once at load by 1.00–1.04 per track and stage from node 30 on (`0x4f27f`,
  tables `0xd12c`/`0xd1d4`). `0x4f2d0` can dump the table as `TrackSlices.spt` (developer tool).
- dθ = |orientation(node) − orientation(node − 1)|, K = `.PDN` `+0x14` (car `+0x168`; Viper 18 units, Diablo 15,
  Supra and traffic 255): the factor runs from 1.0 on a straight down to 0.8 at a turn of K per segment.
- `topf` = `.PDN` `+0x18` (car `+0x170`): Viper, Diablo, Supra, F512TR 1.0, ZR1 0.98, 911 0.96, RX-7 0.94, NSX 0.92.
- rb = **rubber band** by gap index i = (AI progress − leading human progress) / 10 + 10, clamped 0..20 (i = 10 for
  −9..+9 segments). Factor = driver record table (`+0x01`, 21 values) × global table: Head To Head `0x7d318`
  (2.0 for i 0–3, i.e. ≥ 70 segments behind; 1.8, 1.8, 1.6, 1.4, 1.2, 1.1; 1.0 at i = 10; ahead 0.97, 0.92, 0.9,
  0.85, 0.8, 0.75, 0.7, 0.65, 0.65, 0.6), other race types `0x7d36c` (similar, 1.0 for i 9–11). The product with
  the other factors is clamped to 0.8..1.2 while the AI is between 20 segments behind and 53 ahead of a human
  (`0x7bf94`). rb = 1.0 while the leading human stands (< 2 m/s, mode 2); no boost above 1.0 while it crashes.
  All values are the defaults of `0x63f50` (struct `0x7d2bc`); no file overrides them.
- After the finish (`0x5162c` = 2) the target is 0 once (car model / 2) × 2 segments past the finish (`0x7e94f`).
- Acceleration rubber band r (`0x7d024`, same index, struct `0x7d2bc`): Head To Head `0x7d3c0` 9, 3, 2, 2, 1.5 ×4,
  1.2, 1.0, **1.0**, 0.8, 0.8, 1, 2, 6, 9 ×5 (also large far ahead); others `0x7d414` 9, 3, 2, 2, 1 ×8, 5, 9 ×8. Not
  applied while the leading human stands or crashes. Braking is not scaled.

**Driver records** ("personalities"): 9 records of 0x8d bytes at data `0x14070` (`[0x5d8f4]`, set at `0x583e0`),
letter A..I at `+0`, picked per opponent through the 8×7 letter table `0x14038` (`0x583ec`) by a row from
`0x7dde8`: race type `[0x4da20]` 1 → row 5 (all H) or row 6 (all I) when `[0x4da28]` bit 2 is set (a hidden key toggle,
`0x44c72`); 2 → row 3 or 4 (car 2 and car 3 same model or not); 3 → rows 0–2 by the player's car; 0 → row 7 (no
opponents). The strings after the table (`0x17514`) name the rows: Tournament Fast/Med/Slow Class, Pack Mode, All
Cars, Head To Head, TESTOSTERONE, NO PERSONALITIES (mapping assumed from the order). Rows 0–4 are all "ABCDEFGH",
i.e. by the opponent's grid slot (see "Start grid"). Fields: `+0x01` 21 rubber band factors (A 1.5 far behind … 1.0; G 0.7 behind, 0.9
ahead), `+0x55` top speed factor, `+0x59` curve factor, `+0x5d` block range (segments), `+0x61` block distance
(m), `+0x65`/`+0x69` lateral max/gain, `+0x6d` oncoming lookahead, `+0x79..+0x85` lane offsets, `+0x89` chance to
re-pick the offset at a segment change (`0x7dd63`: random(0..255) × value >> 16 = 1 never happens with values
≤ 50); `+0x71`, `+0x75` are not read. **H** (Head To Head): all factors 1.0, block 15 segments / 5 m, lateral 3.8 /
0.30, lookahead 12, offsets 0. The TESTOSTERONE flag also replaces `+0x55`, `+0x59` and the record rubber band by
1.0 and stops police spawning (`0x7a09d`). There is no difficulty option for opponents in the menus.

**Crashes, off-road, start, finish.**
- Car against car above the threshold (`0x1e314`, `[0xa5b0]`), the yaw limit above or EXPLODE → mode 4 (rigid body,
  `0x1cfe0`, as for the player). When the body is upright and its timer has run out, or at once when no human is near
  (`0x1dee4`), `0x7daec` puts it on the road and `0x1cd40` switches to **mode 5** (`0x7d9e4`): the yaw rate decays,
  target speed 0, mode-3 tick. It stays there while a human is within the window of `0x7bf94` (20 segments behind
  to 53 ahead); once out of it the car is reset aligned to the road at speed 0 in mode 3 (`0x7da5f`) and starts
  again with full acceleration. `0x7c030` (player reset after a crash, `0x1d8b3`; police stop) also releases
  crashed racers that lie within the barriers.
- The planner never targets beyond the barriers; outside them speed is zeroed or the car bounces back (`0x7bd67`).
- Start: placed by `0x7cac8`/`0x7c7e8`/`0x7ccc0` (see "Start grid"); waits for clock 310 (5 ticks after the displayed 0:00), then accelerates
  with both start boosts and holds its lane (Head To Head: +70 while beside the player).
- Finish: pulls to one side and stops a few segments after the line (above).

**Far from the player** (read from the code, 2026-12-07; not emulated, not seen in game).
- *Every racer is simulated in full, at any distance.* The per-tick car loop `0x51dfd` calls the mode routine
  `[0x5c1b8 + 4 × mode]` (filled at `0x50526`: 3 = `0x7b34c`, 4 = `0x1cfe0`, 5 = `0x7d9e4`, 6 = `0x7e0c8`) for every
  car in the sorted order `0x5c298` that has `+0x51a` bit 4 (set for every car at creation, `0x513f2`; the police
  car only while its chase runs, cleared at `0x7c4c6`) and mode ≠ 0. There is no distance test there, nor in the
  planner `0x7a040` (every 4 ticks, all cars not in mode 6) and its target speed call `0x786d4`, nor in the speed
  controller `0x7cf98` (per segment change of the car itself).
- *Whole-track data, no loaded window.* The mode-3 code (`0x78000`..`0x7e800`) and the helpers it calls read the
  track only through the node table `[0x57430]` (masked with `[0x5bb88]`, the whole TRI node list) and the TRI AI
  records `[0x174a0]`. None of them touches the drawing's block ring `[0x565e8]` (64 blocks around the camera car) or
  its streaming state. An opponent can drive anywhere on the track, far outside what is loaded or drawn around
  the player, with the same road frame, lane data and speeds as near him.
- *Racers are never parked.* The traffic window (`0x77de8` → re-placement `0x7cac8`, parking as mode 6 at
  `0x7cee2` in `0x7ccc0`) is called by the mode-3 tick only for non-racers or racers with progress < 2 (`0x7b3b7`),
  and `0x7ccc0` parks a racer only when `[0x4da9e]` = 9 (meaning not traced). Traffic and the police exist only in
  the windows around the humans, so a racer far ahead drives an empty road.
- *What distance does change.* Two windows per human, rebuilt from his progress p by `0x77f70` / `0x77f98`
  (records at `0x7d29c + 12 i`): inner [p − 12, p + 43) (`0x77ca4`, asked through `0x77cfc` = "near") and outer
  [p − 20, p + 54) (`0x77c20`; `0x7bf94` tests the same range on nodes). With more than 2 racers (`[0x4da2c]` > 2,
  e.g. a tournament) `0x77cfc` always answers "near", so the inner-window rules below apply only to Head To Head
  and single races.
  - Outside the inner window: the body yaw `+0x18`, `+0x1c` and the yaw rate `+0x74` are zeroed at every tick
    while `+0x18` ≠ 0 (`0x7b4ad`), so the car drives straight in its lane slides (no tyre squeal; the yaw crash
    trigger `0x7b8d8` can practically not fire [inferred]); no shoulder drag on open roads (`0x7bb70`: speed ×
    255/256 per tick in a shoulder bin from progress 70 on, only near); beyond the barriers no stop and no bounce
    (`0x7bdab`: near → speed 0 or `0x7b178`; far → only the yaw is zeroed); no crash sound (`0x7b913`), no random
    honks of oncoming traffic (`0x7aca9`).
  - Outside the outer window: the target speed product is not clamped to 0.8 ... 1.2 (`0x7e8ec` / `0x7e904`), so
    the full rubber band applies (Head To Head: up to 2.0 far behind, down to 0.6 from 100 segments ahead); a
    crashed racer is put back on the road at once (`0x1deee`) and leaves mode 5 (`0x7d8ee`, `0x7da56`).
- *Player standing still.* While the leading human stands (< 2 m/s, mode 2) the target rubber band is 1.0 and the
  acceleration rubber band is off (see "Target speed"), so a racer far ahead keeps its full, unbanded target speed
  (instead of the 0.97 ... 0.6 factors ahead of a moving player) until the finish, then stops a few segments past
  the line and pulls aside (`0x7e94f`, `0x79e28`).
- Open: the segment search `0x5056c` (whether it can lose the car at high speed is a speed, not a distance
  question); car-to-car contacts (`0x1c878`) at a distance (irrelevant without other cars there); what `[0x4da9e]` =
  9 means for `0x7ccc0`.

**Shared with traffic, and contact (pointers only).** Traffic and the police are mode-3 cars of the same planner
and controller (flags: `+0x174` bit 2 racer, bit 3 police chase, `0x404` racer or police, `+0x175` bit 4 oncoming,
`+0x176` bit 1 forced stop); they use the global values of struct `0x7d2bc` instead of a driver record and the
TRI AI speed records (below), keep their lane when alone in it
(`0x7a6af`), and park as mode 6 when they leave the traffic window (`0x7cee2`, see "Car slots"). Police: `0x79500`
(spawn at TRI `+0x1a` spots), `0x79728`, `0x781ac` (end of chase). Car-to-car: `0x1c878` per tick → `0x1c6a4`,
`0x1e314`, `0x2afb8`; what a contact does to an AI car is in "Car-to-car collisions".

**Traffic and police speeds** (`0x786d4`, every 4 ticks for every car that is not a human; read 2026-12-14, not
emulated, not compared with the game). Records = the TRI AI speed records `[0x174a0]` of the chunk node / 4, bytes
in whole m/s (compared as `byte << 16` with speeds in 16.16 m/s). k = a per-car factor drawn at every placement
(`0x7cd18`, `0x7ce2c`: random one of struct `+0x38..+0x44` = 1.0, 0.9, 0.7, 0.8, stored in body `+0x90`; 0 for
racers, `0x1ea0a`). `0x7e548(car, v)`: v > 0 → max(v × k, v − 13.4 m/s, 8.9 m/s); v ≤ 0 → v × k.
- *Same direction* (`0x788f1`): target = `0x7e548`((struct `+0x48` = 150 m/s + speed of the leading human) / 2),
  then capped by `0x7e548`(**byte 2**) (`0x789c3`). The first term is always above the second (it is at least 61.6
  m/s), so the cruise speed is in effect **max(byte 2 × k, byte 2 − 13.4, 8.9) m/s**. Last cap `0x7e64c` (non-racers,
  `0x7e66b`): **byte 0** × a factor by the *player's* car type (car 0 `+0x48a`, table data `0x174b0`: 0.92, 1.0,
  0.93, 0.93, 1.0, 0.95, 0.9, 0.9), 0 while the player crashes (car 0 `+0x4f2` ≠ 0, literal reading: traffic and
  police then brake to a stop). The speed controller (above) reaches it at the car's own `.PDN` acceleration
  table, which is 0 from the model's top speed on.
- *Oncoming* (`0x788b5`): target = −k × a speed by the speed of the car named by the first word of traffic window record
  `0x7d29c + 12 × +0x158` (`0x78660`; assumed: the human whose window placed it): below 13.8 m/s 19.4; below 27.8 13.9; below 41.7 11.1; below 55.5 6.9;
  below 69.4 4.2; else 2.8 m/s. The TRI bytes are not used; the faster the human, the slower the oncoming cars.
- *Police*: with `+0x174` bit 3 and `+0x175` bit 2 (in front of the player) it matches the player's speed `+0x70`
  when 4 or more nodes ahead, or between −2 and +3 nodes while the chase timer `[0x7d4b8]` < 900, if the player is
  faster than byte 2 (`0x7894d`). The racer / police floor: leading human's speed + struct `+0x18` (20 m/s)
  (`0x7892a`).
- *Speeding* (`0x79ab9`, police `0x79728`): the police car within 5 nodes of the player and no chase yet
  (`[0x174a8]` = 0): if the player's speed `+0x15c` > **byte 1** of the player's chunk, the chase starts
  (`[0x174a8]` = 1, `[0x7d4b8]` = 0). So byte 1 is the police's threshold, about 10 mph above the signs
  (FORMATS.md "TRI"); traffic does not read it.
- Other readers of byte 0: the racer target `0x7e6ca` (above, "Target speed"), the load-time scaling `0x4f27f`, and
  `0x7d3f5` in the speed controller (keeps a per-car maximum at data `0x6ec44 + 0x1d2 × car` when the speed is
  within byte 0; meaning not traced).

**Traffic body.** `0x512e8` (car creation, after `0x1e9cc`): `0x2c920` sets body mass `+0x60` = `.PDN` `+0x10` and
inertia `+0x64` = `.PDN` `+0x0c` (with inverses) and the half extents `+0x74..+0x7c` = `.PDN` `+0x00..+0x08`;
`0x2c2d8` gives the bounding radius `+0x70`. If any half extent is 0 (all traffic models and COPMUST), they are
replaced by half the model dimensions at car `+0x64e` (x), `+0x652` (y), `+0x64a` (z) (writer not traced; assumed
from the model), car `+0x78` / `+0x7c` = length / width, `+0x84` = half width and **`+0xbc` = half height**
(`0x51359`). The racers' `.PDN` boxes are complete, so they keep them (car `+0x78` = 2 × half z, `+0x7c` = 2 × half
x) and `+0xbc` is not written here. Values of the traffic `.PDN` (16.16; half extents 0 in all of them):

| Model | mass | inertia |
|---|---|---|
| CRX | 0.5 | 1.5661 |
| WAGON | 0.8 | 1.5661 |
| AXXESS | 0.8578 | 1.5661 |
| BMW, JEEP, JETTA | 1.0 | 1.4 |
| SUNBIRD | 1.0 | 1.7 |
| PICKUP | 1.0 | 1.5661 |
| RODEO, VANDURA | 1.1272 | 1.4 |
| PROBE | 1.2 | 1.4 |
| LEMANS | 1.5 | 1.5661 |
| COPMUST | 1.1 | 2.2527 |

Open questions:
- The 1.245 position factor (`0x7be0a`) is read, not seen in game; if real, a Viper opponent with speed field 71
  m/s covers ground at 88 m/s.
- The meaning of `[0x4da20]` 0..3 (assumed: time trial, Head To Head, single race, tournament) and of rows 3/4.
- Whether `0x80974` (honk timer) runs per tick or per frame.
- Mode 5: other exits while a human stays near (only `0x7c030` found).
- The traffic-only rules (`0x78d3f`, `0x79728`) were skimmed, not read.
- Left/right naming of the lane bins follows the lane nibbles (high = left); not checked in game.

## Car-to-car collisions (research, nothing patched)

Read from the code (7d21 EXE, 2026-12-07), nothing emulated, not compared with the game. Everything below is a literal
reading unless marked (assumed). Body = the crash rigid body at car `+0xc0` (fields in "Crash mode"); its space is
(TRI x, y, −TRI z). 16.16 fixed point throughout; j = the normal impulse.

**Pairs (`0x1c878`, once per race tick after all car ticks, `0x51e40`).** It first counts down the sound gate
(`[0xa5d0]`; at 0 `[0xa5d4]` = 0.4), runs the planner `0x7a040` every 4th call, then walks the order list `0x5c298`
(bubble sorted by `0x518c0`: node `+0x48` ascending, ties by `+0x39d`). For each car i: humans get the police-stop
steering `0x1c800` and the prop test (see "Walls, crashes, props"); then, unless i is in mode 6 (parked) or
`+0x51a` & 6 ≠ 6, every later list entry j is a partner while partner node ≤ node(i) + 2, the loop breaking at the
first one further ahead. The partner needs `+0x51a` & 5 = 5. `+0x51a` is 3 for every car
(`0x5120c`) plus 4 (`0x513f2`); the police car loses 4 when its chase ends (`0x7c4c6`) and gets it back at a spawn
(`0x796d4`): so in effect every car takes part, the police only while chasing, and the partner's mode is not checked
(mode 6 included). Closed tracks: when node count (`[0x5bb8c]` × 4; 0x8000 × 4 on open roads) − node(i) ≤ 4, the
loop does not break and runs to total + 4 with index mod total, so near the lap end pairs are tested up to three
times per tick and a car among the first four of the list is tested against itself (j = 0 then, no effect beyond
fixed-point round trips; assumed harmless).
- Broad phase: r = body `+0x70`(i) + `+0x70`(j), the length of the half-extent vector (bounding sphere, set at
  `0x1ea01`, Viper about 2.52 m); |Δx| < r and |Δz| < r of the car positions `+0x00`/`+0x08`. No height test.
- Pair a = the car further back (lower list index), b = the one ahead. Each pair is resolved at once and written
  back, so a car in several pairs sees the earlier results.

**Narrow phase.** `0x1c6a4(a, b)`: every car not in mode 4 is loaded into its body by `0x1cbb0`: body pos = car pos
(z negated) + up row × car `+0xbc`; vel = (−`+0x54`, `+0x58`, −`+0x5c`); force (0, −9.81, 0); w = (0, −`+0x74` ×
2π/256, 0) (`0x648`); rows from (−pitch, roll, −heading) (`0x2ccd0`) or, when car `+0x20` ≠ 0 (set every mode-3
tick, `0x7b3ae`), copied from the car's own matrix `+0x24` with signs flipped. A mode-4 car's live body is used as it
is. Then `0x1e314(a, b)`:
- `0x2b864(bodyA, bodyB)` (the alternative `0x257c0` behind `[0xa644]` = 0 is dead): point-in-box test `0x26324`,
  in this order (`[0xa638]` = 1): the 6 face centres of B inside A's box (x, y, z, then −x, −y, −z), the 6 face
  centres of A inside B, then the 8 corners of B in A and of A in B. First hit wins: contact point = that face
  centre / corner (world body space); normal = the axis of the face (face hits) or the axis of the other box with
  the least penetration (corner hits), signed so that it **points from B to A**. The impulse uses the hit of the last
  round that still overlapped (after the separation below). Half extents are the `.PDN` ones
  (`+0x74..+0x7c`), so the shape is the crash box, not PBS length/width.
- **Separation**, up to 32 rounds while the test still hits, with a displacement fixed in the first round
  (`0x2b312`..`0x2b852`; all switches `[0xa62c]`..`[0xa644]` are static 0, except `0xa638`): if a component of
  rv = vA − vB exceeds 20 m/s (`[0xa650]`) and (the centres are within 0.2 m on every axis, or rv̂·d̂ > 0.85, d = B −
  A) both bodies are **rewound** along their own velocity by 1/(32 |rv|) s per round; otherwise both are pushed
  apart along d̂, 1/32 m per round in total, split by mass: A by −d̂ × mB/(mA+mB)/32, B by +d̂ × mA/(mA+mB)/32. At most
  1 m (or 32 rewinds); after 32 rounds it gives up and reports the contact anyway.
- **Impulse `0x2afb8`** (normal only, no friction): rA, rB = contact − body centres; v_rel = (vB + wB×rB − vA −
  wA×rA)·n; k = (1/mA + 1/mB + (rA×n)²/IA + (rB×n)²/IB) / 2 (scalar inertia `+0x6c` = 1/I); j = v_rel / k × 0.55
  (`[0xa680]`), i.e. restitution 0.1 in the textbook form j = (1+e) v_rel / (Σ). **j < 0 (separating): returns 0,
  nothing else happens** (and the separation push is lost for cars not in mode 4, it is never written back).
  Else `[0xa668]` = j, force feedback `0x4d7a4(J)` when `[0x7d144]` and the local player `[0x4dd54]` is a or b,
  vA += n j / mA, vB −= n j / mB, wA += (rA × n j) / IA, wB −= (rB × n j) / IB. Products are full 64-bit (`0x3e880`,
  `0x2ce20`), not the >>8 ones of the road impulse. With masses near 1 (`.PDN`, Viper 1.04) and no lever arm,
  j ≈ 0.55 × closing speed along n (m/s).

**Outcome in `0x1e314`.** Threshold T = 13 (`[0xa5b0]`), 16 (`[0xa5b4]`) when a or b is human (`+0x516` <
`[0x4da30]`). Crash if j > T, or if a human of the pair is already crashing (`+0x4f2` = 1: any contact then crashes
the other car too). Event code for `0x5c6d4` (replay / highlight record, only while `[0x16b74]` = 1; assumed) from
the table at data `0xa5dc`, index 4 × human + 2 × (car 1 `[0x5c270]` in the pair) + (police `[0x5c254]` in the pair),
+ 8 for a crash: 0x14, 0x1e, 0x20, 0x22 / 0x3c, 0x46, 0x50, 0 / crash 0x25, 0x26, 0x26, 0x27 / 0x5c, 0x5f, 0x62, 0.
- *Below the threshold* (`0x1e495`): `0x1cd40(a, mode(a))` unless a is in mode 4, then `0x1cd40(b, mode(b))` unless
  **a** is in mode 4 (the test reads a's mode twice; a crashing a therefore leaves b's change in b's body, where the
  next load overwrites it). `0x1cd40` writes back: pos = body pos − up × `+0xbc` (z negated), `+0x54/+0x58/+0x5c`
  from the body velocity (x, z negated), yaw rate `+0x74` += (−w.y × 256/2π − `+0x74`) / 2 (half way to the body's),
  body timer `+0x80` = 0, slide amounts `+0x405`/`+0x409` = 0; mode unchanged; heading, pitch and roll unchanged
  (the body was not integrated). For the view car also `+0x4be`/`+0x4c2` = −1 (never read) and, if it is in mode 4,
  the engine sound restarts (`0x53214`). Then both cars get `+0x15c` = body velocity · road forward axis `+0xa4`
  (`0x1e6cc`), the AI's scalar speed. Event only when both |`+0x15c`| > 16 m/s.
- *Crash* (`0x1e547`): event; the view car not yet in mode 4 loses its engine and tyre voices (`0x531dc`, `[0xded4]`
  = 0); **both** cars get `+0x512` = 4 directly from the bodies as they are (no write-back); a body with any velocity
  component above 0.5 m/s gets the timer `+0x80` = 300, else it keeps the old value. Each human of the pair not yet
  crashing: road frame `0x7dbd8`, `+0x4f2` = 1 and the kick `0x1e838`: w × 0.35 (`[0xa5b8]`), w += −3.85 × road side
  axis `+0x8c` (`[0xa5bc]`) − 1.85 × road forward axis `+0xa4` (`[0xa5c0]`), vel += 5.7 m/s × body up (`[0xa5c4]`), force
  feedback `0x4dc40`. The kick has a fixed direction, not taken from the hit (same routine as the end of the EXPLODE
  spin `0x78370`, `0x784d5`). AI cars get no kick and no `+0x4f2`. The crash then runs as in "Crash mode" / "Opponent
  AI" (mode 5 etc.). Not via 0x1cb14 / 0x1ca9c: no `0x64588`, no `+0x175` change, no event 0x5c.
- `0x1c6a4` returns 1 for any contact with j ≥ 0. Then, only if j ≥ gate `[0xa5d4]` (0.4, after a sound j + 0.5 for 10
  ticks, shared by all pairs and by the crash-mode impacts `0x1e1b0`): one-shot `0x52e40(−1, type 2, kind 2, j)` at
  the position of a (of b when a is the view car) through the camera geometry `0x7fb58`: the slot by 20 j
  (`0x52c38`, "other types"): > 110 → **36**, > 60 → **34**, else **33** (j > 5.5 / > 3.0); volume = distance volume
  (32 m range), pitch 64 + the slot's random detune, pan by camera angle; the force picks only the slot. Body shake on
  both: roll amplitude `+0x429` = ±min(j, 10) units (sign random, `0x52580(10)` > 5), the other car the opposite;
  pitch `+0x42d` = the same ±value on both (sign random again); counters `+0x427`/`+0x428` = 0x1c. No horn, no
  replay of a scrape: slots 39 and 45..58 are chosen by `0x52b10` for voice-addressed tyre loops (types 2/4, kinds
  1/8, by voice number) and do not belong to contacts; slot 63 was not found in this path.

**Effect per mode.**
- *Mode 2 (human physics):* gets the full linear impulse in `+0x54/+0x58/+0x5c` (persistent velocity state, so the
  next `0x408e0` tick starts from it) and half the yaw change in `+0x74`; position moved by the separation. No
  heading change, no shake beyond the drawn body shake, no damage. A vertical velocity change is kept (`+0x58`).
- *Mode 3 (kinematic AI, traffic, police):* the tick rebuilds `+0x54/+0x5c` from `+0x15c` and `+0x60` every tick
  on the ground (`0x7d9ad`), so what survives a light contact is: the position push, `+0x15c` = new speed along the
  road (a rear hit speeds the front car up and slows the other), `+0x74` half way to the body's yaw rate. `+0x60`
  (lateral speed) and the planner state are not touched: the lateral part of the impulse is lost. The yaw then
  plays out in the mode-3 tick (`0x7b9b1`..`0x7bb37`): `+0x18` += `+0x74` / 60 per tick (`0x444`); while `+0x74`
  turns away from the target `+0x1c` it is ramped back by 2.2 (racers) / 1.2 per tick; once it turns towards it and
  |speed| > 3 m/s it is set to −9 × `+0x18`, and within 3 units of the target `+0x18` snaps to it; |`+0x74`| or
  |`+0x18`| > 300 resets both. Above 10 units off the target at > 9 m/s the car squeals; above 32 units (45°, racers
  and police) or 22 (traffic) the check `0x7b8d8` early in the next tick sends it into crash mode (`0x1ca9c`). So a hard side hit
  below the impulse threshold can still crash an AI car through its yaw. No AI code reads `[0xa668]` or any contact
  flag: there is no avoidance, horn or chase reaction to a contact (the horn `0x79d0a` reacts to closing speed, not
  to contact).
- *Mode 4 (crash):* takes part with its live body (separation and impulse stay in it). *Mode 5/1:* loaded from the
  car state like mode 3. *Mode 6:* never the first car of a pair, but can be the partner.
- Crash end: `0x1d7fd` keeps a crashed car's timer at 1 while a racer with `+0x15c` > 9 m/s is less than 1 s behind
  it (6 m per segment), so a reset car is not dropped in front of a racer.

**What a port needs.** Per car: position, velocity (3D), yaw rate, heading/pitch/roll (or the AI matrix), the body
(`.PDN` half extents, mass, inertia, bounding radius |half|, centre height `+0xbc`), mode, human flag, `+0x4f2`, AI
`+0x15c`/`+0x18`/`+0x74`, shake fields. Globals: gate `[0xa5d4]`/`[0xa5d0]`. Constants: thresholds 13 / 16, j factor
0.55, rewind switch 20 m/s / 0.2 m / 0.85, 32 rounds of 1/32 m, gate 0.4 / +0.5 / 10 ticks, sound 20 j > 60 / 110,
shake min(j, 10) / 0x1c, kick 0.35 / −3.85 / −1.85 / 5.7, timer 300 above 0.5 m/s, event speed 16 m/s. Functions, in
order of need: the pair walk with broad phase (`0x1c878`), load/write-back (`0x1cbb0`, `0x1cd40`, `0x1e6cc`), the
point-in-box test (`0x26324`), separation (`0x2b864`), impulse (`0x2afb8`), outcome (`0x1e314`, `0x1e838`), sound and
shake (`0x1c6a4`). Reloaded's `CrashBody` already has the body, the frame conversions and the PDN values; the car
impulse is a second `_impulse` without friction and with both bodies.

Risks / not confirmable without the emulator: the exact contact chosen by the 32-case point test (order of the
corner tests and the two small blocks at `0x2a0ca`/`0x2a209` read only in outline); fixed-point rounding of the
separation (the 3D normalisations `0x2bf9c`/`0x2c1c0`, `0x3e7fc` = 1/x through the FPU); how often the AI's yaw
recovery crashes it after a side hit (depends on the impulse size, assumed but not checked); whether the body offset
`+0xbc` and the AI matrix at `+0x24` match what Reloaded draws; the effect of the self/duplicate pairs at the lap end.

Open questions:
- Who writes car `+0xbc` (body centre height) for the racers (traffic: `0x51359`, see "Traffic body").
- Meaning of the event codes (`0x5c6d4`, data `0xa5dc`) and of `[0x16b74]` (assumed: replay recording).
- Where parked mode-6 cars stand (they can be a partner); whether mode-0 cars exist during a race.
- The rewind branch of the separation for a head-on hit above 20 m/s: positions may jump back by up to 32 rewinds
  per tick; not seen in game.
- Network games (`[0x7d13a]`, `[0x4dd54]` vs `[0x4dd58]` view/local car selection) not looked at.

## Start grid (research, nothing patched)

Read from the code (7d21 EXE, 2026-12-07) and checked against the TRI data of all 17 tracks; nothing emulated. The
arithmetic is simple integer code without branches that depend on runtime state other than the ones named, so the
numbers below should be exact; "assumed" marks names of variables whose meaning was inferred.

**Grid slot per car** `[0x4dca0 + 4 × car]` (0 = front), written by `0x370c0` at race setup. Race type = word
`0x76c81` (= `[0x4da20]`), stage = word `0x76ca7` (= `[0x4da0e]`, 0 = first stage of an open road, assumed), track
number = word `0x76ca9` (= `[0x4da12]`, > 2 = circuit).
- Race types other than 2 and 3 (Head To Head = 1, time trial = 0, assumed): car 0 (player) = **7**, car 1 = **6**.
- Types 2 and 3, later stage: grid slot = place in the list of words at `0x4c278` (slot i holds the car number at
  i; presumably the finishing order of the previous stage).
- Type 2 (single race), and type 3 (tournament) while all words `0x7d0fa`..`0x7d10a` are 0 (first race): fixed,
  car 0..7 → slot 7, 6, 2, 3, 4, 5, 1, 0. The player always starts last.
- Type 3 otherwise: cars sorted by the word `0x7d0d8[car]` (tournament points, assumed), most first: slot = rank.
- The same slot also picks the opponent's driver record: `0x7dee6` passes it as the column of the letter table
  (`0x583ec`: letter = byte `0x14038 + 8 × row + slot`), first stage only. So rows "ABCDEFGH" give a record by grid
  slot, not by car model (see "Opponent AI").

**Lane width** w, the same for every car: node 10 (index masked with `[0x5bb88]`), whole metres of its right verge
divided by its right lanes (table `0x7d15c`). Tracks: open roads 5 m (AL, CL: 1 + 1 lanes, verge 5 m; CY: 0 + 2
lanes, verge 10 m, node line 5 m left of x = 0); circuits TR1 9, TR2 8, TR3 5, TR4 7, TR5 14, TR6 6, TR7 6 m.

**Slot g → place** (n = start node, lateral offset positive = right, metres):
- n = 32 − 4 × ⌊g/2⌋ when there are at most 2 racers (`[0x4da2c]` ≤ 2: Head To Head, time trial), else
  n = 32 − 2 × g. Two cars per row side by side vs. a staggered grid with one car every 2 nodes (≈ 12 m).
- Base offset b = (g mod 2) × w − w/2 (`(−w)/2` truncated): even slots −w/2 (left of the node line), odd
  slots +w/2 (`(−w)/2` in 16.16, truncated). If node 20 has 2 left lanes and 1 right lane (TR3 only) and g is even: b −= w (−1.5 w).
- **Human** (`0x7c938`, from the start routine `0x7de84`, called once per race at `0x636f8`): car `+0x48` = n,
  position x = b, z = node n z, no random. Only on circuits (track > 2) is node n x added to x and the heading
  (`+0x10`) set to the node orientation; on open roads x is b in world x, ignoring the node's x (0.0 .. 0.66 m at
  node 20 of the open roads; CY's −5 m makes b = +2.5 land 7.5 m right of its node line). A "no left lanes" test
  of node 0 is computed but its result is not used (the multiplier stays 0).
- **Racer** (`0x7c7e8`, called from the placement `0x7cac8` on the first mode-3 tick, `0x77de8` while progress
  < 2; skipped when `[0x4da9e]`, the car model of participant 1, is 9): target offset `+0x164` = b + w × (node 0
  has no left lanes) + `+0x33c` (the driver record's lane offset; 0 for record H, ±0.2 .. ±0.5 m for C, F, G).
  `0x7ccc0` sets node and progress n, speed 0, yaw 0; `0x7c294` puts the car at node n + offset × road side axis
  (road frame `0x7dbd8`), **plus a random 0 .. 1 m added to world z**, oriented along the road frame of node n.
- Police and traffic are not on the grid: they go through the same `0x7cac8` but get a node in the traffic window
  (`0x7c5b4`) and the centre of a random lane, `w × (random(R) + 1) − w/2` with the direction, or the negated form
  over the left lanes for oncoming cars, plus a global offset (`0x7d308`).
- Exception: time trial (type 0) on track 3 (TR1): `0x63706` moves the player to node 5, z = 30 m (x stays).

**Head To Head** (player slot 7, opponent slot 6, both node 20 ≈ 120 m from node 0, side by side; the opponent
starts 0 .. 1 m further ahead at random):

| Track | Player (right of the node line) | Opponent (right of the node line) | Note |
|---|---|---|---|
| AL1..AL3, CL1..CL3 | +2.5 m in world x = +1.84 .. +2.5 m (centre of the right lane) | −2.5 m (centre of the left, oncoming lane) | 5 m apart |
| CY1..CY3 (one way, 0 + 2 lanes) | +7.5 m (outer lane) | −2.5 + 5 = +2.5 m (inner lane) | 5 m apart, both in the direction of travel |
| circuits except TR3 | +w/2 (TR1 4.5, TR2 4, TR4 3.5, TR5 7, TR6/TR7 3 m) | −w/2 | w apart |
| TR3 (2 left + 1 right lane) | +2.5 m | −2.5 − 5 = −7.5 m (outer left lane) | 10 m apart, middle lane empty |

The player's side is fixed by the slot (7 = odd = right), on every track and stage. With more racers (single race,
tournament) the slots alternate left/right from the front: slot 0 node 32 left, slot 1 node 30 right, ..., slot 7
(the player in a first single race) node 18 right; on AL/CL the even slots start in the oncoming lane.

**NFSSE Reloaded** (2026-12-07): player `CarModel.reset` = node 18, offset verge_r/2, 3 m ahead (≈ node 18.5);
opponent `opponent.gd` `grid()` = 3.5 m left of the player when there is room. On AL/CL that puts the opponent at
+2.5 − 3.5 = −1.0 m, 1 m left of the centre line instead of the centre of the left lane (−2.5 m), as seen in game;
on CY the player stands on the lane divider (+5 m instead of +7.5 m). Matching the original for Head To Head: both
cars at node 20 (no 3 m shift), w = floor(verge_r[10]) / lanes_r[10]; player offset +w/2 + w × (lanes_l[0] = 0);
opponent offset −w/2 + w × (lanes_l[0] = 0) − w × (lanes_l[20] = 2 and lanes_r[20] = 1), along the road side axis of
node 20, plus random 0 .. 1 m forward; heading along the road. On open roads this differs from the EXE only by the
node's x (≤ 0.66 m, the EXE's player ignores it).

Open questions:
- Meaning of `[0x4da9e]` = 9 (participant 1's car model 9; the name table `0xde84` was not resolved for it) and of
  the list `0x4c278` and the words `0x7d0d8` / `0x7d0fa` (assumed: previous-stage order, tournament points).
- `0x5183c` (per tick while a human's node is < 12: handbrake `+0x3f5` = 1, `+0x18` = 30.0) does not touch the grid
  (cars start at node ≥ 18); its purpose (replay or the end of a reversed track?) was not traced.
- Not seen in game: the 0 .. 1 m forward jitter of the AI car, the 0.66 m world-x error of the player on AL3.

## Rejected / failed experiments

| Idea | Result |
|---|---|
| Draw distance > 32 via a code cave that builds a 64-entry detail table at track load and rewrites the 16-bit-fixup readers (`extend_detail_table`, still in the source, disabled) | crashed mid-race; superseded by the index clamp in `far_track` |
| Walls/objects detail 8 | stray grass polygons |
| Detail 9 / 12 | crash at race start (divide by zero at `0x83cdb`) |
| Traffic front +30 | visible pop-ins |
| Traffic rear −11 | police car never appears (placed at −12/−18) |
| More than 7 traffic cars | not tried; would need the 10-entry tables and the replay key frame format extended, see "Car slots" |
| Larger horizon artwork | overflows an internal limit |
| Runtime cockpit scaling, in-game resolution menu | not pursued |
| AI-upscaled cockpit art | dropped for licensing/consistency; Lanczos from the original art only |

## Tools

- `le.dis(a, b)` / `python3 nfsse/le.py 2d5dc:2d6b4`: disassembly (needs capstone, dev only).
- `emu.py`: Unicorn harness that flat-loads the EXE with fixups applied and calls pure routines
  (dev only). Data globals are at `0xE0000 + raw` in emulation.
