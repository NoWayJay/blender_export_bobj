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

"""Writes .bobj files: OBJ meshes plus vertex weights, armatures and keyframes.

The files are read by the S&B and BBS mods. Their parser splits every line on
single whitespace characters, so no name written here may contain any.
"""

import os
import re
from collections import namedtuple
from dataclasses import dataclass, field

import bpy
import numpy as np
from mathutils import Matrix

# Minecraft runs at 20 ticks per second, and keyframe times are in ticks
TICKS_PER_SECOND = 20

GEOMETRY_TYPES = {'MESH', 'CURVE', 'SURFACE', 'FONT', 'META'}

BONE_CURVE = re.compile(r'^pose\.bones\["((?:[^"\\]|\\.)*)"\]\.(\w+)$')

# F-Curve property -> channel name in the file and its value at rest
CHANNELS = {
    'location': ('location', 0.0),
    'rotation_euler': ('rotation', 0.0),
    'scale': ('scale', 1.0),
}


@dataclass
class Settings:
    use_selection: bool = False
    include_geometry: bool = True
    include_keyframes: bool = True
    whole_ticks: bool = False
    global_matrix: Matrix = field(default_factory=Matrix)


# Times are in Blender frames until they are written
Key = namedtuple('Key', 'frame value interpolation left_x left_y right_x right_y')


def name_compat(name):
    return re.sub(r'\s', '_', name)


def unique_names(items):
    """Map each key of (key, name) pairs to a name without spaces that no other key has.

    Names that need no change are kept first, so "Run_Fast" stays as it is even
    when a "Run Fast" comes before it.
    """
    items = list(items)
    result = {}
    taken = set()

    for unchanged in (True, False):
        for key, name in items:
            if key in result or (name_compat(name) == name and name not in taken) != unchanged:
                continue

            base = unique = name_compat(name)
            number = 2

            while unique in taken:
                unique = '%s_%d' % (base, number)
                number += 1

            taken.add(unique)
            result[key] = unique

    return result


def find_armature(ob):
    """The armature that deforms the given object, or the one it is parented to."""
    for modifier in ob.modifiers:
        if modifier.type == 'ARMATURE' and modifier.object and modifier.show_viewport:
            return modifier.object

    parent = ob.parent

    while parent:
        if parent.type == 'ARMATURE':
            return parent

        parent = parent.parent

    return None


def bone_curves(channelbag):
    """Group the bone curves of a channelbag as {bone name: [(property, curve)]}."""
    bones = {}

    for curve in channelbag.fcurves:
        match = BONE_CURVE.match(curve.data_path)

        if match and not curve.mute and not (curve.group and curve.group.mute):
            name = bpy.utils.unescape_identifier(match.group(1))
            bones.setdefault(name, []).append((match.group(2), curve))

    return bones


def action_channelbags(action):
    for layer in action.layers:
        for strip in layer.strips:
            if strip.type == 'KEYFRAME':
                yield from strip.channelbags


def curve_keys(curve):
    """Keys of a curve, with handles shortened the way Blender does when it plays them."""
    points = []

    for point in curve.keyframe_points:
        # Two keys can't share the same time
        if not points or points[-1].co[0] != point.co[0]:
            points.append(point)

    keys = []

    for i, point in enumerate(points):
        x, y = point.co
        left_x, left_y = point.handle_left
        right_x, right_y = point.handle_right

        if i > 0:
            left_x, left_y = fit_handle(x, y, left_x, left_y, x - points[i - 1].co[0])

        if i + 1 < len(points):
            right_x, right_y = fit_handle(x, y, right_x, right_y, points[i + 1].co[0] - x)

        keys.append(Key(x, y, point.interpolation, left_x, left_y, right_x, right_y))

    return keys


def fit_handle(x, y, handle_x, handle_y, length):
    """A handle can't reach past the next key: Blender scales it down to fit."""
    reach = abs(handle_x - x)

    if reach <= length:
        return handle_x, handle_y

    factor = length / reach

    return x + (handle_x - x) * factor, y + (handle_y - y) * factor


def is_default(keys, default):
    """Whether these keys never leave the rest value."""
    for i, key in enumerate(keys):
        if key.value != default:
            return False

        if key.interpolation == 'BEZIER' and i + 1 < len(keys):
            if key.right_y != default or keys[i + 1].left_y != default:
                return False

    return True


