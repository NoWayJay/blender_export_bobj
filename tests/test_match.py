"""What the mods play has to be what Blender shows."""

import math
import random
import unittest

import bpy
import numpy as np
from bpy_extras.io_utils import axis_conversion

import scenes
from scenes import export

TO_FILE = np.array(axis_conversion(to_forward='Z', to_up='Y').to_4x4())
TURN = {0: (0, 0, 0), 7: (1.2, -0.7, 0.4), 13: (2.9, 1.1, -2), 20: (0, 0.5, 3.5)}


class MatchTest(unittest.TestCase):
    def setUp(self):
        scenes.reset()

    def assert_plays(self, model, rig, action, objects=(), start=0, end=20, zero=None, between=2e-3):
        """Compare bones, and vertices of the given objects, with Blender at many moments.

        A fast turn that was sampled is exact at every frame, but not between them.
        """
        scene = bpy.context.scene
        rig.animation_data_create().action = bpy.data.actions[action]
        rig.animation_data.action_slot = bpy.data.actions[action].slots[0]
        names = {ob.name: name for ob in objects for name in model.meshes}
        zero = start if zero is None else zero
        moved = 0

        for frame in np.arange(start, end + 0.01, 0.5):
            atol = between if frame % 1 else 2e-3

            for bone in rig.pose.bones:
                bone.matrix_basis.identity()

            scene.frame_set(int(frame), subframe=frame % 1)
            depsgraph = bpy.context.evaluated_depsgraph_get()
            evaluated = rig.evaluated_get(depsgraph)
            pose = model.pose(rig.data.name, action, frame - zero)

            for bone in evaluated.pose.bones:
                expected = TO_FILE @ np.array(evaluated.matrix_world @ bone.matrix)
                np.testing.assert_allclose(pose[bone.name], expected, atol=atol, err_msg='%s at %s' % (bone.name, frame))
                moved = max(moved, np.abs(expected - model.armatures[rig.data.name][bone.name][1]).max())

            if not names:
                continue

            expected = []

            for ob in objects:
                source = ob.evaluated_get(depsgraph)
                expected += [TO_FILE @ (*(source.matrix_world @ vertex.co), 1) for vertex in source.to_mesh().vertices]
                source.to_mesh_clear()

            skin = [position for name in model.meshes for position in model.skin(name, action, frame - zero).values()]
            np.testing.assert_allclose(skin, np.array(expected)[:, :3], atol=atol, err_msg='frame %s' % frame)

        self.assertGreater(moved, 0.1, 'nothing moved, so nothing was tested')

    # Rotations

    def test_rotation_modes(self):
        quaternions = {0: (1, 0, 0, 0), 7: (0.5, 0.8, -0.3, 0), 13: (-0.2, 0.1, 0.9, 0.4), 20: (1, 0, 0, 1)}
        angles = {0: (0, 0, 1, 0), 7: (2, 1, 1, 0), 13: (5, 0, 1, 0), 20: (-1, 0, 0, 1)}

        for mode in ('XYZ', 'XZY', 'YXZ', 'YZX', 'ZXY', 'ZYX', 'QUATERNION', 'AXIS_ANGLE'):
            for interpolation in ('CONSTANT', 'LINEAR', 'BEZIER'):
                with self.subTest(mode=mode, interpolation=interpolation):
                    scenes.reset()
                    rig = scenes.rig()
                    body = scenes.box('Body', rig)
                    prop, keys = {
                        'QUATERNION': ('rotation_quaternion', quaternions),
                        'AXIS_ANGLE': ('rotation_axis_angle', angles),
                    }.get(mode, ('rotation_euler', TURN))

                    for bone in rig.pose.bones:
                        bone.rotation_mode = mode

                    for bone in ('root', 'arm'):
                        scenes.animate(rig, 'Turn', bone, prop, keys, interpolation)

                    self.assert_plays(export(), rig, 'Turn', [body], between=0.2)

    def test_rotation_has_no_sudden_turns(self):
        rig = scenes.rig()
        rig.pose.bones['arm'].rotation_mode = 'QUATERNION'
        keys = {i * 5: (math.cos(i * 0.8), 0, math.sin(i * 0.8), 0) for i in range(9)}
        scenes.animate(rig, 'Spin', 'arm', 'rotation_quaternion', keys)

        for channel in export().actions['Spin']['arm'].values():
            for key, following in zip(channel, channel[1:]):
                self.assertLess(abs(following[1] - key[1]) / (following[0] - key[0]), 1)

    def test_keys_of_other_rotation_modes_are_ignored(self):
        rig = scenes.rig()
        scenes.animate(rig, 'Turn', 'arm', 'rotation_quaternion', {0: (1, 0, 0, 0), 20: (0, 1, 0, 0)})
        scenes.animate(rig, 'Turn', 'arm', 'rotation_euler', TURN)
        self.assert_plays(export(), rig, 'Turn')

    # Curves

    def test_other_interpolations_and_modifiers(self):
        for kind in ('BOUNCE', 'ELASTIC', 'SINE', 'CYCLES', 'NOISE'):
            with self.subTest(kind=kind):
                scenes.reset()
                rig = scenes.rig()
                curves = scenes.animate(rig, 'Move', 'arm', 'rotation_euler', TURN,
                                        kind if kind in ('BOUNCE', 'ELASTIC', 'SINE') else 'BEZIER')

                if kind in ('CYCLES', 'NOISE'):
                    for curve in curves:
                        curve.modifiers.new(kind)

                self.assert_plays(export(), rig, 'Move', between=0.5)

    def test_connected_bones_dont_move(self):
        rig = scenes.rig(connect=True)
        body = scenes.box('Body', rig)
        scenes.animate(rig, 'Move', 'arm', 'location', {0: (0, 0, 0), 20: (3, 0, 0)})
        scenes.animate(rig, 'Move', 'arm', 'rotation_euler', TURN)
        self.assert_plays(export(), rig, 'Move', [body])

    def test_start_at_zero(self):
        rig = scenes.rig()
        body = scenes.box('Body', rig)
        scenes.animate(rig, 'Late', 'arm', 'rotation_euler', {frame + 50: value for frame, value in TURN.items()})
        scenes.animate(rig, 'Late', 'root', 'location', {60: (0, 0, 0), 65: (1, 0, 0)})
        self.assert_plays(export(), rig, 'Late', [body], start=50, end=70)
        self.assert_plays(export(start_at_zero=False), rig, 'Late', [body], start=50, end=70, zero=0)
        self.assertEqual(export(start_at_zero=False).duration('Late'), 70)

        action = bpy.data.actions['Late']
        action.use_frame_range, action.frame_start, action.frame_end = True, 40, 80
        self.assert_plays(export(), rig, 'Late', [body], start=40, end=80)

    # Meshes

    def test_modifiers(self):
        rig = scenes.rig()
        body = scenes.box('Body', rig)
        body.data.transform(((1, 0, 0, 2), (0, 1, 0, 0), (0, 0, 1, 0), (0, 0, 0, 1)))
        body.modifiers.new('Mirror', 'MIRROR')
        body.modifiers.move(1, 0)
        scenes.animate(rig, 'Move', 'arm', 'rotation_euler', TURN)

        self.assertEqual(len(export(apply_modifiers=False).vertices), 8)
        model = export()
        self.assertEqual(len(model.vertices), 16)
        self.assert_plays(model, rig, 'Move', [body])

    def test_subdivision_keeps_weights(self):
        rig = scenes.rig()
        body = scenes.box('Body', rig)
        body.modifiers.new('Subdivision', 'SUBSURF').levels = 2
        body.modifiers.move(1, 0)
        scenes.animate(rig, 'Move', 'arm', 'rotation_euler', TURN)
        model = export()
        self.assertEqual(len(model.vertices), 98)
        self.assert_plays(model, rig, 'Move', [body])

    def test_the_current_pose_is_not_exported(self):
        rig = scenes.rig()
        scenes.box('Body', rig)
        hat = scenes.box('Hat')
        hat.parent, hat.parent_type, hat.parent_bone = rig, 'BONE', 'arm'
        bpy.context.view_layer.update()
        rest = export(include_keyframes=False).vertices
        rig.pose.bones['root'].rotation_euler = (1, 1, 1)
        bpy.context.view_layer.update()
        np.testing.assert_allclose(export(include_keyframes=False).vertices, rest, atol=1e-5)
        self.assertEqual(rig.data.pose_position, 'POSE')
        self.assertAlmostEqual(rig.pose.bones['root'].rotation_euler.x, 1)

    def test_mesh_on_a_bone(self):
        rig = scenes.rig()
        body = scenes.box('Body', rig)
        hat = scenes.box('Hat')
        holder = bpy.data.objects.new('Holder', None)
        bpy.context.scene.collection.objects.link(holder)
        holder.parent, holder.parent_type, holder.parent_bone = rig, 'BONE', 'arm'
        hat.parent, hat.location = holder, (1, 2, 3)
        scenes.animate(rig, 'Move', 'arm', 'rotation_euler', TURN)
        bpy.context.scene.frame_set(13)
        self.assert_plays(export(), rig, 'Move', [body, hat])

    def test_weights(self):
        names = ['root', *'abcdef']
        rig = scenes.rig(bones=[(name, 'root' if name != 'root' else None) for name in names])
        rig.data.bones['f'].use_deform = False
        body = scenes.box('Body', rig, weights=False)
        shuffle = random.Random(1)

        for name in (*names, 'not a bone'):
            group = body.vertex_groups.new(name=name)

            for vertex in range(8):
                group.add([vertex], shuffle.random() if name != 'not a bone' else 1, 'REPLACE')

        for index, weights in enumerate(export().weights):
            values = {group.name: group.weight(index) for group in body.vertex_groups}
            strongest = sorted((name for name in values if name not in ('f', 'not a bone')), key=lambda n: -values[n])[:4]
            total = sum(values[name] for name in strongest)
            self.assertEqual([name for name, _ in weights], strongest)

            for name, weight in weights:
                self.assertAlmostEqual(weight, values[name] / total, 4)

    def test_meshes_are_joined(self):
        rig, other = scenes.rig(), scenes.rig('Other')
        body, _, hat = scenes.box('Body', rig), scenes.box('Dog', other), scenes.box('Hat', rig, height=3)
        scenes.box('Stone')
        scenes.animate(rig, 'Move', 'arm', 'rotation_euler', TURN)

        self.assertEqual(export(join_meshes=False).meshes.keys(), {'Body', 'Dog', 'Hat', 'Stone'})
        model = export()
        self.assertEqual({name: len(mesh['faces']) for name, mesh in model.meshes.items()},
                         {'Body': 24, 'Dog': 12, 'Stone': 12})
        bpy.data.objects.remove(other)
        bpy.data.objects.remove(bpy.data.objects['Dog'])
        bpy.data.objects.remove(bpy.data.objects['Stone'])
        self.assert_plays(export(), rig, 'Move', [body, hat])

    def test_hidden_objects_and_bone_shapes(self):
        rig = scenes.rig()
        scenes.box('Body', rig)
        rig.pose.bones['arm'].custom_shape = scenes.box('Shape')
        scenes.box('Hidden').hide_set(True)
        rig.hide_set(True)
        model = export()
        self.assertEqual((list(model.meshes), list(model.armatures)), (['Body'], ['Rig']))

    # Baking

    def test_bake_ik(self):
        rig = scenes.rig(bones=(('root', None), ('arm', 'root'), ('hand', 'arm'), ('target', None)))
        body = scenes.box('Body', rig, height=3)
        ik = rig.pose.bones['hand'].constraints.new('IK')
        ik.target, ik.subtarget, ik.chain_count = rig, 'target', 3
        scenes.animate(rig, 'Reach', 'target', 'location', {0: (0.5, 0, 0), 20: (1, -1.5, 0.5)})
        self.assertNotIn('arm', export().actions['Reach'])
        self.assert_plays(export(bake_animation=True), rig, 'Reach', [body], between=0.02)

    def test_bake_driver_and_custom_property(self):
        rig = scenes.rig()
        root, arm = rig.pose.bones['root'], rig.pose.bones['arm']
        root['bend "it"'] = 0.25
        driver = arm.driver_add('rotation_euler', 0).driver
        variable = driver.variables.new()
        variable.targets[0].id, variable.targets[0].data_path = rig, root.path_from_id() + '["bend \\"it\\""]'
        driver.expression = 'var'
        action = bpy.data.actions.new('Bend')
        rig.animation_data.action = action

        for frame, value in ((0, 0.0), (20, 2.0)):
            root['bend "it"'] = value
            root.keyframe_insert('["bend \\"it\\""]', frame=frame)

        rig.animation_data.action = None
        root['bend "it"'] = 0.25
        action.use_fake_user = True
        model = export(bake_animation=True)
        self.assertEqual(root['bend "it"'], 0.25)
        self.assert_plays(model, rig, 'Bend')

    def test_bake_special_bone_settings(self):
        for settings in ({'use_inherit_rotation': False}, {'inherit_scale': 'NONE'}, {'use_local_location': False}):
            with self.subTest(settings=settings):
                scenes.reset()
                rig = scenes.rig()

                for name, value in settings.items():
                    setattr(rig.data.bones['arm'], name, value)

                scenes.animate(rig, 'Move', 'root', 'rotation_euler', TURN, 'LINEAR')
                scenes.animate(rig, 'Move', 'root', 'scale', {0: (1, 1, 1), 20: (2, 2, 2)}, 'LINEAR')
                scenes.animate(rig, 'Move', 'arm', 'location', {0: (0, 0, 0), 20: (1, 2, 0)}, 'LINEAR')
                self.assert_plays(export(bake_animation=True), rig, 'Move', between=0.1)

    def test_bake_puts_everything_back(self):
        rig = scenes.rig()
        scenes.box('Body', rig)
        scenes.animate(rig, 'First', 'arm', 'rotation_euler', TURN)
        scenes.animate(rig, 'Second', 'root', 'location', {0: (1, 1, 1), 20: (0, 0, 0)})
        bpy.data.actions['First'].use_fake_user = True
        data = rig.animation_data
        data.nla_tracks.new().strips.new('First', 0, bpy.data.actions['First'])
        data.action_influence = 0.5
        bpy.context.scene.frame_set(5, subframe=0.5)
        rig.pose.bones['arm'].scale = (3, 3, 3)

        def state():
            return (
                data.action, data.action_slot, data.use_nla, data.action_influence, data.action_blend_type,
                bpy.context.scene.frame_current_final, rig.data.pose_position,
                [tuple(value for row in bone.matrix_basis for value in row) for bone in rig.pose.bones],
            )

        before = state()
        model = export(bake_animation=True)
        self.assertEqual(state(), before)

        # Bones without keys don't take the pose of another action
        self.assertEqual(model.actions['Second'].keys(), {'root'})
        data.use_nla, data.action_influence = False, 1
        self.assert_plays(model, rig, 'First', between=0.02)
        self.assert_plays(model, rig, 'Second')

    def test_bake_unanimated_armature_stays_clean(self):
        rig = scenes.rig()
        scenes.animate(rig, 'Move', 'arm', 'rotation_euler', TURN)
        bpy.data.actions['Move'].use_fake_user = True
        rig.animation_data_clear()
        self.assertIn('arm', export(bake_animation=True).actions['Move'])
        self.assertIsNone(rig.animation_data)

    def test_bake_makes_few_keys(self):
        rig = scenes.rig()
        scenes.animate(rig, 'Move', 'arm', 'location', {0: (0, 0, 0), 500: (5, 0, 0)}, 'LINEAR')
        self.assertEqual(len(export(bake_animation=True).actions['Move']['arm']['location', 0]), 2)
