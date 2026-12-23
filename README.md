# Blockbuster OBJ exporter for Blender

Exports **BOBJ** files from **Blender 4.5 LTS or newer**. BOBJ is an extension of the OBJ format that adds vertex weights, armatures and bone animations (in form of keyframes). It's used by the [S&B](https://github.com/mchorse/snb) and [BBS](https://github.com/mchorse/bbs-mod) Minecraft mods.

This add-on is based (i.e. modified to suit my format needs) on the bundled `io_scene_obj` Blender add-on (written by Campbell Barton and Bastien Montagne) which is under **GPL license** (see Python source code for license header). To comply with GPL license, the list of changes from the original source code is available in `CHANGES.md`. 

## Installing

1. Download this repository as a ZIP: **Code > Download ZIP**.
2. In Blender, open **Edit > Preferences > Get Extensions**.
3. Open the drop-down menu in the top right corner and pick **Install from Disk...**
4. Choose the ZIP you downloaded.

The exporter is under **File > Export > Blockbuster OBJ (.bobj)**.

For Blender 2.7 and 2.8, use [McHorse's downloads](https://github.com/mchorse/io_export_bobj/releases).

## Tests

```
blender --background --factory-startup --python-exit-code 1 --python tests/run.py
```
