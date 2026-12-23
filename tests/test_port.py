import math
import os
import tempfile
import unittest

import bpy
import numpy as np

import scenes
from bobj import Model, sample


def export(**options):
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, 'model.bobj')
        assert bpy.ops.export_scene.bobj(filepath=path, **options) == {'FINISHED'}

        return Model(path)


class PortTest(unittest.TestCase):
    def setUp(self):
        scenes.reset()

    def test_geometry(self):
        rig = scenes.rig()
        scenes.box('Body', rig, link='PARENT')
        model = export()

        self.assertEqual(len(model.meshes['Body']['faces']), 12)
        self.assertEqual(len(model.vertices), 8)
        self.assertEqual(model.meshes['Body']['armature'], 'Rig')
        self.assertTrue(all(len(weights) == 1 for weights in model.weights))

        # Blender's up is Minecraft's up
        self.assertAlmostEqual(max(y for _, y, _ in model.vertices), 2)
        self.assertEqual({parent for parent, _ in model.armatures['Rig'].values()}, {'', 'root'})

    def test_faces_look_outside(self):
        for scale in ((1, 1, 1), (-1, 1, 1), (1, 2, 3)):
            with self.subTest(scale=scale):
                scenes.reset()
                scenes.box('Body').scale = scale
                bpy.context.view_layer.update()
                model = export()
                center = np.mean(model.vertices, axis=0)

                for face in model.meshes['Body']['faces']:
                    a, b, c = (np.array(model.vertices[corner[0]]) for corner in face)
                    outside = np.cross(b - a, c - a)
                    self.assertGreater(outside @ (a - center), 0)

                    for corner in face:
                        self.assertGreater(outside @ model.normals[corner[2]] / np.linalg.norm(outside), 0.99)

    def test_mesh_without_uvs(self):
        scenes.box('Body', scenes.rig(), uv=False)
        self.assertEqual(len(export().uvs), 1)

    def test_armature_modifier(self):
        scenes.box('Body', scenes.rig(), link='MODIFIER')
        self.assertEqual(export().meshes['Body']['armature'], 'Rig')

    def test_no_weights_without_armature(self):
        ob = scenes.box('Body')
        ob.vertex_groups.new(name='group').add(range(8), 1, 'REPLACE')
        self.assertFalse(any(export().weights))

    def test_selection_brings_the_armature(self):
        scenes.box('Body', scenes.rig()).select_set(True)
        scenes.box('Other')
        bpy.context.view_layer.objects.active.select_set(False)
        model = export(use_selection=True)
        self.assertEqual((list(model.meshes), list(model.armatures)), (['Body'], ['Rig']))

    def test_names_with_spaces(self):
        rig = scenes.rig('My Rig', bones=(('root bone', None), ('left "arm"', 'root bone')))
        scenes.box('My Body', rig)
        scenes.animate(rig, 'Run Fast', 'left "arm"', 'location', {0: (0, 0, 0), 10: (1, 0, 0)})
        scenes.animate(rig, 'Run Slow', 'root bone', 'location', {0: (0, 0, 0), 10: (1, 0, 0)})
        model = export()

        self.assertEqual(model.meshes['My_Body']['armature'], 'My_Rig')
        self.assertEqual(set(model.actions), {'Run_Fast', 'Run_Slow'})
        self.assertEqual(list(model.actions['Run_Fast']), ['left_"arm"'])
        self.assertEqual({bone for weights in model.weights for bone, _ in weights}, set(model.armatures['My_Rig']))

    def test_names_that_become_equal(self):
        rig = scenes.rig(bones=(('an arm', None), ('an_arm', 'an arm')))
        scenes.box('Body', rig)
        scenes.animate(rig, 'Run Fast', 'an arm', 'location', {0: (0, 0, 0), 10: (1, 0, 0)})
        scenes.animate(rig, 'Run_Fast', 'an_arm', 'location', {0: (0, 0, 0), 10: (2, 0, 0)})
        model = export()

        self.assertEqual(model.armatures['Rig'].keys(), {'an_arm_2', 'an_arm'})
        self.assertEqual(model.actions['Run_Fast_2']['an_arm_2']['location', 0][-1][1], 1)
        self.assertEqual(model.actions['Run_Fast']['an_arm']['location', 0][-1][1], 2)

    def test_exact_times(self):
        for fps, base in ((20, 1), (24, 1), (30, 1.001), (60, 1)):
            with self.subTest(fps=fps):
                scenes.reset(fps, base)
                rig = scenes.rig()
                scenes.box('Body', rig)
                scenes.animate(rig, 'Walk', 'arm', 'location', {frame: (frame, 0, 0) for frame in range(1, 61)})
                times = [key[0] for key in export().actions['Walk']['arm']['location', 0]]

                self.assertEqual(len(set(times)), 60)
                self.assertAlmostEqual(times[-1] - times[0], 59 * 20 * base / fps, 4)

    def test_whole_ticks(self):
        scenes.reset(24)
        rig = scenes.rig()
        scenes.animate(rig, 'Walk', 'arm', 'location', {3: (1, 0, 0), 9: (2, 0, 0)})
        self.assertEqual([key[0] for key in export(whole_ticks=True).actions['Walk']['arm']['location', 0]], [2, 7])

    def test_curves_play_like_blender(self):
        rig = scenes.rig()
        keys = {0: (0, 0, 0), 5: (1.5, -1, 0), 8: (1, 2, 0), 20: (0, 0, 1)}

        for interpolation in ('CONSTANT', 'LINEAR', 'BEZIER'):
            with self.subTest(interpolation=interpolation):
                name = interpolation.title()
                curves = scenes.animate(rig, name, 'arm', 'rotation_euler', keys, interpolation)

                # A handle that reaches past the next key
                point = curves[0].keyframe_points[1]
                point.handle_right_type = point.handle_left_type = 'FREE'
                point.handle_right = (12, 4)
                group = export().actions[name]['arm']

                for curve in curves:
                    for frame in np.arange(0, 20, 0.25):
                        self.assertAlmostEqual(
                            sample(group['rotation', curve.array_index], frame), curve.evaluate(frame), 3)

    def test_flat_keys_with_raised_handles_are_kept(self):
        curves = scenes.animate(scenes.rig(), 'Walk', 'arm', 'location', {0: (0, 0, 0), 10: (0, 0, 0)})
        point = curves[0].keyframe_points[0]
        point.handle_right_type = 'FREE'
        point.handle_right = (3, 1)
        self.assertEqual(list(export().actions['Walk']['arm']), [('location', 0)])

    def test_muted_curves_are_left_out(self):
        curves = scenes.animate(scenes.rig(), 'Walk', 'arm', 'location', {0: (0, 0, 0), 10: (1, 1, 0)})
        curves[0].mute = True
        self.assertEqual(list(export().actions['Walk']['arm']), [('location', 1)])

    def test_slots(self):
        first, second = scenes.rig('First'), scenes.rig('Second')
        move = {0: (0, 0, 0), 10: (1, 0, 0)}
        scenes.animate(first, 'Together', 'root', 'location', move, slot='First')
        scenes.animate(second, 'Together', 'arm', 'location', move, slot='Second')
        scenes.animate(first, 'Apart', 'arm', 'location', move, slot='First')
        scenes.animate(second, 'Apart', 'arm', 'location', move, slot='Second')
        actions = export().actions

        self.assertEqual(actions.keys(), {'Together', 'Apart', 'Apart_Second'})
        self.assertEqual(actions['Together'].keys(), {'root', 'arm'})

    def test_several_meshes_share_one_file(self):
        rig = scenes.rig()
        scenes.box('Body', rig)
        scenes.box('Hat', rig, uv=False)
        model = export()
        used = {corner[0] for face in model.meshes['Hat']['faces'] for corner in face}
        self.assertEqual(used, set(range(8, 16)))

    def test_edit_mode(self):
        rig = scenes.rig()
        ob = scenes.box('Body', rig)
        bpy.context.view_layer.objects.active = ob
        bpy.ops.object.mode_set(mode='EDIT')
        self.assertEqual(len(export().vertices), 8)
        self.assertEqual(ob.mode, 'EDIT')

    def test_rest_position_matches(self):
        rig = scenes.rig()
        rig.location, rig.rotation_euler, rig.scale = (1, 2, 3), (0.5, 0, 1), (2, 2, 2)
        scenes.box('Body', rig, link='PARENT')
        scenes.animate(rig, 'Walk', 'arm', 'rotation_euler', {0: (0, 0, 0), 10: (math.pi / 2, 0, 0)})
        bpy.context.scene.frame_set(0)
        model = export()

        for index, position in model.skin('Body', 'Walk', 0).items():
            np.testing.assert_allclose(position, model.vertices[index], atol=1e-4)
