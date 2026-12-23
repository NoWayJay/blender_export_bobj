# Changes

## 0.2.0

* Works in Blender 4.5 LTS, 5.2 LTS and 5.3, and installs as an extension. Blender 2.7 to 4.4 are no longer supported
* Reads the per-slot animation curves that replaced `Action.fcurves` in Blender 5.0
* Spaces are replaced in the names of armatures and actions too, and names that become equal get a number
* Meshes linked by an Armature modifier, and not only by parenting, are attached to their armature
* Exporting only the selected meshes brings their armatures along
* Meshes without UVs can be exported
* Keyframe times are exact. The Whole Ticks option brings the old rounding back
* The scene's FPS Base is taken into account
* Bezier handles that reach past the next key are shortened like Blender does
* Muted curves are left out
* Mirrored objects are no longer inside out
* Removed the Keep Vertex Order option, which did nothing, and the export of instances
* Added automatic tests

## From `io_scene_obj` to `io_export_bobj`

Changes made to `io_scene_obj` to form `io_export_bobj`:

* Added code to export armatures, animations and vertex weights within `export_obj.py`
* Changed Triangulate Faces option hardcoded to be enabled by default
* Removed completely importing feature (file `import_obj.py`)
* Removed extra OBJ export options that are unnecessary for BOBJ export: Animation, Apply modifiers, Use Modifiers Render Settings, Include Edges, Smooth Groups, Bitflag Smooth Groups, Write Normals, Include UVs, Write Materials, Triangulate Faces, Write Nurbs, Polygroups, Objects as OBJ Objects, Objects as OBJ Groups, Material Groups, and Scale
* Renamed `export_obj.py` to `export_bobj.py`

If I compiled the list of changes wrong or violated GPL v3 in any way, please let me know at mchorselessrider@gmail.com, that's the first time I'm doing this. Thank you!