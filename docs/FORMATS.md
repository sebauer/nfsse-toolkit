# File formats

All formats below are handled by modules in `nfsse/`. Multi-byte values are little-endian
unless noted.

## FSH shape archive (`fsh.py`)

`SHPI` header: total size (u32 @4), entry count (u32 @8), directory id (4 bytes @12), then
`count × (name[4], offset u32)`. Each shape block starts with a 16-byte header:
`type u8, next u24 (offset of the next attachment, 0 = none), w, h, cx, cy, x, y (i16 each)`.

- Type `0x7b`: 8-bit indexed pixels, `w*h` bytes. Index 255 = transparent.
- Type `0x7a`: 4-bit pixels, two per byte, high nibble first (used by FFN font atlases).
- Attachments are chained via `next`: `0x22` palette (6-bit VGA, 768 bytes after a 16-byte
  header), `0x24` palette (8-bit), `0x7c` point list (`count u32 @4`, `count × (x i32, y i32)`).
- Global palettes are shapes named `!pal`.

`fsh.rebuild(d, {name: new_block})` rewrites an archive with replaced blocks.

### Cockpit archives (`SIMDATA/(G)DASH/<car>DH.FSH`)

The full-screen shape `dash` (640×480 at 0,0) carries a `0x7c` point list in 640×480 screen
coordinates. Points 0 and 1 are the **rear-view mirror rectangle**: top-left `(x0, y0)` and
bottom-right `(x1, y1)`, both **inclusive** (e.g. Corvette: `(546, 78)`–`(639, 120)`). The engine
renders the mirror view into this rectangle at runtime, so the mirror needs no EXE patch, and the
cockpit window mask (`<car>DH.FMM`) leaves it out. When scaling, the inclusive corner must map as
`round((x1 + 1) · SX) − 1` (and likewise for y via `L.my(y1 + 1) − 1`); scaling it like a plain
point makes the mirror view one pixel too small and it looks shifted up and left against its frame.
Points 2 ... 7 are the radar detector lights (2 = the big light, 3 ... 7 the five small ones; the
light shapes are drawn centred on them); points 8 and 9 are read but unused (docs/EXE.md "Cockpit view").

All point lists are stored relative to the shape: **screen = point + (cx, cy) + (x, y)** of the
shape header (loader `0x2ee4b`). Shapes of a cockpit archive (`DH` = 640×480; the low-resolution
`DL` set has other wheel angles):

| Shape | Content | Points |
|---|---|---|
| `!pal` | palette (0x22, or 0x24 reduced to 6 bit); without it the first attachment of `dash` | |
| `dash` | full-screen picture; index 255 = the 3D windows, the top 32 rows and the mirror | mirror, lights |
| `wstr`, `wl06` ... `wl45`, `wr06` ... `wr45` | steering wheel straight and turned left/right (6, 14, 22, 32, 45) | |
| `tstr`, `tl06` ..., `sstr`, `sl06` ... | the parts of tach and speedometer that the wheel covers, per wheel frame | |
| `tach`, `sped` | gauge faces | dial tips 1024 rpm / 10 mph apart, last point = needle centre |
| `gate`, `gbak` | gear gate overlay, lever at rest (a copy of that part of `dash`) | `gate`: 0 = R, 1 = N (pivot), 2 ... = gears |
| `nob1`, `lth1` ... `lth3` | knob and boot rings of the moving lever | |
| `smlt`, `smdk`, `bglt`, `bgdk` | radar lights small/big, on/off | |
| `num0` ... `num9`, `numb` | digital speedometer digits and the blank (Corvette, Warrior) | |

A missing wheel frame repeats the last one found. Point 12 of the `sped` list is broken in the
art; the loader replaces it with the average of points 11 and 13.

`python3 nfsse/dash.py export <game>/SIMDATA/DASH <out dir> [cars]` writes every shape as an RGBA PNG
(index 255 transparent) plus `<CAR>.json` with all positions and points already in screen coordinates,
the wheel frame table with its steering limits, the needle colour and width and the digital display
positions from the EXE. `python3 nfsse/dash.py info <dir> <car>` lists the shapes and raw points.
The output is EA artwork: keep it out of the repository (NFSSE Reloaded reads it from its `gamedata/cars/dash`).

## Track texture families (`*TRACKFM/*.FAM`)

`SIMDATA/NTRACKFM/<track>_{T,M,R}01.FAM` and `SIMDATA/ETRACKFM/<track>_001.FAM` (German:
`GTRACKFM`). A FAM is a `wwww` container (count u32, then absolute u32 offsets; entries follow each
other without padding) with four parts:

| Part | Content |
|---|---|
| 0 | `wwww` of FSH: road, terrain, wall, fence textures (80×40, 80×80, 32×96, 128×256, 179×89, ...) |
| 1 | `wwww` of FSH: open roads one FSH per roadside object slot (one `0x7b` shape `0000`, at most 128×128); circuits (TR) a single FSH, slot k = shape `NN00` (NN = k, decimal; up to 205 px high) |
| 2 | FSH with `!pal` (`0x22`) and `horz`, the horizon (see below) |
| 3 | `wwww` with a small 3D object (`ORIP`) and its textures |

Which FAM the game loads (`0x6007b`...`0x600e6`, read by hand): `M01` when the mirror cheat SKCART is on
(`[0x4dd28]`, mirrored track: signs and texts are mirrored, otherwise = `001`); `R01` when the rally cheat
EARALLYE is on (`[0x4dd2c]`) and the track is not number 3 (tr1): road textures without centre and edge lines
(TR2 also without the finish chequers), sprites and horizon = `001`; `T01` when `[0x4c340]` != 1, a per-track
switch of the track menu (`0x77256`, table `[0x4dd30 + 4 x track]`, forced to 1 by either cheat): an evening /
weather variant (AL, CL, CY, TR6 sunset; TR1, TR2, TR3, TR7 overcast / storm) that changes the horizon, the
scenery backdrops, some sprites and tunnel lamps (TR6 warm white instead of blue) but hardly darkens the track
textures (mean +-1); otherwise `ETRACKFM/<track>_001.FAM` (`GTRACKFM` German signs). Not every track has every
variant (TR4: M, R; TR5: M only; TR7 T = 001 except horizon and sprite 3900); `TR8_R01` is a moon track (earth in
the horizon) without a TRI. Only `001` carries the mip levels (`?001`...`?007`). Structural differences: TR4
`GA00` missing in M and R, TR4 R `02A0` 102x204; TR7 T sprite 3900 180x57; T horizons differ in size on AL1, CL2,
CY1, CY2, TR3 (456x122 instead of 940x250); CY2 T/M/R lack the 3D textures `left`/`rite`, TR1 R lacks `cutp`. [s]
Object sprites use index 255 as transparent. Their palette is found in one of three places: a
`0x22` attachment behind the shape, listed `!pal`/`!PAL` shapes (`0x24`), or an unlisted `0x22`
block between the directory and the first shape (CL1: after 1 or 2 pad bytes `0xff`/`0x7f`). A few shapes have
none of these (CL1 part 0 entry 6 `B000`). Some next-attachment pointers are garbage (TR4 part 3 `frn1` points
behind the end of the file; TR2 `001` `ga00`'s attached palette is wrong, its listed `!pal` is right): `fsh.image`
follows the chain only inside the FSH.

**Textures by glb material name.** AndyGura's converter (tailslab) names the materials of its track model after
the FAM position: part 0 `background/<entry>/<shape>`, part 1 `foreground/<entry>/<shape>`, part 3
`props/<entry>/0/assets/<shape>` (the 3D object's FSH is entry 1 of its `wwww`); shape names lose their trailing
spaces (`top ` -> `top`). `python3 nfsse/fam.py textures <FAM> <dir>` writes every 8-bit shape of parts 0, 1, 3 as
`<dir>/<material with / -> _>.png` plus `<dir>/map.json` (material -> file, size, FAM path), so a `T01`/`R01`/`M01`
variant can replace the `001` textures of the converter's glb by name. Decoding as the converter: 6-bit palette
values × 4 (not × 255/63, which `horizon`, `anim` and the other tools keep), transparent texels (index 255) black;
palette = the attachment chain, else a listed `!pal`/`!PAL`, else the FAM's default palette (the one of the first
shape of part 0; the converter ignores the unlisted `0x22` blocks of CL1, whose colours differ by a few steps). A
name that occurs twice in one FSH (CL2 part 0 `A004`, a mislabelled mip level) keeps the first; later ones get
`@<shape index>`. `python3 nfsse/fam.py texcheck <001 FAM> <glb>` compares the export with the glb's embedded
textures: all 17 track models of the English install are pixel-identical (RGB where opaque, same alpha mask) except
TR2 `background/0/ga00`, where the converter took the listed `!pal` instead of the broken attachment (the `T01`,
`R01` and `M01` `ga00` are fine with either). That choice is hard-coded in the converter (its comment: the attached
palette "totally breaks" the Autumn Valley fence); `fam.LISTED_PAL` holds it, `track_glb.py` uses it for the glb,
`fam.py textures` (the variant export) does not. Variants lack some entries (see above): a user of the export keeps the
`001` texture for a material the variant does not have.
The slot is the one of the TRI prop description (`+0x02` / 4); an animated description (flag bit 2) shows the
slots slot ... slot + frames − 1 in turn (EXE.md "Animated props"). `python3 nfsse/fam.py anim <TRI> <FAM> <dir>`
exports them; the converter's glb only has the first. Its textures match the `001` variant (and `R01` outside the road lines) (frame 0 within
3 of 255 per channel; transparent pixels black).

