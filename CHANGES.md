# Changes

## 1.0.0

* The export options are grouped in panels
* The Actions option chooses which actions are exported. Actions of armatures that aren't exported are left out by default
* Warnings after the export about what Minecraft shows in another way: vertices without weights, meshes without an armature, several armatures, Preserve Volume, hidden objects, and motion that needs Bake Animation
* GitHub runs the tests in every supported Blender version, and attaches the ZIP to releases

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

What Minecraft plays now matches what Blender shows:

* Modifiers are applied, so Mirror, Subdivision and others are exported. The Apply Modifiers option turns it off
* Quaternion, axis-angle and all Euler rotation orders are exported, and not only XYZ
* The new Bake Animation option records constraints (IK), drivers and special bone settings
* Easing types, curve modifiers and baked curves that the mods don't know are turned into keys
* Meshes parented to a bone follow it
* The meshes of an armature are joined in one, because BBS shows only one mesh. The Join Meshes option turns it off
* Actions start at once, and not at the frame of their first key. The Start at Zero option turns it off
* Weights: only deforming bones, the four strongest of each vertex, adding up to 1
* The pose of the current frame no longer changes the exported mesh
* The location of connected bones is left out, because Blender ignores it
* Hidden objects and custom bone shapes are left out

## From `io_scene_obj` to `io_export_bobj`

Changes made to `io_scene_obj` to form `io_export_bobj`:

* Added code to export armatures, animations and vertex weights within `export_obj.py`
* Changed Triangulate Faces option hardcoded to be enabled by default
* Removed completely importing feature (file `import_obj.py`)
* Removed extra OBJ export options that are unnecessary for BOBJ export: Animation, Apply modifiers, Use Modifiers Render Settings, Include Edges, Smooth Groups, Bitflag Smooth Groups, Write Normals, Include UVs, Write Materials, Triangulate Faces, Write Nurbs, Polygroups, Objects as OBJ Objects, Objects as OBJ Groups, Material Groups, and Scale
* Renamed `export_obj.py` to `export_bobj.py`

If I compiled the list of changes wrong or violated GPL v3 in any way, please let me know at mchorselessrider@gmail.com, that's the first time I'm doing this. Thank you!