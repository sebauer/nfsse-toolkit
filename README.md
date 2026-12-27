# nfsse-toolkit

Reverse-engineering documentation and Python tools for **The Need for Speed: Special Edition** (DOS, 1996):
the executable (NFS.EXE: code sites, car physics, camera, sound, cockpit, horizon) and the game's file formats
(PBS, TRI, FAM, BNK, FSH, QFS, CFM, cockpit archives).

It is the shared base of
- [nfsse-enhanced](https://github.com/sebauer/nfsse-enhanced): the hi-res patcher (1024x768 / 1280x960),
- [nfsse-reloaded](https://github.com/sebauer/nfsse-reloaded): a Godot 4.5 refresh with an EXE-faithful port of
  the car physics.

No EA files are included. Bring your own game files (the installed game and/or the CD).

## Documentation

- [docs/EXE.md](docs/EXE.md): NFS.EXE (LE executable): layout, fixups, the patch catalogue of nfsse-enhanced,
  track rendering, horizon, camera, cockpit view, car model, car physics (including steering input), car sound.
- [docs/FORMATS.md](docs/FORMATS.md): file formats: FSH (with cockpit archives), FAM track texture families,
  CFM car models, QFS/RefPack, EA Huffman, BAMF blit lists, FNTF fonts, BNK sound banks, PBS car specs,
  TRI track files, directory layout by language.

The docs also describe the patcher's own generators (`exe`, `masks`, `ffn`, ...); those modules live in
nfsse-enhanced.

## Python modules (`nfsse/`)

| module | what it is |
|---|---|
| `le.py` | LE executable helpers for NFS.EXE: fixups, address mapping, disassembly |
| `emu.py` | Unicorn harness: flat-loads NFS.EXE (code and data objects, fixups applied) to call pure routines |
| `qfs.py` | RefPack (QFS) codec (unpack, pack) |
| `huff.py` | decoder for EA's Huffman compression (types 0x30fb..0x35fb), byte-compatible with the game's decoder |
| `fsh.py` | FSH archive helpers: parse, palettes, images, quantisation, rebuild |
| `pbs.py` | PBS car specs (SIMDATA/CARSPECS/*.PBS): decode, field map, JSON export and rebuild |
| `tri.py` | TRI track files (SIMDATA/MISC/<track>.TRI): reader for the "virtual road", JSON export |
| `fam.py` | track texture families (SIMDATA/?TRACKFM/<track>_*.FAM): container reader, horizon, texture (by glb material name) and animated-prop export |
| `track_glb.py` | track model exporter (terrain, fences, sprite and 3D props from the TRI and a FAM) laid out like the converter's glb, fences by the EXE's rules; the command line for the modules below (`export`, `compare`, `overlaps`, `shadows`, `sides`, `shapes`, `famdiff`) |
| `glb_write.py` | glb writer (flat-shaded meshes in the converter + Blender layout) and reader, for `track_glb.py` |
| `track_overlaps.py` | terrain overlapping a far road part (hairpins of CL3, AL2 / AL22): cut and listed for Reloaded (`track_glb.py overlaps`) |
| `painted_shadows.py` | painted roof shadows (darker copies of open-road textures) found per FAM (`track_glb.py shadows`, list `painted_shadows.json`) and shade painted into walls, verges and tree walls (hand-made list `painted_sides.json`, checked by `track_glb.py sides`); export gives both their bright twin |
| `track_compare.py` | our track model against a converter glb node by node (`track_glb.py compare`), terrain shapes and FAM part 0 checks (`shapes`, `famdiff`) |
| `bnk.py` | EA sound banks (SIMDATA/SOUNDBNK/*.BNK): list the slots, export them as WAV |
| `dash.py` | cockpit archives (SIMDATA/(G)DASH/<car>DH.FSH): export the dashboard art and its animation data |
| `cfm.py` | car 3D models (SIMDATA/CARFAMS/<car>.CFM): ORIP reader, mesh export |
| `car_materials.py` | car material maps (not a game format): per-texel classes paint / glass / trim / chrome / rubber / light, heuristic proposal, preview, check |

The modules import each other by their plain names (`import qfs`), so run the tools as scripts (the script's
folder is then on the import path) or put `nfsse/` on `PYTHONPATH` when importing them from your own code.

## Usage

From the root of this repository (`<game>` = the installed game folder, `<CD>` = the mounted CD):

```
python3 nfsse/pbs.py export <CD>/SIMDATA/CARSPECS <out dir>       # one JSON per car
python3 nfsse/pbs.py build  <car.json> <out.PBS>                  # RefPack packed, checksum fixed
python3 nfsse/tri.py export <game>/SIMDATA/MISC/AL1.TRI <out.json> # virtual road as JSON
python3 nfsse/tri.py info   <game>/SIMDATA/MISC/AL1.TRI            # header and value statistics
python3 nfsse/fam.py horizon <game>/SIMDATA/NTRACKFM/AL1_T01.FAM <out.png>  # horizon PNG + JSON
python3 nfsse/fam.py info    <track.FAM>                           # parts and the horizon shape
python3 nfsse/fam.py textures <track.FAM> <out dir>                # every texture by glb material name + map.json
python3 nfsse/fam.py texcheck <track 001.FAM> <track.glb>          # export == the converter glb's textures?
python3 nfsse/track_glb.py export <track.TRI> <track.FAM> <out.glb>  # terrain glb (textures need numpy + Pillow)
python3 nfsse/track_glb.py compare <track.TRI> <track.FAM> <converter.glb> [--textures]  # == the converter glb?
python3 nfsse/track_glb.py shadows <game>/SIMDATA [--write]         # painted roof shadows -> nfsse/painted_shadows.json
python3 nfsse/track_glb.py sides <game>/SIMDATA                    # check nfsse/painted_sides.json, print candidates
python3 nfsse/bnk.py info   <file.BNK | dir>                       # slots, formats, loops
python3 nfsse/bnk.py export <file.BNK | dir> <out dir>             # WAV per slot + JSON per bank
python3 nfsse/dash.py info   <game>/SIMDATA/DASH <car>             # shapes and point lists
python3 nfsse/dash.py export <game>/SIMDATA/DASH <out dir> [cars]  # PNG per shape + JSON per car
python3 nfsse/cfm.py info   <CFM>                                  # header, textures, labels, morphs
python3 nfsse/cfm.py export <game>/SIMDATA/CARFAMS <out dir> [cars] # mesh JSON + texture PNGs per car (--no-low: no low-poly model)
python3 nfsse/car_materials.py suggest <out dir>/<CAR> <CAR>.json   # material map proposal (see FORMATS.md)
python3 nfsse/le.py <start>:<end>                                  # disassemble NFS.EXE (hex addresses)
```

`le.py` and `emu.py` read the game folder from the environment variable `NFSSE_GAME` (default: `NFSSE` next to
this repository) and expect `NFS.EXE` there. `le.py` caches the EXE's fixups in `nfsse/fix.pkl` (ignored by git);
delete it after switching the EXE.

## Requirements

Python 3.9 or newer. `pip install -r requirements.txt`:
- numpy and Pillow: `fsh`, `fam`, `dash`, `cfm`, `car_materials`; numpy also for `qfs.pack` (so for `pbs.py build`),
- unicorn 2.1.4: `emu`,
- capstone (optional): only `le.dis()`.

Reading and exporting with `pbs`, `tri`, `bnk`, `qfs`/`huff` (unpacking) and `le` (without `dis`) needs only the
standard library.

## Licence

- Code: MIT, see [LICENSE](LICENSE).
- Exception: parts of `nfsse/track_glb.py` (track geometry and naming rules), of `nfsse/glb_write.py` (axis and
  texture coordinate rules of the converter + Blender glb) and the `LISTED_PAL` entry in `nfsse/fam.py` are derived
  from [nfs-resources-converter](https://github.com/AndyGura/nfs-resources-converter) by AndyGura and stay under the
  Apache License 2.0, see [LICENSES/Apache-2.0.txt](LICENSES/Apache-2.0.txt). They were rewritten and changed for
  this toolkit (details in the head of `track_glb.py` and `glb_write.py`).
- Documentation (`docs/`): Creative Commons Attribution 4.0 International (CC BY 4.0), see
  [LICENSE-docs](LICENSE-docs).

The Need for Speed is a trademark of Electronic Arts. This project is not affiliated with or endorsed by
Electronic Arts. No game data is included.
