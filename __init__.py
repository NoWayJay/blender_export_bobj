# ##### BEGIN GPL LICENSE BLOCK #####
#
#  This program is free software; you can redistribute it and/or
#  modify it under the terms of the GNU General Public License
#  as published by the Free Software Foundation; either version 2
#  of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.
#
#  You should have received a copy of the GNU General Public License
#  along with this program; if not, write to the Free Software Foundation,
#  Inc., 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301, USA.
#
# ##### END GPL LICENSE BLOCK #####

import bpy
from bpy.props import BoolProperty, EnumProperty, StringProperty
from bpy_extras.io_utils import ExportHelper, axis_conversion, orientation_helper

if "export_bobj" in locals():
    import importlib
    importlib.reload(export_bobj)
else:
    from . import export_bobj


@orientation_helper(axis_forward='Z', axis_up='Y')
class ExportBOBJ(bpy.types.Operator, ExportHelper):
    """Export meshes, armatures and keyframes for the S&B and BBS Minecraft mods"""
    bl_idname = "export_scene.bobj"
    bl_label = "Export Blockbuster OBJ"
    bl_options = {'PRESET'}

    filename_ext = ".bobj"
    filter_glob: StringProperty(default="*.bobj", options={'HIDDEN'})

    use_selection: BoolProperty(
        name="Selection Only",
        description="Export selected objects only. The armature of a selected mesh is always included",
        default=False,
    )
    include_geometry: BoolProperty(
        name="Export Geometry",
        description="Include meshes and armatures in the file",
        default=True,
    )
    apply_modifiers: BoolProperty(
        name="Apply Modifiers",
        description="Export meshes with their modifiers, like Mirror and Subdivision, as seen in the viewport. "
                    "The Armature modifier always stays animated",
        default=True,
    )
    join_meshes: BoolProperty(
        name="Join Meshes",
        description="Put all meshes of an armature together in one, under the name of the first. "
                    "BBS shows only one mesh. Turn it off for S&B models with a texture per mesh",
        default=True,
    )
    include_keyframes: BoolProperty(
        name="Export Keyframes",
        description="Include actions in the file",
        default=True,
    )
    actions: EnumProperty(
        name="Actions",
        description="Which actions go in the file",
        items=(
            ('MATCHING', "Of These Armatures", "Actions that move bones of the exported armatures"),
            ('ACTIVE', "In Use", "Only the actions that the exported armatures use now, also in the NLA editor"),
            ('ALL', "All", "Every action that moves bones, even of other armatures"),
        ),
        default='MATCHING',
    )
    bake_animation: BoolProperty(
        name="Bake Animation",
        description="Record how the bones really move, including constraints (IK), drivers and special bone settings. "
                    "Makes a bigger file and takes longer",
        default=False,
    )
    start_at_zero: BoolProperty(
        name="Start at Zero",
        description="Move every action so it starts at once, instead of waiting for the frame of its first key",
        default=True,
    )
    whole_ticks: BoolProperty(
        name="Whole Ticks",
        description="Cut keyframe times down to whole Minecraft ticks, like older versions of this add-on. "
                    "Keys that are close together can end up on the same tick",
        default=False,
    )

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False

        layout.prop(self, "use_selection")

        self.draw_panel("Geometry", "include_geometry", ("apply_modifiers", "join_meshes"))
        self.draw_panel("Animation", "include_keyframes", (
            "actions", "bake_animation", "start_at_zero", "whole_ticks"))

        header, body = layout.panel("bobj_axes", default_closed=True)
        header.label(text="Axes")

        if body:
            body.prop(self, "axis_forward")
            body.prop(self, "axis_up")

    def draw_panel(self, title, switch, options):
        """A panel with a checkbox in its title that turns all of its options on and off."""
        header, body = self.layout.panel("bobj_" + title.lower())
        header.use_property_split = False
        header.prop(self, switch, text=title)

        if body:
            body.active = getattr(self, switch)

            for option in options:
                body.prop(self, option)

    def execute(self, context):
        keywords = self.as_keywords(ignore=("axis_forward", "axis_up", "check_existing", "filter_glob", "filepath"))
        settings = export_bobj.Settings(
            global_matrix=axis_conversion(to_forward=self.axis_forward, to_up=self.axis_up).to_4x4(),
            **keywords,
        )

        try:
            warnings = export_bobj.save(context, self.filepath, settings)
        except OSError as error:
            self.report({'ERROR'}, "Could not write the file: %s" % error)
            return {'CANCELLED'}

        # Blender shows these in a pop-up
        for warning in warnings:
            self.report({'WARNING'}, warning)

        return {'FINISHED'}


def menu_func_export(self, context):
    self.layout.operator(ExportBOBJ.bl_idname, text="Blockbuster OBJ (.bobj)")


def register():
    bpy.utils.register_class(ExportBOBJ)
    bpy.types.TOPBAR_MT_file_export.append(menu_func_export)


def unregister():
    bpy.types.TOPBAR_MT_file_export.remove(menu_func_export)
    bpy.utils.unregister_class(ExportBOBJ)
