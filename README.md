# Blockbuster OBJ exporter for Blender

Exports **BOBJ** files from **Blender 4.5 LTS or newer** (tested in 4.5, 5.2 and 5.3). BOBJ is an extension of the OBJ format that adds vertex weights, armatures and bone animations (in form of keyframes). It's used by the [S&B](https://github.com/mchorse/snb) and [BBS](https://github.com/mchorse/bbs-mod) Minecraft mods.

This add-on is based (i.e. modified to suit my format needs) on the bundled `io_scene_obj` Blender add-on (written by Campbell Barton and Bastien Montagne) which is under **GPL license** (see Python source code for license header). To comply with GPL license, the list of changes from the original source code is available in `CHANGES.md`. 

## Installing

1. If you have an older version of this add-on, remove it first: **Edit > Preferences > Add-ons**, search for "BOBJ" or "Blockbuster", and uninstall it.
2. Download this repository as a ZIP: **Code > Download ZIP**. Don't unpack it.
3. In Blender, open **Edit > Preferences > Get Extensions**.
4. Open the drop-down menu in the top right corner and pick **Install from Disk...**
5. Choose the ZIP you downloaded.

The exporter is under **File > Export > Blockbuster OBJ (.bobj)**. To update, install the new ZIP the same way.

For Blender 2.7 and 2.8, use [McHorse's downloads](https://github.com/mchorse/io_export_bobj/releases).

## Exporting

1. Link your mesh to the armature: select the mesh, then the armature, and press **Ctrl+P > With Automatic Weights**. A mesh parented to a single bone works too.
2. Animate the bones in Pose Mode. Every action becomes an animation with the same name (spaces become `_`).
3. Pick **File > Export > Blockbuster OBJ (.bobj)** and export.

If something in the scene won't look the same in Minecraft, a message tells you after the export.

| Option | What it does |
| --- | --- |
| Selection Only | Exports only the selected objects, and the armatures of the selected meshes |
| Geometry | Includes meshes and armatures. Turn it off to export only animations |
| Apply Modifiers | Exports meshes with their modifiers (Mirror, Subdivision...), as seen in the viewport |
| Join Meshes | Puts all meshes of an armature together, because **BBS shows only one mesh**. Turn it off for S&B models that have a texture per mesh |
| Animation | Includes the actions |
| Actions | Which actions are included: those that move the exported armatures, only those in use, or all |
| Bake Animation | Records how the bones really move. **Turn it on if your rig uses IK, other constraints or drivers** |
| Start at Zero | Makes every action start at once, whatever the frame of its first key |
| Whole Ticks | Rounds key times down to Minecraft ticks, like older versions |

Things to know:

* BBS loads only one armature per file. With more characters in the scene, select one and use Selection Only.
* Only bones are animated. Moving the whole armature object, and shape keys, aren't exported.
* Up to four bones can move a vertex.
* S&B scales a bone before rotating it, and Blender after. A bone that rotates and has a different scale per axis looks different there. BBS does it like Blender.

## Tests

```
blender --background --factory-startup --python-exit-code 1 --python tests/run.py
```

GitHub runs them in every supported Blender version. Publishing a release there attaches the ZIP to it.