**Painted shadows.** The game draws unlit, so the tracks paint a roof's shadow into the terrain under it: the road (and
some walls) under a bridge, an arch or in a tunnel use texture ids of their own whose pictures are darker copies of the
open road's (CY1 `2/A000` = `1/A000` × 0.57, correlation 0.977). Found by `track_glb.py shadows` (`painted_shadows.py`; dark texture on chunks
whose nodes are mostly tunnel modes 4, 7, 9, 12, 13, twin on open road, same size, RGB correlation ≥ 0.87, factor
< 0.9): AL1, AL3, CL2 (long tunnels, k 0.27 ... 0.66), CY1, CY2 (bridges, k 0.53 ... 0.59), TR1, TR5 (rock arches,
k 0.69 ... 0.80); the T / R variants repaint both pictures (their copies often no longer correlate) and take the 001
pairs. TR1 `13A0` (road under the arches) is a darker repaint at another size, not a copy (listed by hand). Most long
tunnels (CY1 ... CY3, TR3, TR4, TR6, TR7) have their own pictures, not copies. `nfsse/painted_shadows.json` is the
reviewed list (names and numbers only); `track_glb.py export` and `fam.py textures` give a listed dark copy its bright
twin's picture, for renderers with real light and shadow. Entries marked `keep` stay painted: the long tunnels of AL1,
AL3 and CL2 paint walls and ceiling dark as well, and the bright road under them did not fit (of the roof shadows only
those under the bridges and arches of CY1, CY2, TR1, TR5 are unpainted).

**Painted sides.** CY1, CY2, CY3, AL1, AL2, AL3, CL2, CL3 and TR6 also paint the sun into the open road. On the city
tracks the walls on the right (texture slots 0 ... 4 of a chunk) use a bright picture, those on the left (slots 5 ... 9)
a dark copy of it under a
texture id of its own (k 0.23 ... 0.57, CY1 `13/A000` = `14/A000` in shade), and the grass on the left has the
shadow of the wall painted as a band along its top (CY1 `7/B000`, `13/B000`, CY3 `8/A000`; the rest of the picture is
pixel-identical to `8/B000`, `14/B000`, `9/A000`). CY1's striped wall in the short underpasses (`6/A000`) is a third
copy. The search rule above does not cover them: most lie on open road, and the bands and palette steps push the
correlation down to 0.75 (AL2 0.68). They are chosen by hand in `nfsse/painted_sides.json`: one list per track for `001`, `T01`
and `R01` (all three have both pictures, the dark one darker in each), one line per pair with place, reason, k and r;
37 pairs (CY1 6, CY2 4, CY3 4, AL1 4, AL2 8, AL3 8, TR6 3), plus 81 that were looked at and left alone
(`rejected`, each with its reason: mostly another ground, rock edges the twin lacks, tunnel pictures).
`fam.shadow_pairs` merges both lists, so `track_glb.py export` and `fam.py textures` replace these too, and
raises an error if they contradict each other. No command writes the file; `track_glb.py sides <SIMDATA>` checks it
against the FAMs and prints candidates in neither list. All 16 tracks are reviewed (2026-12-27); one candidate
line stays: TR2 `12A0` <- `20B0`, asphalt against a kerb, cannot be listed because in `R01` the dark one is not darker.

AL2 and AL3 paint by side as well, not by compass: left in shade, right in the sun, which fits a sun in the west because
both roads run mostly north. Left: rock (AL2 `9/A000` = `10/A000` x 0.69), the meadow with the trees' shadow as a band
along its top (AL2 `14/B000`, `13/A000`, AL3 `8/B000`, blue on the snow; the rest pixel-identical), the tree wall
behind it (AL2 `14/C000`, `13/B000`, AL3 `8/C000`) and AL3's canyon wall, three strips that belong together (`4/A000`,
`4/B000`, `4/C000`; in the first and the last only a part is dark, k 0.97 and 0.96, so the candidate search misses
them). Exceptions: AL2 `8/A000` and `8/B000` are shaded on the right, a cliff that falls away from the road and faces
east; AL2 `18/A000`, the same picture as `9/A000`, lies on both sides.

The tree walls are cut-out pictures (16 % transparent), and the bright one has the same trees half a picture further along
(moved right by 39 pixels it fits, outlines 99 % equal). Their entries carry `shift_u`, which only the check uses
(`painted_shadows.shifted_fit`). The swap itself does not shift, so the trees' outline moves by half a picture. EA did the same:
AL22, the variant of AL2 with the same terrain points and the same FAMs, uses `15/A000`, `15/B000` and `15/C000` on the
left wherever AL2 has `14/A000`, `14/B000` and `14/C000` (276, 341 and 325 strips; its only other change is the bridge
truss, `12/x` for `5/x`). So those entries change nothing on AL22, the others (`8/x`, `9/A000`, `13/x`, `18/A000`) do.

AL1 is painted like AL2: rock (`4/A000`), the trees' shadow on the meadow (`11/B000`) and the tree wall (`11/C000`,
`shift_u` 39) on the left; `10/A000` is a shaded hollow in the meadow on the right, on a slope that faces east. CL2
(`9/A000`, `9/B000`, `9/C000`) and CL3 (`5/A000`, `5/B000`, `5/C000`) have the dry grass on the left as darker copies of
the grass on the right, three strips that belong together (x 0.7; the outer one is only darker at its foot). Both keep
their dark ones (`rejected`): with the bright ones the slopes looked too bright and flat in NFSSE Reloaded. TR6
paints its canyon by side too, left dark (`05A0`, `05B0`, `05C0`), though the road turns through all directions; `05C0` is
not a pixel copy of `06C0` (some cracks differ).

Looked at and left alone, not in the list because the check cannot compare them: TR2 `08C0` (trees, 37 % transparent, on
both sides; its brighter picture `09C0` is never used), TR2 `19B0` / `19C0` (building at the start, other window
reflections than `07B0` / `07C0`, other size), CL1 `4/B000` and CL2 `11/A000` (rock without a twin). TR1's sand is darker on
the left (`02B0`, `04A0` ... `04C0` against `03B0`, `05A0` ... `05C0`), but in every direction of the closed loop, and TR5,
the same track with other pictures, uses the dark level on both sides: probably the ground's colour. (`02B0` is also the
bright twin of `13B0` in `painted_shadows.json`, so it cannot be listed as dark.) No painted sun: CL1, TR3 (mist; its
forest is painted in shade), TR4 (night), TR5, TR7.

