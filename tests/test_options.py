import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

import bpy

import scenes
from io_export_bobj import ExportBOBJ, export_bobj
from scenes import export

MOVE = {0: (0, 0, 0), 10: (1, 0, 0)}


def warnings(**options):
    exporter = export_bobj.Exporter(bpy.context, export_bobj.Settings(**options))
    exporter.export()

    return exporter.warnings


class OptionsTest(unittest.TestCase):
    def setUp(self):
        scenes.reset()

    def assert_warns(self, text, **options):
        found = warnings(**options)
        self.assertTrue(any(text in warning for warning in found), found)

    def test_a_good_model_has_no_warnings(self):
        rig = scenes.rig()
        scenes.box('Body', rig)
        scenes.animate(rig, 'Walk', 'arm', 'location', MOVE)
        self.assertEqual(warnings(), [])

    def test_actions(self):
        rig, other = scenes.rig(), scenes.rig('Other', bones=(('wheel', None),))
        scenes.box('Body', rig).select_set(True)
        scenes.animate(rig, 'Walk', 'arm', 'location', MOVE)
        scenes.animate(rig, 'Run', 'arm', 'location', MOVE)
        scenes.animate(other, 'Roll', 'wheel', 'location', MOVE)
        rig.select_set(True)
        other.select_set(False)

        for choice, names in (('MATCHING', {'Walk', 'Run'}), ('ACTIVE', {'Run'}), ('ALL', {'Walk', 'Run', 'Roll'})):
            with self.subTest(actions=choice):
                self.assertEqual(export(use_selection=True, actions=choice).actions.keys(), names)

    def test_actions_only(self):
        rig = scenes.rig()
        scenes.box('Body', rig)
        scenes.animate(rig, 'Walk', 'arm', 'location', MOVE)
        model = export(include_geometry=False)
        self.assertEqual((len(model.vertices), len(model.armatures), list(model.actions)), (0, 0, ['Walk']))
        self.assertEqual(export(include_keyframes=False).actions, {})

    def test_warnings(self):
        rig = scenes.rig()
        body = scenes.box('Body', rig)
        body.vertex_groups['arm'].remove([0, 1, 2, 3, 4, 5, 6, 7])
        body.modifiers[0].use_deform_preserve_volume = True
        self.assert_warns('4 of 8 vertices of "Body"')
        self.assert_warns('Preserve Volume')

        scenes.box('Stone')
        self.assert_warns("BBS won't show them: Stone")
        scenes.rig('Other')
        self.assert_warns('this one has 2: Rig, Other')
        scenes.box('Ghost').hide_set(True)
        self.assert_warns('left out: Ghost')

        rig.keyframe_insert('location', frame=0)
        self.assert_warns('moves the whole object "Rig"')

    def test_bake_is_suggested(self):
        rig = scenes.rig()
        scenes.box('Body', rig)
        scenes.animate(rig, 'Walk', 'root', 'location', MOVE)
        rig.pose.bones['arm'].constraints.new('COPY_ROTATION')
        self.assert_warns('Turn on Bake Animation')

    def test_the_window_shows_every_option(self):
        class Window(SimpleNamespace):
            draw_panel = ExportBOBJ.draw_panel

        options = set(ExportBOBJ.__annotations__) - {'filter_glob', 'filename_ext'} | {'axis_forward', 'axis_up'}
        layout, shown = MagicMock(), []
        layout.panel.return_value = layout, layout
        layout.prop.side_effect = lambda _, option, **__: shown.append(option)
        ExportBOBJ.draw(Window(layout=layout, include_geometry=True, include_keyframes=True), None)
        self.assertEqual(sorted(shown), sorted(options))

    def test_empty_scene(self):
        self.assert_warns('no mesh')
        self.assertEqual(export().vertices, [])
