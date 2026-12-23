"""Small scenes for the tests."""

import os
import tempfile

import bmesh
import bpy

from bobj import Model


def export(**options):
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, 'model.bobj')
        assert bpy.ops.export_scene.bobj(filepath=path, **options) == {'FINISHED'}

        return Model(path)


def reset(fps=20, fps_base=1.0):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    render = bpy.context.scene.render
    render.fps, render.fps_base = fps, fps_base


def rig(name='Rig', bones=(('root', None), ('arm', 'root')), connect=False):
    """An armature whose bones are stacked on top of each other, one unit long."""
    data = bpy.data.armatures.new(name)
    ob = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(ob)
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode='EDIT')

    for i, (bone, parent) in enumerate(bones):
        edit = data.edit_bones.new(bone)
        edit.head, edit.tail = (0, 0, i), (0, 0, i + 1)

        if parent:
            edit.parent = data.edit_bones[parent]
            edit.use_connect = connect

    bpy.ops.object.mode_set(mode='OBJECT')

    for bone in ob.pose.bones:
        bone.rotation_mode = 'XYZ'

    return ob


def box(name, armature=None, link='MODIFIER', uv=True, weights=True, height=2):
    """A box around the bones. Its lower half follows the first one, its upper half the second."""
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1, calc_uvs=uv)

    for vertex in bm.verts:
        vertex.co.z = (vertex.co.z + 0.5) * height

    bm.to_mesh(mesh)
    bm.free()
    ob = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(ob)

    if armature:
        if weights:
            for i, bone in enumerate(list(armature.data.bones)[:2]):
                group = ob.vertex_groups.new(name=bone.name)
                group.add([v.index for v in mesh.vertices if (v.co.z > height / 2) == bool(i)], 1, 'REPLACE')

        if link == 'MODIFIER':
            ob.modifiers.new('Armature', 'ARMATURE').object = armature
        else:
            ob.parent = armature

    return ob


def animate(armature, action, bone, prop, keys, interpolation='BEZIER', slot=None):
    """Insert {frame: value} keys for a property of a bone."""
    data = armature.animation_data_create()
    action = bpy.data.actions.get(action) or bpy.data.actions.new(action)
    data.action = action

    if slot:
        data.action_slot = next((s for s in action.slots if s.name_display == slot), None) \
            or action.slots.new('OBJECT', slot)

    pose_bone = armature.pose.bones[bone]
    path = pose_bone.path_from_id(prop)

    for frame, value in keys.items():
        setattr(pose_bone, prop, value)
        armature.keyframe_insert(path, frame=frame)

    curves = [curve for bag in action.layers[0].strips[0].channelbags if bag.slot == data.action_slot
              for curve in bag.fcurves if curve.data_path == path]

    for curve in curves:
        for point in curve.keyframe_points:
            point.interpolation = interpolation

        curve.update()

    return curves