Painted dark without a bright twin, left alone: AL2 `6/A000` (rock foot on the right, chunks 58-98 and 296-337, linear
0.010 and darker towards the road; the rock of `17/A000` is similar but stands in snow), AL2 `18/B000` (snow with a blue
band) and `18/C000` (snowy trees), AL3's tunnel pictures, the dark rock of CL1 (`4/B000`), CL2 (`5/B000`) and CL3
(`3/B000`), the foot of TR6's wall (`11B0`), TR1's rock `07A0`, and the forests of CL3 (chunks 107-158) and TR3 (chunks
214-238).

The horizon `horz` is an 8-bit shape (`0x7b`): 640 pixels wide and 97 to 130 high on the open roads,
456 to 960 wide and 110 to 279 high on the circuits (TR). 640 pixels cover 180° of heading on the open
roads; the shape's y centre (header `+0x0a`) is the row that lies on the true horizon (EXE.md
"Horizon"). Only the CY3 and TR2 pictures (not the `T` variants) use index 255. `python3 nfsse/fam.py horizon
<FAM> <out.png>` exports it with these values in a JSON next to the PNG.

Findings from an experiment with Coastal 1 (2× sprites, not part of the patch):

- **Every object FSH is a multiple of 4 bytes long**; the originals pad with a few bytes behind the
  directory. An unaligned FSH makes the game abort at race start with
  `reservemem - INVALID SIZE REQUESTED`.
- The engine sizes an object by its size in the world, not by its pixels: a sprite with twice the
  resolution is drawn at the same size.
- **Sprites larger than 128 pixels** in either dimension freeze the game at race start (black
  screen). DOSBox-X then logs `voodoo readd unaligned` endlessly: the game reads through a broken
  pointer into the address range of DOSBox-X's emulated Voodoo card. The limit sits somewhere in
  the object texture path of the EXE; a memory breakpoint on that range in the DOSBox-X debugger
  should find it.
- Within the limit there is little to gain: the objects that can grow are mostly seen from far
  away, while the blocky ones that come close are already 127–128 pixels tall.

## Car models (`SIMDATA/CARFAMS/<car>.CFM`, `cfm.py`)

A CFM is a `wwww` container of four parts: 0 = high-poly `ORIP`, 1 = its FSH (`SHPI`) textures, 2 = low-poly
`ORIP` (`_TINY...`, 6 or so polygons), 3 = its textures. All 39 files of the English install have this layout
(the `M*.CFM` are low-detail variants with fewer polygons and no wheel labels). AndyGura's
nfs-resources-converter (`resources/eac/geometries.py`) served as the reference for the ORIP layout;
`cfm.py` is an own reader. The ORIP format is also used by part 3 of the track FAMs.

**ORIP header** (112 bytes, u32 unless noted; pointers are relative to the ORIP start):