class Exporter:
    def __init__(self, context, settings):
        self.context = context
        self.settings = settings
        self.lines = []
        self.warnings = []

        # OBJ indices start at 1 and count through the whole file
        self.vertex_offset = self.uv_offset = self.normal_offset = 1

        self.collect_objects()
        self.collect_names()

    def write(self, line):
        self.lines.append(line)

    def warn(self, message):
        if message not in self.warnings:
            self.warnings.append(message)

    # What to export

    def collect_objects(self):
        if self.settings.use_selection:
            objects = list(self.context.view_layer.objects.selected)
        else:
            objects = list(self.context.scene.objects)

        self.armatures = [ob for ob in objects if ob.type == 'ARMATURE']
        self.meshes = []

        for ob in objects:
            if ob.type not in GEOMETRY_TYPES:
                continue

            armature = find_armature(ob)
            self.meshes.append((ob, armature))

            # A mesh can't be loaded without the armature it names
            if armature and armature not in self.armatures:
                self.armatures.append(armature)

    def collect_names(self):
        self.armature_names = unique_names((ob, ob.data.name) for ob in self.armatures)
        self.mesh_names = unique_names((ob, ob.name) for ob, _ in self.meshes)

        # Actions refer to bones by name only, so a bone name maps to the same
        # name in every armature
        bones = {bone.name: None for ob in self.armatures for bone in ob.data.bones}
        self.animations = self.collect_animations() if self.settings.include_keyframes else []

        for _, _, curves in self.animations:
            bones.update(dict.fromkeys(curves))

        self.bone_names = unique_names((name, name) for name in bones)
        self.action_names = unique_names((key, name) for key, name, _ in self.animations)

    def collect_animations(self):
        """List (key, name, bone curves) of every action that moves bones.

        Since Blender 4.4 an action holds one set of curves per slot. Slots that
        move different bones play together, so they go in the same animation.
        Slots that move the same bones can't, so they get an animation each.
        """
        used_slots = {
            (ob.animation_data.action, ob.animation_data.action_slot_handle)
            for ob in self.armatures if ob.animation_data and ob.animation_data.action
        }
        animations = []

        for action in bpy.data.actions:
            found = []

            # The slots of the exported armatures keep the plain action name
            for bag in sorted(action_channelbags(action), key=lambda bag: (action, bag.slot_handle) not in used_slots):
                curves = bone_curves(bag)

                if not curves:
                    continue

                if found and not any(curves.keys() & other.keys() for _, _, other in found):
                    found[0][2].update(curves)
                elif found:
                    found.append(((action, bag.slot_handle), '%s_%s' % (action.name, bag.slot.name_display), curves))
                else:
                    found.append(((action, bag.slot_handle), action.name, curves))

            animations += found

        return animations

    # Writing

    def export(self):
        self.write('# Blender v%s Blockbuster OBJ File: %r' % (
            bpy.app.version_string, os.path.basename(bpy.data.filepath)))
        self.write('# www.blender.org')

        if self.settings.include_geometry:
            self.depsgraph = self.context.evaluated_depsgraph_get()

            for ob in self.armatures:
                self.write_armature(ob)

            for ob, armature in self.meshes:
                self.write_mesh(ob, armature)

        if self.settings.include_keyframes:
            self.write('# Animation data')

            for key, _, curves in self.animations:
                self.write_animation(self.action_names[key], curves)

        return '\n'.join(self.lines) + '\n'

    def write_armature(self, ob):
        self.write('# Armature data')
        self.write('arm_name %s' % self.armature_names[ob])

        animation_data = ob.animation_data

        if animation_data and animation_data.action:
            name = self.action_names.get((animation_data.action, animation_data.action_slot_handle))

            if name:
                self.write('arm_action %s' % name)

        matrix = self.settings.global_matrix @ ob.matrix_world

        for bone in ob.data.bones:
            parent = self.bone_names[bone.parent.name] if bone.parent else ''
            tail = matrix @ bone.tail_local
            values = ' '.join(str(value) for row in matrix @ bone.matrix_local for value in row)

            self.write('arm_bone %s %s %f %f %f %s' % (self.bone_names[bone.name], parent, *tail, values))

    def write_mesh(self, ob, armature):
        mesh = ob.to_mesh(preserve_all_data_layers=True, depsgraph=self.depsgraph)

        try:
            if mesh:
                mesh.calc_loop_triangles()

                if len(mesh.loop_triangles):
                    self.write('# Mesh data')
                    self.write('o %s' % self.mesh_names[ob])

                    if armature:
                        self.write('o_arm %s' % self.armature_names[armature])

                    self.write_mesh_data(ob, mesh, self.settings.global_matrix @ ob.matrix_world, armature)
        finally:
            ob.to_mesh_clear()

    def write_mesh_data(self, ob, mesh, matrix, armature):
        transform = np.array(matrix)
        linear = transform[:3, :3]

        # Vertices and their weights
        positions = read(mesh.vertices, 'co', 3) @ linear.T + transform[:3, 3]

        for position, vertex in zip(positions.tolist(), mesh.vertices):
            self.write('v %.6f %.6f %.6f' % tuple(position))

            # Both mods look weights up in the mesh's armature, so without one they fail
            if armature:
                for name, weight in self.vertex_weights(ob, vertex):
                    self.write('vw %s %.6f' % (name, weight))

        # Triangles, sorted by material so people can control the drawing order
        triangles = mesh.loop_triangles
        corners = read(triangles, 'loops', 3, np.int32)
        order = np.lexsort((read(triangles, 'use_smooth', 1, bool).ravel(),
                            read(triangles, 'material_index', 1, np.int32).ravel()))
        corners = corners[order]

        # A mirrored object turns its faces inside out
        if np.linalg.det(linear) < 0:
            corners = corners[:, ::-1]

        used = corners.ravel()
        vertices = read(mesh.loops, 'vertex_index', 1, np.int32).ravel()[used]

        # Texture coordinates
        layer = mesh.uv_layers.active
        uvs = read(layer.uv, 'vector', 2)[used] if layer else np.zeros((len(used), 2))
        uvs, uv_indices = unique_rows(uvs, 6)

        for uv in uvs.tolist():
            self.write('vt %.6f %.6f' % tuple(uv))

        # Normals
        normals = read(mesh.corner_normals, 'vector', 3)[used] @ np.linalg.pinv(linear)
        lengths = np.linalg.norm(normals, axis=1, keepdims=True)
        normals = normals / np.where(lengths > 0, lengths, 1)
        normals, normal_indices = unique_rows(normals, 4)

        for normal in normals.tolist():
            self.write('vn %.4f %.4f %.4f' % tuple(normal))

        # Faces
        indices = np.stack((
            vertices + self.vertex_offset,
            uv_indices + self.uv_offset,
            normal_indices + self.normal_offset,
        ), axis=1).reshape(-1, 9)

        for face in indices.tolist():
            self.write('f %d/%d/%d %d/%d/%d %d/%d/%d' % tuple(face))

        self.vertex_offset += len(positions)
        self.uv_offset += len(uvs)
        self.normal_offset += len(normals)

    def vertex_weights(self, ob, vertex):
        """List (exported bone name, weight) of a vertex."""
        groups = ob.vertex_groups
        weights = []

        for item in vertex.groups:
            if item.group < len(groups):
                name = groups[item.group].name
                weights.append((self.bone_names.get(name) or name_compat(name), item.weight))

        return weights

    def write_animation(self, name, curves):
        self.write('an %s' % name)

        for bone, group in curves.items():
            self.write('ao %s' % self.bone_names[bone])

            for path, index, keys in self.bone_channels(group):
                self.write('ag %s %d' % (path, index))

                for key in keys:
                    self.write_key(key)

    def bone_channels(self, curves):
        """List (channel name, axis, keys) of the curves the mods can play."""
        channels = []

        for prop, curve in curves:
            if prop not in CHANNELS:
                continue

            path, default = CHANNELS[prop]
            keys = curve_keys(curve)

            if not is_default(keys, default):
                channels.append((path, curve.array_index, keys))

        return channels

    def write_key(self, key):
        render = self.context.scene.render
        ticks = TICKS_PER_SECOND * render.fps_base / render.fps
        time = key.frame * ticks

        self.write('kf %s %f %s %f %f %f %f' % (
            int(time) if self.settings.whole_ticks else '%f' % time, key.value, key.interpolation,
            key.left_x * ticks, key.left_y, key.right_x * ticks, key.right_y))


def read(collection, attribute, width, dtype=np.float32):
    """Read an attribute of a whole collection as rows of numbers."""
    data = np.empty(len(collection) * width, dtype)
    collection.foreach_get(attribute, data)

    return data.reshape(-1, width)


def unique_rows(rows, decimals):
    """Drop repeated rows. Returns the rows left and where each original row went."""
    # Adding zero turns -0.0 into 0.0
    rows, indices = np.unique(np.round(rows.astype(np.float64), decimals) + 0.0, axis=0, return_inverse=True)

    return rows, indices.ravel()


def save(context, filepath, settings):
    """Export to the given file and return the list of warnings for the user."""
    # Changes made in edit mode only reach the object when leaving it
    active = context.view_layer.objects.active
    mode = active.mode if active else 'OBJECT'

    if mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')

    try:
        exporter = Exporter(context, settings)
        text = exporter.export()
    finally:
        if mode != 'OBJECT':
            bpy.ops.object.mode_set(mode=mode)

    # Written in one go, so a failed export never leaves half a file
    with open(filepath, 'w', encoding='utf-8', newline='\n') as file:
        file.write(text)

    return exporter.warnings