| Offset | Content |
|---|---|
| `0x00` | `ORIP` |
| `0x04` | size of the ORIP |
| `0x08` / `0x0c` | `0x2bc` / 0 |
| `0x10` | vertex count (shape vertices + morph deltas) |
| `0x14` | shape vertex count: the bounding box loop (EXE `0x65160`) stops here; the rest are morph deltas |
| `0x18` | vertices: 3 × i32 each, **1 unit = 1/128 m** (cars; the box loader shifts them `<< 9` into 16.16 world units) |
| `0x1c` / `0x20` | UV count / UVs: 2 × i32 each, in pixels of the polygon's texture |
| `0x24` / `0x28` | polygon count / polygons (always `0x70`) |
| `0x2c` | name, 12 bytes (`_VIPER`, `_TINYVIP`) |
| `0x38` / `0x3c` | texture entry count / texture entries |
| `0x40` / `0x44` | morph count / morphs |
| `0x48` / `0x4c` | render order count / entries (28 bytes: name `NON-SORT`, `inside`, `surface`, `outside`, five i32; the 3rd and 4th = vmap index and count of the group's polygon indices) |
| `0x50` | vmap: u32 indices up to the end of the ORIP |
| `0x54` / `0x58` | effect point count / entries |
| `0x5c` / `0x60` | label count / entries |
| `0x64` | 12 bytes, unknown |

**Polygon** (12 bytes): type u8, flags u8, texture entry u8, 0, vertex vmap index u32, UV vmap index u32.
Type: the low 3 bits are the vertex count (3 or 4; `0x83`, `0x84`, `0x8b`, `0x8c`, `0x04`; 2 appears once in a
track object and is no polygon). The vertices are `vertices[vmap[i + k]]`, the UVs `uvs[vmap[j + k]]`.
Flags: bit 0 two-sided, bit 1 "flip", bit 4 the polygon has UVs (without them the whole texture, corners
(0,0) (1,0) (1,1) (0,1) in vertex order; assumed from the converter). Visible side: with bit 1 set the order
0, 1, 2 has its right-handed normal (game axes) on the visible side, without it the reverse (checked on the
roof, the tyres and the two mirrored halves of the Viper, which differ only in this bit).

**Texture entry** (20 bytes): slot name 8 bytes, shape name 4 bytes, 8 bytes (`0`, `0xef`). Most entries only
name a shape. Entries with a slot name are found by name (EXE `0x97521`): `frntires` / `rertires` (no shape,
or a default like `tyr4`) are the tyre quads, the game puts the shapes of the entries `tire1` ... `tire4` into
them; `pal` / `!xxx` names the second palette. The F512TR has a slot `red` without a shape on its tail strip
(how the game draws it is not known; `cfm.py` exports it as a texture `@red`).

**Render order:** the cars' polygons are in three groups, drawn in this order: `inside` (the inner discs `circ`,
the `shad` strips, wheel wells), `surface` (the body), `outside` (the four tyre quads). So the tyres always cover
the body, also where they lie behind its side (the Warrior's: 8 units at the front, 28 at the rear) or where a
turned tyre's half swings into it; `NON-SORT` is empty. The body sides run flat through the wheels with the arch
painted dark in the texture (Viper: side panel at x ±120, tyre at ±122).

**Morphs** (20 bytes: name 8 bytes, count, vmap index, first delta vertex): `left_tur(n)` and `right_tu(rn)`, the
inner disc and the tyre quad of the left / right front wheel, 4 or 8 vertices; **both** hold their wheel turned
left. The game (`0x97eb8`) sets each vertex to base + delta × amount (16.16; 0 = base), amount = −(steering
`+0x18` >> 5), so the deltas are the wheel at 32/256 circle of steering. They are a turn about the tyre quad's
centre (vertical axis), by 23 ... 37° depending on car and side (Viper 26.6° left, 29.1° right; `cfm.py`:
`steer_full_deg`). `0x6634c` applies them for the player's car only, and only to the wheel on the camera's side
(none within 14° of the car's axis; docs/EXE.md "Car model").

**Labels** (12 bytes: name 8 bytes, polygon index): `lt_frnt`, `rt_frnt`, `lt_rear`, `rt_rear` = the tyre quads
(`lt` at negative x), looked up by `0x65fb6`; `bkll` / `bklr` mark the tail light polygons but no code reads
them (the EXE has no such string); traffic cars have others (`bott`, `W`).

**Effect points** (12 bytes: name 8 bytes, *vertex* index): `smok` (where the smoke after a crash rises, not engine
smoke while driving: looked up at `0x65f8b`, read at `0x66f2f`; docs/EXE.md "Crash mode"), `fl0`/`fl1`,
`fr0`/`fr1`, `rl0`/`rl1`, `rr0`/`rr1` (any case) = the two bottom corners of each tyre quad, the contact
line (looked up at `0x65ffa`, probably the skid marks). The Viper has one garbage entry (`80 02`).

**Axes and placement:** x right, y up, z forward (left-handed; NFSSE Reloaded negates x like the TRI data).
The origin is the car's origin on the road: the tyre quads reach 3 units (2.3 cm) below it. The Viper: x ±123
(1.92 m = PBS width), z −287 ... 292 (4.52 m; PBS length 4.45), y −3 ... 144 (1.15 m); wheel centres
z −136.5 and 181 (2.48 m apart; PBS wheelbase 2.44), radius 45 units = 0.35 m (PBS wheel radius 0.28). The
game's box of the model (`0x65160`, min and max starting at 0): `+0x64a` length, `+0x64e` width, `+0x652`
height; the sign hit test (`0x1ee80`) uses it.

**Wheels:** each wheel is two flat discs across the car: the labelled tyre quad outside and a quad with the
shape `circ` (8×8, dark) inside; between the axle's wheels a two-sided quad `shad` (4×1, transparent middle)
darkens the underside. The `circ` discs sit 31 ... 52 units inboard of the tyre quads (CZR1 31 front / 43 rear,
Viper 43, Diablo 51; the Warrior has none but two `tire` plates across the car); the tyre quads reach about the
fender's top edge (Viper: tyre top y 87, side panel top 85 ... 90). The game swaps the tyre slot textures per frame (`0x66148`, player only, if the car's
detail `[0x4dce4 + 4 × slot]` ≥ 200): `tire1` below 0.1 m/s or with axle flag bit 0 (`+0x425` / `+0x426`,
sliding or locked), `tire4` above 30 m/s or with flag bit 1 (wheelspin), else `tire2` / `tire3` alternating
(every frame from 10 m/s, every second frame below). The front axle also shows `tire1` when the car moved
less than 0.1 units since the last frame. The traffic car `TRAFFC` / `WARRIOR` has `rtir1..4` too, which the
EXE does not use.

**Palettes:** `!PAL` (`0x22`, 6-bit) is the texture palette. `!xxx` differs in entries 0 ... 31 and 254; the
loader keeps it at car `+0x526` and queues its entries 0 ... 23 into the VGA palette at 48 ... 71 for the
player's car (`0x64f78`); purpose not traced (the textures in `!xxx` colours look wrong). Index 255 is
transparent, 250 ... 253 are the police blinkers (`0x64ee6`: palette 250, 4 entries). Index **254 is the
tail light**: the texture loader maps it to the car's own palette entry (`0x56004`, player 71); every frame
(`0x66921`) that entry gets the colour of the car type (`+0x48a`) from data `0x16f83` (lit) while the brake
pedal `+0x3b9` > 10, else from `0x16f5c`: 3 bytes, 6-bit VGA, e.g. Viper (15,3,3) / (62,5,5), F512TR
(6,6,6) / (62,5,5), TRAFFC (30,5,5) / (62,20,20).

Police lights: car slot 2 recolours 250 ... 253 every 15 ticks (`0x66971`); the texture loader keeps the indices
for that slot only (`0x56004`). Many other cars use 250 ... 253 as plain colours (the Warrior's tyres, the
Supra's roof, ...), so for them the loader's remap table decides (defaults not read).

`python3 nfsse/cfm.py export <CARFAMS dir> <nfsse-reloaded>/gamedata/cars/model [cars]` writes per car `<CAR>.json` (both models:
vertices in model units, scale, box, textures, labels, effect points, morphs, wheels with their polygons,
`roll_radius` (half the tyre quad's height), `body_gap` (how far the body side reaches beyond the tyre),
`steer_morph` / `steer_full_deg`, submeshes by part / texture / label / render group with triangles) and the
textures as RGBA PNGs (index 254 in the 'off' colour, plus `<shape>_254.png` as a mask; `<shape>_cop.png` with
the indices 250 ... 253, else 0). With `--no-low` the low-poly model and its `low_*` textures are left out (NFSSE
Reloaded draws the high-poly model at every distance). EA artwork: it stays out of the repository.

### Car material maps (`car_materials.py`; not a game format)

Not in the game: the game draws the car unlit, and its models are split only by texture (paint, windows, trim and
lamps are painted into the same pictures). A material map gives every texel of every body texture of a car one
material class, so that a renderer can light paint, glass, trim and lamps differently (NFSSE Reloaded:
`data/materials/<CAR>.json`, read by `car_mesh.gd`). It holds class letters and UV shapes only, no pixels of the game,
so it may live in a repository. JSON (UTF-8):

```
{
 "format": "nfsse-car-materials/1",
 "car": "F512TR",
 "paint": "solid",                      optional: a solid paint, drawn without metallic flakes (missing = metallic)
 "source": "heuristic (car_materials.py suggest) + hand corrections (regions)",   free text
 "paint_hue_deg": 5.0,                  the heuristic's paint hue (null: white / silver / black car,
 "paint_grey_value": 0.7,                then the paint's grey value); informative only
 "classes": {"paint": {...}},           optional, reserved for per-car material values (not read yet)
 "textures": {
  "rsid": {                             key = the texture PNG's name without .png (cfm.py export: the
   "size": [292, 94],                   low model's textures are low_<name>); '@<name>' = a slot without
   "default": "paint",                  a picture (F512TR '@red'); size = the picture's width, height
   "grid": ["pppttt...", ...],          optional: one string per row, one letter per texel (scaled nearest
                                        if its size differs): p paint, g glass, t trim, c chrome, r rubber,
                                        l light
   "regions": [                         optional, applied in order over default and grid
    {"class": "glass", "px": true, "note": "side window", "poly": [[140, 11], [152, 6], ...]},
    {"class": "trim", "rect": [0.2, 0.67, 0.55, 0.81]}
   ]
  }, ...
 }
}
```

Classes (the order is the class id): paint (body colour), glass (windows), trim (black plastic, grilles, rubber
seals, underside), chrome (chrome, headlight reflectors and lenses, exhaust tips), rubber (tyres), light (tail,
brake and indicator lenses). Regions: `rect` [u0, v0, u1, v1] or `poly` [[u, v], ...] in UV coordinates (0 ... 1,
v down as in the picture) or, with `"px": true`, in texels of `size` (x right, y down); a texel belongs to a region
if its centre lies inside. A texture without an entry, or a car without a map, is paint everywhere.

`paint` (top level, 2026-12-28) is about the paint of the whole car, not about texels: `"solid"` is the only value;
without the field the paint is metallic, any other value is a warning in NFSSE Reloaded (drawn as metallic) and a
problem in `check`. It is set by hand: `suggest` never proposes it, but keeps it when it overwrites a map that has it.
The fine class maps do not depend on it.

```
python3 nfsse/car_materials.py suggest <car model dir> <out.json>            # first proposal (colour heuristic)
python3 nfsse/car_materials.py preview <car model dir> <map.json> <out.png> [scale]   # classes tinted in
python3 nfsse/car_materials.py check   <map.json> [<car model dir>]          # validate (and against the car)
```

```
python3 nfsse/car_materials.py fine    <car model dir> <map.json> <out.json> [scale]   # finer class maps (below)
```

`--no-low` (any of the commands): leave the low-poly model out, also when the export holds it.

Fine class maps (`fine`, 2026-12-18; NFSSE Reloaded: `data/materials/fine/<CAR>.json`): one class per texel of the picture
gives material borders in texel stair-steps. A fine map holds, per texture entry of more than one class, the class
ids at `scale` (default 4) × the picture's size with smooth borders:

```
{
 "format": "nfsse-car-materials-fine/1",
 "car": "DVIPER",
 "scale": 4,
 "textures": {
  "rsid": {
   "size": [904, 300],                  the fine map's width, height (= scale × the picture's)
   "src": "9e1c...",                    MD5 (hex) of the map's normal raster of this entry (rasterize: class ids,
                                        uint8, row major): the fine map belongs to exactly that raster
   "png": "iVBORw0..."                  base64 of an 8-bit greyscale PNG, one class id (0 ... 5) per texel
  }, ...
 }
}
```

How it is made (`refine`): default + grid as one mask per class, upsampled bilinearly (texel centres as a GPU samples)
and smoothed by a gaussian of `SMOOTH_SIGMA` (0.35 texels); with the car's picture as a guide each class's score gets
`COLOUR_PULL` (0.5) × exp(-d² / 2 `COLOUR_SCALE`²) (0.15), d = the distance of the bilinear picture colour to the
class's local mean colour (gaussian `MEAN_SIGMA` 1.5 texels), so a border follows the visible colour edge where the
classes differ in colour; the class of the highest score wins. The regions are rasterised at the fine resolution on
top (exact vector edges). Last, every texel of the normal raster keeps its class: where its class is missing from its
scale × scale block, the block's middle takes it (thin lines and single texels survive; the class shares per texture
stay within about 0.5 % of the normal raster's). A map edited after its fine map was made no longer matches "src":
the renderer then uses the normal raster for that texture until `fine` is run again. No pixels of the game: class
ids only.

`<car model dir>` = a `cfm.py export` folder (`<dir>/<CAR>.json` + PNGs). The heuristic (`classify`): tail-light
texels (index 254 mask) and saturated red / orange / yellow away from the paint hue = light; near black (value
< 0.10) = trim; grey (saturation < 0.35) = glass, darker than 0.18 trim, brighter than 0.72 chrome; saturated near
the paint hue = paint; the rest paint; textures `bott`, `shad` = trim, `circ` = rubber; then a 3×3 majority filter.
The paint hue is the peak of the hue histogram of the saturated texels; with fewer than 15 % saturated texels the
car counts as white / silver / black: grey near the paint's grey value (70th percentile) = paint, darker grey =
glass (light cars) or trim, much brighter = chrome. It is a proposal: windscreens seen from above are often near
black (trim), shaded light paint becomes glass, a black car's windows stay paint; correct with `regions`.

## QFS / RefPack (`qfs.py`)

EA's LZ77 variant. Header `10 FB` (or `11 FB` with an extra 3-byte compressed size), then the
uncompressed size as a **big-endian u24**. Control codes: `0x00-0x7F` short copy, `0x80-0xBF`
medium, `0xC0-0xDF` long, `0xE0-0xFB` literal run (4..112 bytes), `0xFC-0xFF` end + 0..3
literals. `qfs.pack` is a greedy hash-chain encoder; `qfs.decode` dispatches on the header.

## EA Huffman (`huff.py`)

Types `30 FB` (plain), `31 FB` (+3-byte compressed size), `32 FB` (byte delta), `34 FB`
(double delta). Independent implementation, verified byte-identical against the game's decoder 
on all 33 Huffman files of the game. Structure: u24 BE size, clue byte (escape symbol), canonical
code-length counts and symbols (delta coded with a "used" bitmap), all integers in the game's
Elias-gamma-like `getnum`. The clue symbol introduces a run (`getnum` > 0: repeat last byte),
a literal byte (`0` + bit 0) or end of stream (`0` + bit 1). Note the decoder quirk for numbers
whose prefix has ≥ 16 zero bits (one extra value bit), kept for compatibility.

## EA BTree (`btree.py`)

Type `46 FB`: byte-pair substitution. Header: u24 BE unpacked size, clue byte (escape), node count n, then n
triples `code, left, right`. In the data stream the clue byte is followed by one literal byte; a node code expands
to left then right, recursively, where a child counts as a node only if it was defined earlier in the table; any
other byte stands for itself. Only 4 files per language use it, all in the menus: `FRONTEND/(G)ART/TRACKSEL/ALPBST`,
`CHECK/AL2`, `CY1`, `LOOP3` (`.QFS`; English and German installs checked). Every stream ends with `clue, 00`
right after the last output byte (end marker; `btree.decode` stops at the header size before reading it). Not
checked against the game's decoder; every file unpacks to exactly the header size and the SHPI size field matches.
`qfs.decode` dispatches to it.

## BAMF blit lists (`masks.py`)

After rendering, the game copies the frame to banked VESA memory using precomputed lists:

```
'BAMF', size u32, banks u16, max_len u16, xstep u32 (16.16), ystep u32 (16.16),
per bank: count u16, count × (src u32, dst u16 (offset in 64K bank), len u16)
```

Lists with `xstep = 0x8000` are the half-resolution detail modes. Uncovered areas are holes
where the game draws directly to video memory (tachometer, map). Files:

- `SIMDATA/MISC/MASKHI.Bvp`: exterior views (v = view size 0..2, p = detail 0..3).
- `SIMDATA/MISC/MASKHI.MMB` and `SIMDATA/(G)DASH/<car>DH.FMM`: containers (`'wwww'`, count,
  offset table) of BAMF lists for the cockpit view; the cockpit window mask per car.

`masks.convert` re-pitches a 640-wide list to W (splitting at row ends and 64K banks);
`masks.build_list` builds a list from a predicate.

## FNTF fonts (`ffn.py`)

`'FNTF', size u32, version u16 (100), glyph count u16 @10, …, atlas offset u32 @0x1c`.
Glyph table at `0x20`, 11 bytes each: `code u16, w u8, h u8, x u16, y u16 (atlas position),
advance u8, x-offset i8, y-offset u8`. The atlas is an FSH shape of type `0x7a` (4-bit
coverage). `FRONTEND/(G)ART/FONTS/GRAVER18.FFN` is the small-caps font of the title credits.

## BNK sound banks (`bnk.py`)

`SIMDATA/SOUNDBNK/*.BNK`, 38 files: one per player car (`VIPERSW`, `911_SW`, …: slots 1, 2, 3, 32), one per
opponent car (`O…MB`, `O…MB3D`: slots 65..70), collision banks (`COLLSWWT`, `COLLSWMT`, 8-bit `COLLSBWT`,
`COLLSBMT`, and more: slots 33..63, 80), `TRAFFC`, `TRAFFCO`, and the menu sounds `FRONT_MW`, `NFS_FMMB`.
Which bank the game loads and what each slot is for: EXE.md "Car sound". `bnk.py info` lists a bank,
`bnk.py export` writes one WAV per slot plus a JSON with the header values.

`0x000`: 128 × u32 offsets, index = slot number, 0 = empty. Each used slot has a 72-byte record (they start at
`0x200`), then the sample data follows. Record, as the library reads it (`0x95b4e`, `0xa1f11`):

| Offset | Content |
|---|---|
| `+0x00` | u32 channel mask: bit n = the sound may play on mixer channel n (allocation `0x98bf5`) |
| `+0x04` | u32 file offset of the EACS header (= record + `0x28`); a pointer after loading |
| `+0x08` | u32 0 ? |
| `+0x0c` | u32 random detune, ± cents, drawn at every start (0 for loops, 150..300 for one-shots) |
| `+0x10` | u32 detune in cents (always 0) |
| `+0x14` | u8 priority: a playing sound is replaced only by one with the same or a higher value |
| `+0x15`, `+0x16` | u8 `0x80`, i8 0 / 2 / −5 ? |
| `+0x17` | u8 pitch range in semitones: the pitch value 0..127 moves the sample by (pitch − 64) / 64 × range |
| `+0x18`, `+0x19` | u8 default pan (`0x40`), u8 volume 0..127 |
| `+0x1a`, `+0x1d` | u8 random volume, u8 random pan (0 in the car and collision banks) |
| `+0x1c` | u8 bit 0: this slot and the next are the two sides of one sound, started together (`0x95ab0`; only in the `…3D` banks) |
| `+0x1b`, `+0x1e` | u8 ?, 10 bytes ? (leftover data in some banks) |
| `+0x28` | `'EACS'` |
| `+0x2c` | u32 sample rate (16000; 16247 and 22050 for a few) |
| `+0x30` | u8 bytes per sample (1 or 2), u8 channels, u8 compression (always 0 = PCM), u8 `0xff` |
| `+0x34` | u32 length in sample frames |
| `+0x38`, `+0x3c` | u32 loop start, u32 loop length in frames; length 0 = one-shot |
| `+0x40` | u32 file offset of the data |
| `+0x44` | u32 ? |

PCM is signed for both widths (8 bit: −128..127, not the unsigned of a WAV), stereo is interleaved. Several
slots of a bank can point to the same data with different channel masks, ranges and volumes. In the 8-bit banks
some of those records claim 2 bytes per sample for 8-bit data (`COLL_SB` slots 43, 45, 56, 58 run past the end
of the file that way, `OSUPMB3D` slot 70 is cut off too; `bnk.py` marks them as truncated); `TESTBANK` slot 3
has a loop longer than the sample.
All 38 files parse: 334 slots, 16-bit mono or stereo in the `…SW` banks, 8-bit in the `…MB` and `…SB` banks.

## PBS car specs

`SIMDATA/CARSPECS/*.PBS` on the CD only (not installed). Huffman `0x30fb` packed; unpacked 1912 (`0x778`)
bytes of little-endian int32, mostly 16.16 fixed point. Codec, full field table and JSON export/rebuild:
`nfsse/pbs.py`. Nine files: the eight player cars and `TRAFFC` (traffic and cop cars, extreme values).

**Checksum.** The loader (code `0x50d50`) sums the bytes `0..0x757` and compares the sum with the u32 at
`0x774`. On a mismatch it does not refuse the file, it sets the drivetrain efficiency `0x03c` to 0: the car
loses its drive. `pbs.py build` rewrites the checksum. `By_R&T` next to the PBS files is a 4-byte file; the
loader can also write a file of that name (debug path, flag `[0x1749c]`).

**At load** the game converts the torque table (`0x18990`) and, in rally mode, rescales several fields in memory
(see EXE.md "Car physics"). The car init (`0x3fb90`) scales `0x034` by 1/mass in place. In memory the PBS
therefore differs from the file.

| Offset | Field | Note |
|---|---|---|
| `0x000` / `0x004` | mass front / rear axle, kg | equal (50/50) for every car |
| `0x008` | total mass, kg | Viper 1577, NSX 1405, RX-7 1269 |
| `0x014` | 65536 / mass (= 1/mass as 16.16), truncated to an integer | `0x00c`/`0x010` per axle. Viper 41 for 41.56: every "per mass" value is 1.3 % low |
| `0x018` | drive share front | only the Diablo VT ≠ 0 |
| `0x01c` / `0x020` | brake share front / rear | |
| `0x024` | weight transfer (CG height-like) | × accel / wheelbase moves grip between axles |
| `0x028` / `0x02c` | max braking below / above 26.8 m/s | in the tyre force unit of `0x328`: Viper 19.25 = 7.7 m/s² |
| `0x034` | aero drag | accel = drag/mass × floor(v)² |
| `0x038` | top speed, m/s | Viper 71.8, Diablo 90.5 |
| `0x03c` | drivetrain efficiency | zeroed on checksum failure; × 248/256 with the automatic gearbox |
| `0x040` / `0x044` | wheelbase m / reciprocal | NSX 2.53, 911 2.27 |
| `0x054` | engine rpm per m/s at ratio 1 | |
| `0x058` | gear count incl. R and N | 7 = five speeds, 8 = six speeds |
| `0x05c` | final drive | |
| `0x060` / `0x064` | wheel radius m / reciprocal | 0.28 (Diablo 0.33) |
| `0x068` | gear ratios R, N, 1..6 | unused slots hold garbage |
| `0x088` | torque table entries (51; 911: 41) | |
| `0x0a4` | slip angle cap (256 = circle) | 31.9 = 44.9° |
| `0x0ac` / `0x0b0` | redline / idle rpm | |
| `0x0b4` | torque table, (rpm, torque) pairs, 200 rpm steps | Viper peak 610 at 3600 rpm |
| `0x294` | automatic gearbox: upshift rpm per forward gear, from 1st | Viper 5900, NSX 7900; no entry for the top gear |
| `0x2b0` | torque factor per gear R, N, 1.., 256 = 1.0 | |
| `0x2d4` / `0x2d8` | visual body roll / pitch gain | |
| `0x2dc` / `0x2e0` | tyre grip front / rear (× g × load share) | sports cars 2.5–3.1, traffic 5.5 / 6.9; in the tyre force unit of `0x328` |
| `0x2e4` / `0x2e8` | length / width m (?) | |
| `0x2ec` | keys: centring towards the look-ahead angle below this × floor(v) | 983; the angle is in effect 0 |
| `0x300` | keyboard steering base step, 1/256 circle per tick | 4; see `steer` and EXE.md "Steering input" |
| `0x30c` / `0x310` | keyboard step factor: min(`0x30c` − min(floor\|v\| × `0x310`, 1.5), 1.6) | 2.2 (CZR1 2.5) / 0.04 (16.16) |
| `0x314` / `0x318` | keyboard step shift towards / away from the centre (× 2 / ÷ 2) | 1 / 1 |
| `0x31c` | max lateral accel, m/s² | 17.5–24 |
| `0x328` / `0x32c` | tyre force unit / reciprocal (65536 / `0x328`) | 640 / 102 for most cars: engine and tyre forces are computed × 2.5, the longitudinal sum is scaled back × 102/256 (EXE.md) |
| `0x334` / `0x338` | 0/1: car has ABS / traction control | active only with the player option |
| `0x33c` / `0x340` | throttle pedal rise / fall per tick with keys (pedal 0..255) | 25 / 17 for every car |
| `0x344` / `0x348` | brake pedal rise per tick (× 1.25) below / from pedal 144 | 12 or 17 / 2 |
| `0x34c` / `0x350` | brake pedal release per tick below / from pedal 144 | |
| `0x354` | gear change time, ticks | 3 (RX-7 2, Supra 1) |
| `0x358..0x364` | rpm drop/rise per tick, clutch open / in gear | |
| `0x368` | engine braking | |
| `0x374` / `0x574` | lateral grip curves front / rear, 512 bytes over 0..45° slip, `0x80` = 1.0 | the last byte of the front curve is never reached |
| `0x774` | checksum | |

The bytes behind the torque table up to `0x293`, the slots behind the last upshift rpm and the unused gear slots
differ randomly between cars: leftover memory. Code sites for each
field are in the `FIELDS` notes of `pbs.py`.

## TRI track files (`tri.py`)

`SIMDATA/MISC/<track>.TRI` (`AL1`..`AL3`, `AL22`, `CL1`..`CL3`, `CY1`..`CY3`: open roads; `TR1`..`TR7`: circuits).
Not packed. Described here: the header, the node table and the props, the parts the car physics reads; `nfsse/tri.py`
exports them as JSON; the terrain chunks are described below ("Terrain chunks", `track_glb.py`). Terrain chunks
(`TRKD`, 0x120 bytes each, from `0x1a4a8` to the end) are covered by Denis Auroux's NFS file specs (written for the first release: same node record,
different header and offsets) and by AndyGura's nfs-resources-converter, which were the starting point for this
table. "EXE" = the use was read in the code, "data" = checked against the 17 files only, "?" = not checked.

| Offset | Content | Checked |
|---|---|---|
| `0x00` | u32 `0x11` | data |
| `0x04` | u16 loop chunk: 0 = open road, else the chunk count (circuit) | data |
| `0x06` | u32 chunk count (≤ 600); 4 nodes per chunk | data |
| `0x0a` | u16 6 ? | |
| `0x0c` | 3 × i32 position, 16.16 ? (0 or a few mm; y = −2.55 in TR3, 4.79 in TR4) | |
| `0x24` | u32 size of the terrain chunks = count × 0x120 | data |
| `0x28` | u32 fence texture id of the circuits: the loader puts `ga00`/`ga10`/`ga20` on the terrain ids `h // 3 × 3` + 0/1/2 (EXE.md "Fences"); open roads: not read | EXE |
| `0x2c` | 600 × u32 chunk offsets (0, 0x120, ...) | data |
| `0x98c` | 2400 × 36-byte road nodes ("virtual road"); 4 × chunk count are used, the rest is zero or leftover data | EXE |
| `0x15b0c` | 600 × 3 bytes, AI speed records per chunk (below) | EXE |

The game keeps the node table unchanged as its segment table `[0x57430]`; a car's segment (car `+0x48`) is a
node index. Node record:

| Offset | Field | Note | Checked |
|---|---|---|---|
| `+0x00` / `+0x01` | u8 verge left / right, 1/8 m | distance from the node to the road edge; beyond it the shoulder surface applies | EXE `0x402f5`, `0x403b5` |
| `+0x02` / `+0x03` | u8 barrier left / right, 1/8 m | invisible wall | EXE `0x4034c`, `0x403fd`, camera `0x50269` |
| `+0x04` | u8 lanes: high nibble left of the centre line, low nibble right | AL1: 1 / 1..2; lane width = whole metres of the right verge / right lanes (table `0x7d15c`) | EXE `0x1c92e` (prop check) |
| `+0x05` | u8 wall type, high nibble left, low nibble right | 0 = hard wall (crash sound, stronger turn-away) | EXE `0x4036b`, `0x4041a` |
| `+0x06` | u8 shoulder surface, high nibble left, low nibble right | index into the surface table `0x4cc00`; the files use 0, 1 (TR3 only) and 2 | EXE `0x4030c`, `0x403c3` |
| `+0x07` | u8 track type / item mode | node mode 0–19 (table in EXE.md "Track node modes": 3 normal, 4/7 tunnel, 9 and 12/13 galleries, 5 bridge, 8 canopy, 11 grandstands, 14/15/17/18 sound sources); row of the detail table | EXE |
| `+0x08` | 3 × i32 position x, y, z; 16.16, metres | x to the right of the start direction, y up, z forward (left-handed); nodes are about 6 m apart | EXE `0x4f57e` |
| `+0x14` | u16 slope, 14-bit angle | atan(Δy / horizontal distance) to the next node, positive = uphill | EXE `0x4073d`, data |
| `+0x16` | u16 slant (bank), 14-bit angle | positive = right side lower; 0 at every node of AL1, AL2 and CY1 (others not looked at) | EXE `0x50310` (camera), data |
| `+0x18` | u16 orientation, 14-bit angle | atan2(Δx, Δz) to the next node: 0 = +z, `0x1000` = +x | EXE `0x41166`, data |
| `+0x1a` | u16 police spot flags ? | 7 nodes in AL1 (converter: bit 0 spot, 1 left side, 2 drives off, 3..4 chance) | |
| `+0x1c` | 3 × i16 side vector x, y, z; `0x8000` = 1.0 | unit vector to the right side: x, z = (cos o, −sin o) × cos(bank), y = −sin(bank). The game adds twice the value as 16.16 (1 m) to the node to span the road plane with the next node; the physics takes the bank from here, not from the slant | EXE `0x385ba`, data |
| `+0x22` | u16 0 | | data |

14-bit angles: `0x4000` = full circle; the code reads them as the high word of a dword (`sar 16`), shifts left by
10 to its 2^24 unit and wraps values above half a circle to negative. Measured on all 17 files: orientation and
slope match the direction to the next node within 0.065 rad at the worst node (AL1: 0.016 / 0.030 over 2080 nodes,
12.48 km; most tracks 0.001); the bank of the side vector equals the slant within 0.04 rad on the circuits, on
the open roads the two can differ (up to 0.18 rad in AL3, and small tilts where the slant is 0).

**AI speed records.** 600 records of 3 × u8 between the node table and the props (`0x15b0c`..`0x16214`). The game
reads them in place (`[0x174a0]`) as record node / 4 (one per chunk) in whole **m/s** (EXE.md "Traffic and police
speeds", read 2026-12-14, not emulated):

| Byte | Meaning | Read at |
|---|---|---|
| 0 | top speed of the racers (× driver, curve, rubber band factors); also a last cap for traffic and police (× 0.9–1.0 by the player's car) | `0x7e6ca`, `0x7e66b`; scaled at load `0x4f27f` |
| 1 | police threshold (about the posted limit + 10 mph): the police starts a chase when the player is faster within 5 nodes of it | `0x79ad6` |
| 2 | traffic cruise speed: same-direction traffic drives max(byte 2 × k, byte 2 − 13.4, 8.9) m/s, k = 1.0 / 0.9 / 0.8 / 0.7 per car; oncoming traffic does not use the records | `0x789dc`, police `0x7899f` |

On the open roads byte 1 is 27 (AL, CL) or 33 (CY) almost everywhere (60 / 74 mph; the speed-limit signs say
50 / 65 mph, in the German version 80 / 100 km/h; that the 10 mph are a tolerance is inferred); byte 2 varies per chunk (5 ... 44).
The indexing by chunk (record i = chunk i, nodes 4i ... 4i + 3) is also seen in the data: in 15 of the 17 files every
record past the chunk count is (20, 18, 16) and no used record has that value; CY2 has one other record past its
440 chunks (479: 3, 2, 32), TR4 holds 224 other records at 256 ... 479 (42 ... 11, 9, 5: probably leftover data)
and the default from 480 on. Value ranges of the used records: byte 0 11 ... 103, byte 1 2 ... 33, byte 2 5 ... 44;
on the circuits bytes 1 and 2 are constant per track (9 / 5, TR6 16 / 18, TR7 18 / 16). `tri.py` exports them raw
as `ai_speed_0`, `ai_speed_1`, `ai_speed_2` (one entry per used chunk, raw values in m/s).

**Props** (roadside objects), behind the node table and the 600 3-byte records above, at
`0x16214`: u32 description count, u32 prop count, `SJBO`, u32 `0x428c`, u32 0, then the descriptions and the
placed props, 16 bytes each. The game reads both in place: descriptions `[0x5bb84]`, props `[0x5bb94]`,
counts at file `+0x16214` / `+0x16218` (`[0x56608]` = file start).

| Offset | Description record | Checked |
|---|---|---|
| `+0x00` | u8 flags: bit 2 animated (type 4); bits 0 / 1 corner order of the two sides (type 6) | EXE `0x595f6`, `0x596a9` |
| `+0x01` | u8 type: 1 = 3D model, 4 = bitmap, 6 = two-sided bitmap | EXE `0x4f98e` |
| `+0x02` | u8 texture: bitmaps object slot × 4 (the low bits add to the LOD copy), 3D models the model index | EXE `0x5961b`, `0x594f0` |
| `+0x03` | u8 texture of the second side (type 6), slot × 4 | EXE `0x59746` |
| `+0x04` | i32 width, 16.16 m (bitmaps; two-sided: `+0x08` second width) | EXE `0x4fa41` |
| `+0x08` | animated (flag bit 2): u8 frame count, `+0x09` u8 clock ticks (1/60 s) per frame; the frames are the next slots | EXE `0x595f6` |
| `+0x0c` | i32 height, 16.16 m (bitmaps) | EXE `0x4fa6a` |

| Offset | Placed prop | Checked |
|---|---|---|
| `+0x00` | i32 node; the list is sorted by node and ends with node −1 (AL1: 998 of 1000) | EXE `0x1ec44` |
| `+0x04` | u8 description index (a few are past the table end; the converter takes it modulo) | EXE `0x4f976` |
| `+0x05` | u8 rotation, 1/256 circle, subtracted from the node orientation | EXE `0x4f9c2` |
| `+0x06` | u32 flags ? | |
| `+0x0a` | 3 × i16 x, y, z, 8.8 m, relative to the node, world axes | EXE `0x1ec9b`, `0x4f944` |

The converter's glb names prop i `prop_<i>` (`prop_<i>_2` for the second sprite of a two-sided bitmap); its
sprites have their foot at node + offset and their width along the game's sprite axis (checked on all 996 AL1
bitmaps: within 2 mm and 0.0001).

**Terrain chunks** (`track_glb.py`). Behind the props (description count × 16 + prop count × 16 bytes after the
20-byte `SJBO` header; `0x1a4a8` in all 17 files) follow `chunk count` records of 0x120 bytes, one per 4 nodes; they
end the file, except AL22, which has a 12-byte trailer (`CB+D`, u32 12, u32 `0xce9`; meaning unknown). "data" =
checked on the 17 files; "converter" = the converter reads it so and `track_glb.py` reproduces the terrain of all 17
converter glbs from it exactly (same mesh names, materials, triangles, winding, float32 vertex positions and UVs);
only the texture id lookup was read in the EXE (EXE.md "Terrain textures").

| Offset | Content | Checked |
|---|---|---|
| `+0x00` | `TRKD` | data |
| `+0x04` | u32 `0x114` (record size − 12) | data |
| `+0x08` | u32 0 | data |
| `+0x0c` | u8 0 | data |
| `+0x0d` | u8 fence: bit 7 left fence, bit 6 right fence, bit 5 low fence (0.9 m; clear: 2.0 m), bits 0–4 texture id − 0x20 (terrain texture id `0x20 + (f & 0x1f)`; circuits: the header's `+0x28` names the `ga00` id). Placement and drawing: EXE.md "Fences" | EXE |
| `+0x0e` | 10 × u8 terrain texture ids: 0–4 the strips right of the node line from the inside out, 5–9 the strips left of it from the inside out | converter; id → shape: EXE |
| `+0x18` | 4 rows (nodes 4c ... 4c + 3) × 11 points × 3 × i16 (x, y, z), 7 fraction bits, metres, world axes | converter |

Point 0 (A0) of a row is relative to its node; points 1–5 (A1...A5, to the right) and 6–10 (A6...A10, to the left)
are each relative to the point before (A1 and A6 to A0). In AL1 A0 is the node itself (to 1.4 cm, see below).
The terrain is 10 strips from A10 at the left edge to A5 at the right edge, each spanning the chunk's 4 rows plus
the first row of the next chunk (circuits wrap to chunk 0; the last chunk of an open road has 4 rows only).
The converter makes 2 triangles per quad (rows r, r+1 of columns k, k+1). Its other rules, all reproduced in
`track_glb.py` (converter rules, not checked against the game): strip 0 uses other columns where the node mode is 7
(A9-A2), 9 (A4-A7), 12 (A4-A8) or 13 (A5-A8), tunnels (CL2, AL3, ...); a lane split (mode 0) drops A8 and
doubles A1 (the copy moved 1 % towards A0) in that row, a lane merge (mode 2, first row of a chunk) does the same
with A7 in the next chunk's joining row; uv u = row / 2, v = 0 / 1 per strip side. Fences follow the game's EXE, not
the converter (EXE.md "Fences"): vertical strips through the rows without the lane-split doubling, right at A2, left
at A7 or A8 by the node mode, 2.0 or 0.9 m high by bit 5 of the fence byte. (The converter put the left fence at A7,
TR3 A8, with a fixed height per track: 1 m, AL1 / TR2 / TR6 2 m, TR7 1.5 m and 0.2 m inwards; `track_glb.py compare`
lists the fences of both by chunk and side but no longer compares them node by node.)

Texture ids: open roads id = 3 × group + letter (0 A, 1 B, 2 C), material `background/<group>/<letter>000` = FAM
part 0 entry `group`, shape `<letter>000` (`?001`... are its mip levels); circuits (part 0 has one FSH)
`background/0/<id/3 two digits><letter>0`. EXE (static reading, EXE.md "Terrain textures"): the game builds exactly
this table and draws nothing for an id whose shape does not exist. The letter follows the slot more than the picture: per side the five slots read A B A B C from the
inside out in most chunks (all of CY1, CL3, CY3, AL3, TR1, TR2, TR5...TR7), A B C A B on one or both sides in the
other chunks of AL1, AL2, AL22, CL1, CL2, CY2, TR3, TR4 (data). A group that holds only one letter is still addressed with
that letter (CY1 group 4 only `C000`: only id 14 = 4/C; group 8 only `B000`: id 25 = 8/B). Some ids point at a
letter the group lacks: AL1 `14/C000` (22 strips), AL2 / AL22 `11/B000`, `11/C000` (4 + 31), AL3 `7/C000` (2), CL3
`9/C000` (3, the ends of the canopy run 107–158), CY1 `10/B000`, `10/C000` (19 + 22: the transitions into and out of
tunnels and galleries), `8/C000` (1), `15/B000` (1), CY2 `4/C000` (44), `11/B000`, `11/C000` (2 + 46), CY3 `5/C000`
(7), `8/C000` (281: the outermost left strip of nearly every chunk), TR2 `01C0` (15), TR4 `02C0` (2), `10A0` (40);
577 of the 66,240 strips (0.9 %), none on CL1, CL2, TR1, TR3, TR5–TR7. Several of the groups (AL1 14, AL2 11, AL3 7, CL3 9, CY1 10,
CY2 11, CY3 5) hold only a fully transparent `A000` (2 × 3 ... 5 × 4 texels, all index 255), the others real
textures. **The game draws none of these strips** (verified in the EXE: missing shape → NULL texture pointer →
polygon skipped); the converter's glb has them as untextured (white) surfaces (the white polygons at CY1's tunnel
ends and on the AL2 bridge), `track_glb.py` leaves them out (`drawn_by_game`). Existing shapes whose pixels are all
index 255 (AL2 `11/A000`, CY2 `15`/`16`, TR3 `14`, TR4 `01`, TR6 `12`, TR7 `13`) are drawn, fully transparent (the
loader marks every shape with an index-255 pixel as type `0x45`, `0x5b270`); the glb keeps them with their alpha.

CL3 chunks 362–366: the last left edge A9-A10 is 21 to 53 m long, so strip 0 (`5/C000`) reaches back over the road
of nodes 1309–1332 (A10 within 1.9–4.3 m of those nodes horizontally, −2.8 to +2.5 m in height): the overlap near
segment 1313 is in the data, the converter adds nothing there (mode 3). More generally the terrain of the two
hairpin legs (nodes about 1280–1355 and 1424–1495, strip columns 0–9) lies over each other in plan view, 0–20 m
apart in height, and cuts through or floats over the other leg's ground; AL2 / AL22 have the same at nodes 1652–1680
against 1740–1772 (strips 0–1, up to 29 m apart, partly crossing). The game never shows a pair: it draws from the
viewer's block forward (EXE.md "Track rendering internals"; at node 1313 chunk 362 is 34 blocks ahead, beyond the
stock 28; the 44-block Enhanced build would reach it, not checked in the game). `track_overlaps.py` (`overlaps()`) finds
every terrain triangle pair of chunks more than 24 nodes apart that overlaps in plan with a height difference below
30 m somewhere in the overlap (or crossing): CL3 186 strips, AL2 / AL22 28 strips, no other track. The next pairs
are far apart (CL3 strip 0 of chunks 229–231 is 124–141 m from the road of nodes 1824–1836, AL2 44 m and more) and
are left alone. `export` cuts each such triangle along the other one's outline into `<strip>_over<k>` meshes, and
`track_glb.py overlaps` lists them with the chunks they overlap, plus the fences and props whose foot stands over the other
leg's terrain (CL3: 10 fences, 59 props, e.g. the house `prop_795` at node 1427): NFSSE Reloaded shows each listed
mesh only while the camera is nearer (in nodes) to its chunk than to the chunks it overlaps, so exactly one leg is
drawn at every place, without holes; on CL3 all switches happen at camera nodes 1387–1393, the nearest switching
mesh 102 m away.

**Props in the converter's glb** (reproduced exactly by `track_glb.py` on all 17 tracks, converter rules): every
placed-prop record i with a node inside the track becomes `prop_<i>`; the sprite quad (width × height, foot at
node + offset) is turned by −(prop rotation + node orientation) about the vertical; a two-sided bitmap adds
`prop_<i>_2`, a second quad of width 2 starting at the right end of the first, at 90°. 3D props (type 1) take FAM
part 3 entry `+0x02` (ORIP vertices with 4 fraction bits), split into `prop_<i>_<label>__<effect>__<texture>`
submeshes, uv = texel / shape size, the same rotation and offset. What Blender changes on the way: trailing blanks of
object and material names are dropped, and of a two-sided polygon's two faces the second (same vertices) is dropped.

**Converter models.** The glb made from the output of nfs-resources-converter (Blender export) holds TRI (x, y, z) as
(−z, y, −x) in glTF world coordinates, in metres: every AL1 node has a terrain vertex within 1.4 cm of that place.
The terrain vertices are stored relative to the nodes with 7 fraction bits. The road plane the game builds from
the nodes (see EXE.md) lies within 7 cm of the terrain mesh on the road and up to 0.3 m off on the shoulders
(AL1, driven line).

## Directory layout by language

The EXE has two path sets, chosen by the language in `NFS.CFG`:

| English | German |
|---|---|
| `FRONTEND/ART`, `SHOW`, `SPEECH` | `FRONTEND/GART`, `GSHOW`, `GSPEECH` |
| `SIMDATA/DASH`, `SLIDES`, `ETRACKFM` | `SIMDATA/GDASH`, `GSLIDES`, `GTRACKFM` |

`SIMDATA/MISC` is shared; German variants there use a `G` prefix/suffix (`MASKHIG.FSH`,
`TICKEG*`, `GWARN*`). German cockpit art differs from the English one.
`ETRACKFM` vs `GTRACKFM` `_001.FAM` (checked CY1, CL3 only): parts 0 (terrain textures), 2 (horizon) and 3 (3D
object) are byte-identical; only part 1 entry 2 (one roadside sprite) differs, so the terrain model is the same for
both languages there (`track_glb.py famdiff` compares part 0 shape names, sizes and pixels).
