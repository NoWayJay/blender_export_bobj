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

import math
import os
import re
from collections import namedtuple
from contextlib import contextmanager
from dataclasses import dataclass, field

import bpy
import numpy as np
from mathutils import Euler, Matrix, Quaternion

# Minecraft runs at 20 ticks per second, and keyframe times are in ticks
TICKS_PER_SECOND = 20

GEOMETRY_TYPES = {'MESH', 'CURVE', 'SURFACE', 'FONT', 'META'}

BONE_PATH = re.compile(r'^pose\.bones\["((?:[^"\\]|\\.)*)"\]')
BONE_CURVE = re.compile(BONE_PATH.pattern + r'\.(\w+)$')

PROPERTY_PATH = re.compile(r'^(?:(.*)\.)?(\w+)$|^(.*)\["((?:[^"\\]|\\.)*)"\]$')

# How far a simplified curve may be from the real one, in units and radians
TOLERANCE = 0.0001

# Motion that the mods can't play from its keys is recorded at least this often.
# Minecraft draws more often than it ticks, so a fast turn needs steps between ticks
SAMPLES_PER_SECOND = 60

# Both mods use up to four bones per vertex, and ignore weights below this one
MAX_WEIGHTS = 4
MIN_WEIGHT = 0.01

# How long before a sudden jump its last value is repeated, in frames
STEP = 0.001

# F-Curve property -> channel name in the file and its value at rest
CHANNELS = {
    'location': ('location', 0.0),
    'rotation_euler': ('rotation', 0.0),
    'scale': ('scale', 1.0),
}

OBJECT_CURVES = {'location', 'rotation_euler', 'rotation_quaternion', 'rotation_axis_angle', 'scale'}
ROTATIONS = {'rotation_euler', 'rotation_quaternion', 'rotation_axis_angle'}


@dataclass
class Settings:
    use_selection: bool = False
    include_geometry: bool = True
    include_keyframes: bool = True
    actions: str = 'MATCHING'
    apply_modifiers: bool = True
    join_meshes: bool = True
    start_at_zero: bool = True
    bake_animation: bool = False
    whole_ticks: bool = False
    global_matrix: Matrix = field(default_factory=Matrix)


# Times are in Blender frames until they are written
Key = namedtuple('Key', 'frame value interpolation left_x left_y right_x right_y')

# The curves of one action slot. The armature is the one they are made for, if known
Part = namedtuple('Part', 'armature bag curves bones')
Animation = namedtuple('Animation', 'action slots name parts')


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


def name_list(names, limit=5):
    names = list(names)
    more = ' and %d more' % (len(names) - limit) if len(names) > limit else ''

    return ', '.join(names[:limit]) + more


def find_armature(ob):
    """The armature that moves an object, and the bone if it follows only that one."""
    for modifier in ob.modifiers:
        if modifier.type == 'ARMATURE' and modifier.object and modifier.show_viewport:
            return modifier.object, None

    while ob.parent:
        if ob.parent.type == 'ARMATURE':
            follows_bone = ob.parent_type == 'BONE' and ob.parent_bone in ob.parent.data.bones

            return ob.parent, ob.parent_bone if follows_bone else None

        ob = ob.parent

    return None, None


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
    values = [key.value for key in keys]

    for key, following in zip(keys, keys[1:]):
        if key.interpolation == 'BEZIER':
            values += (key.right_y, following.left_y)

    return all(abs(value - default) < TOLERANCE / 10 for value in values)


def is_playable(curve):
    """Whether the mods can play a curve from its keys alone."""
    return (
        len(curve.keyframe_points) > 0
        and all(modifier.mute for modifier in curve.modifiers)
        and all(point.interpolation in {'CONSTANT', 'LINEAR', 'BEZIER'} for point in curve.keyframe_points[:-1])
    )


def sample_frames(curves, start, end, render):
    """Regular steps in a range, whole frames included, plus the exact times where the curves have keys."""
    steps = math.ceil(SAMPLES_PER_SECOND * render.fps_base / render.fps)
    frames = {start, end, *(i / steps for i in range(math.ceil(start * steps), math.floor(end * steps) + 1))}

    for curve in curves:
        points = curve.keyframe_points

        for i, point in enumerate(points):
            frames.add(point.co[0])

            if i > 0 and points[i - 1].interpolation == 'CONSTANT':
                frames.add(point.co[0] - STEP)

    return sorted(frame for frame in frames if start <= frame <= end)


def curves_range(curves):
    ranges = [curve.range() for curve in curves if not curve.is_empty]

    return min(start for start, _ in ranges), max(end for _, end in ranges)


def linear_keys(frames, values):
    """Keys that follow the given samples, without the ones a straight line makes useless."""
    frames, values = np.array(frames, float), np.array(values, float)
    keep = {0, len(frames) - 1}
    pending = [(0, len(frames) - 1)]

    while pending:
        first, last = pending.pop()

        if last - first < 2:
            continue

        line = np.interp(frames[first:last + 1], frames[[first, last]], values[[first, last]])
        distance = np.abs(values[first:last + 1] - line)
        farthest = int(distance.argmax())

        if distance[farthest] > TOLERANCE:
            keep.add(first + farthest)
            pending += (first, first + farthest), (first + farthest, last)

    return [Key(frames[i], values[i], 'LINEAR', frames[i], values[i], frames[i], values[i]) for i in sorted(keep)]


def rotation_property(pose_bone, curves):
    """The rotation property that a bone uses. Blender ignores curves of the others."""
    if pose_bone:
        mode = pose_bone.rotation_mode
    else:
        properties = {prop for prop, _ in curves}
        mode = next((mode for mode, prop in (
            ('XYZ', 'rotation_euler'),
            ('QUATERNION', 'rotation_quaternion'),
            ('AXIS_ANGLE', 'rotation_axis_angle'),
        ) if prop in properties), 'XYZ')

    return mode, {
        'QUATERNION': 'rotation_quaternion',
        'AXIS_ANGLE': 'rotation_axis_angle',
    }.get(mode, 'rotation_euler')


def rotation_matrix(mode, values):
    if mode == 'QUATERNION':
        return Quaternion(values).normalized().to_matrix()

    if mode == 'AXIS_ANGLE':
        return Quaternion(values[1:], values[0]).to_matrix()

    return Euler(values, mode).to_matrix()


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

        # Shapes that only decorate the bones of a rig aren't part of the model
        shapes = {bone.custom_shape for ob in self.context.scene.objects if ob.type == 'ARMATURE'
                  for bone in ob.pose.bones}
        hidden = []

        self.armatures = []
        self.meshes = []

        for ob in objects:
            visible = ob.visible_get()

            if ob.type == 'ARMATURE' and (visible or not self.settings.include_geometry):
                self.armatures.append(ob)
            elif ob.type in GEOMETRY_TYPES and ob not in shapes:
                if visible:
                    self.meshes.append((ob, *find_armature(ob)))
                else:
                    hidden.append(ob.name)

        # A mesh can't be loaded without the armature it names
        for _, armature, _ in self.meshes:
            if armature and armature not in self.armatures:
                self.armatures.append(armature)

        if self.settings.include_geometry:
            self.check_objects(hidden)

        # Meshes that get joined have to be next to each other
        if self.settings.join_meshes:
            self.meshes.sort(key=lambda item: self.armatures.index(item[1]) if item[1] else len(self.armatures))

    def check_objects(self, hidden):
        """Warn about what the mods will show in another way, or not at all."""
        if hidden:
            self.warn('Hidden objects were left out: %s' % name_list(hidden))

        if not self.meshes:
            self.warn('There is no mesh to export')

        free = [ob.name for ob, armature, _ in self.meshes if not armature]

        if free:
            self.warn('These meshes have no armature, and BBS won\'t show them: %s' % name_list(free))

        if len(self.armatures) > 1:
            self.warn('BBS loads only one armature per file, and this one has %d: %s. Try Selection Only' % (
                len(self.armatures), name_list(ob.name for ob in self.armatures)))

        volume = [ob.name for ob, _, _ in self.meshes for modifier in ob.modifiers
                  if modifier.type == 'ARMATURE' and modifier.show_viewport and modifier.use_deform_preserve_volume]

        if volume:
            self.warn('Preserve Volume doesn\'t exist in Minecraft, so these bend differently: %s' % name_list(volume))

    def collect_names(self):
        self.armature_names = unique_names((ob, ob.data.name) for ob in self.armatures)
        self.mesh_names = unique_names((ob, ob.name) for ob, _, _ in self.meshes)

        # Actions refer to bones by name only, so a bone name maps to the same
        # name in every armature
        bones = {bone.name: None for ob in self.armatures for bone in ob.data.bones}
        self.animations = self.collect_animations() if self.settings.include_keyframes else []

        for animation in self.animations:
            for part in animation.parts:
                bones.update(dict.fromkeys(part.curves))

        self.bone_names = unique_names((name, name) for name in bones)
        names = unique_names((i, animation.name) for i, animation in enumerate(self.animations))
        self.animations = [animation._replace(name=names[i]) for i, animation in enumerate(self.animations)]

    def collect_animations(self):
        """List every action that moves bones.

        Since Blender 4.4 an action holds one set of curves per slot. Slots that
        move different bones play together, so they go in the same animation.
        Slots that move the same bones can't, so they get an animation each.
        """
        self.users = self.collect_users()
        animations = []

        for action in bpy.data.actions:
            found = []

            # The slots of the exported armatures keep the plain action name
            for bag in sorted(action_channelbags(action), key=lambda bag: (action, bag.slot_handle) not in self.users):
                part = self.animation_part(action, bag)

                if not part:
                    continue

                if found and not any(part.bones & other.bones for animation in found for other in animation.parts):
                    found[0].slots.append(bag.slot_handle)
                    found[0].parts.append(part)
                else:
                    name = '%s_%s' % (action.name, bag.slot.name_display) if found else action.name
                    found.append(Animation(action, [bag.slot_handle], name, [part]))

            animations += found

        if not animations and bpy.data.actions:
            self.warn('No action fits the exported armatures, so there are no animations in the file')

        return animations

    def collect_users(self):
        """Which exported armature uses each action slot."""
        users = {}

        for ob in self.armatures:
            data = ob.animation_data

            if data:
                strips = [strip for track in data.nla_tracks for strip in track.strips]

                for user in (data, *strips):
                    if user.action:
                        users.setdefault((user.action, user.action_slot_handle), ob)

        return users

    def animation_part(self, action, bag):
        user = self.users.get((action, bag.slot_handle))

        if user and any(curve.data_path in OBJECT_CURVES and not curve.mute for curve in bag.fcurves):
            self.warn('Action "%s" moves the whole object "%s", and only bones can move in the file. '
                      'Animate a root bone instead' % (action.name, user.name))

        if self.settings.actions == 'ACTIVE' and not user:
            return None

        curves = bone_curves(bag)
        bones = set(curves)

        if self.settings.bake_animation:
            # Custom properties can move bones too, through drivers
            bones |= {bpy.utils.unescape_identifier(match.group(1)) for match in (
                BONE_PATH.match(curve.data_path) for curve in bag.fcurves if not curve.mute) if match}

        if not bones:
            return None

        armature = user

        if not armature:
            # Nobody uses this action now, so it's for the armature that has its bones
            armature = max(self.armatures, key=lambda ob: len(bones & set(ob.data.bones.keys())), default=None)

            if armature and not bones & set(armature.data.bones.keys()):
                armature = None

        if not armature and self.settings.actions != 'ALL':
            return None

        if armature and self.settings.bake_animation:
            bones = set(armature.data.bones.keys())

        return Part(armature, bag, curves, bones)

    # Writing

    def export(self):
        self.write('# Blender v%s Blockbuster OBJ File: %r' % (
            bpy.app.version_string, os.path.basename(bpy.data.filepath)))
        self.write('# www.blender.org')

        if self.settings.include_geometry:
            self.write_geometry()

        if self.settings.include_keyframes:
            self.write('# Animation data')

            for animation in self.animations:
                self.write_animation(animation)

        return '\n'.join(self.lines) + '\n'

    def write_geometry(self):
        # In rest position, so modifiers and bone parents don't add the current pose
        poses = {ob.data: ob.data.pose_position for ob in self.armatures}

        try:
            for data in poses:
                data.pose_position = 'REST'

            self.context.view_layer.update()
            self.depsgraph = self.context.evaluated_depsgraph_get()
            self.joined = None

            for ob in self.armatures:
                self.write_armature(ob)

            for ob, armature, bone in self.meshes:
                self.write_mesh(ob, armature, bone)
        finally:
            for data, position in poses.items():
                data.pose_position = position

            self.context.view_layer.update()

    def write_armature(self, ob):
        self.write('# Armature data')
        self.write('arm_name %s' % self.armature_names[ob])

        animation_data = ob.animation_data

        if animation_data and animation_data.action:
            for animation in self.animations:
                if animation.action == animation_data.action and animation_data.action_slot_handle in animation.slots:
                    self.write('arm_action %s' % animation.name)

        matrix = self.settings.global_matrix @ ob.matrix_world

        for bone in ob.data.bones:
            parent = self.bone_names[bone.parent.name] if bone.parent else ''
            tail = matrix @ bone.tail_local
            values = ' '.join(str(value) for row in matrix @ bone.matrix_local for value in row)

            self.write('arm_bone %s %s %f %f %f %s' % (self.bone_names[bone.name], parent, *tail, values))

    def write_mesh(self, ob, armature, bone):
        source = ob.evaluated_get(self.depsgraph) if self.settings.apply_modifiers else ob
        mesh = source.to_mesh(preserve_all_data_layers=True, depsgraph=self.depsgraph)

        try:
            if mesh:
                mesh.calc_loop_triangles()

                if len(mesh.loop_triangles):
                    # BBS loads a single mesh, so the next ones go on where the first ended
                    if not self.settings.join_meshes or not armature or armature != self.joined:
                        self.write('# Mesh data')
                        self.write('o %s' % self.mesh_names[ob])

                        if armature:
                            self.write('o_arm %s' % self.armature_names[armature])

                    self.joined = armature
                    self.write_mesh_data(source, mesh, armature, bone)
        finally:
            source.to_mesh_clear()

    def write_mesh_data(self, ob, mesh, armature, bone):
        matrix = self.settings.global_matrix @ ob.matrix_world
        transform = np.array(matrix)
        linear = transform[:3, :3]

        # Vertices and their weights
        positions = read(mesh.vertices, 'co', 3) @ linear.T + transform[:3, 3]

        if bone:
            groups = {}
        else:
            deforming = {bone.name for bone in armature.data.bones if bone.use_deform} if armature else ()
            groups = {group.index: group.name for group in ob.vertex_groups if group.name in deforming}

        unweighted = 0

        for position, vertex in zip(positions.tolist(), mesh.vertices):
            self.write('v %.6f %.6f %.6f' % tuple(position))
            weights = [(bone, 1)] if bone else vertex_weights(vertex, groups)
            unweighted += not weights

            for name, weight in weights:
                self.write('vw %s %.6f' % (self.bone_names[name], weight))

        if armature and unweighted:
            self.warn('%d of %d vertices of "%s" have no weights, so no bone moves them' % (
                unweighted, len(positions), ob.name))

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

    def write_animation(self, animation):
        action = animation.action
        curves = [curve for part in animation.parts for curve in part.bag.fcurves if not curve.mute]
        start, end = action.frame_range if action.use_frame_range else curves_range(curves)
        offset = start if self.settings.start_at_zero else 0

        self.write('an %s' % animation.name)

        for part in animation.parts:
            if self.settings.bake_animation and part.armature:
                bones = self.bake(action, part, start, end)
            else:
                self.check_bake(part.armature)
                bones = {}

                for name, group in part.curves.items():
                    pose_bone = part.armature.pose.bones.get(name) if part.armature else None
                    bones[name] = self.bone_channels(pose_bone, group, start, end)

            for name, channels in bones.items():
                if channels:
                    self.write('ao %s' % self.bone_names[name])

                for path, index, keys in channels:
                    self.write('ag %s %d' % (path, index))

                    for key in keys:
                        self.write_key(key, offset)

    def bone_channels(self, pose_bone, curves, start, end):
        """List (channel name, axis, keys) of a bone, in the way the mods can play it."""
        mode, rotation = rotation_property(pose_bone, curves)
        rotations = {}
        channels = []

        if any(prop in ROTATIONS and prop != rotation for prop, _ in curves):
            self.warn('Some rotation keys of bone "%s" were left out, because its rotation mode is %s' % (
                pose_bone.name if pose_bone else '?', mode))

        for prop, curve in curves:
            if prop == rotation and mode != 'XYZ':
                rotations[curve.array_index] = curve
                continue

            if prop not in CHANNELS or prop in ROTATIONS and prop != rotation:
                continue

            # Blender ignores the location of a bone that is connected to its parent
            if prop == 'location' and pose_bone and pose_bone.bone.use_connect and pose_bone.parent:
                continue

            path, default = CHANNELS[prop]

            if is_playable(curve):
                keys = curve_keys(curve)
            else:
                frames = sample_frames([curve], start, end, self.context.scene.render)
                keys = linear_keys(frames, [curve.evaluate(frame) for frame in frames])

            if not is_default(keys, default):
                channels.append((path, curve.array_index, keys))

        if rotations:
            channels += self.converted_rotation(mode, rotations, start, end)

        return channels

    def converted_rotation(self, mode, curves, start, end):
        """The mods only know XYZ rotations, so the others are converted step by step."""
        values = {
            'QUATERNION': [1, 0, 0, 0],
            'AXIS_ANGLE': [0, 0, 1, 0],
        }.get(mode, [0, 0, 0])
        frames = sample_frames(curves.values(), start, end, self.context.scene.render)
        rotations = []

        for frame in frames:
            for index, curve in curves.items():
                values[index] = curve.evaluate(frame)

            # Staying close to the previous angles avoids sudden full turns
            rotations.append(rotation_matrix(mode, values).to_euler('XYZ', *rotations[-1:]))

        return sampled_channels('rotation', frames, rotations, 0)

    def check_bake(self, ob):
        """Warn when something other than keys moves the bones."""
        if not ob:
            return

        drivers = ob.animation_data.drivers if ob.animation_data else ()

        if (
            any(BONE_CURVE.match(driver.data_path) for driver in drivers)
            or any(not constraint.mute for bone in ob.pose.bones for constraint in bone.constraints)
            or any(bone.parent and (not bone.use_inherit_rotation or bone.inherit_scale != 'FULL')
                   or not bone.use_local_location for bone in ob.data.bones)
        ):
            self.warn('"%s" uses constraints, drivers or special bone settings. '
                      'Turn on Bake Animation to include their motion' % ob.name)

    def bake(self, action, part, start, end):
        """Play an action in Blender and record how every bone moves."""
        ob = part.armature
        curves = [curve for curve in part.bag.fcurves if not curve.mute]
        frames = sample_frames(curves, start, end, self.context.scene.render)
        locations, rotations, scales = ({bone.name: [] for bone in ob.pose.bones} for _ in range(3))

        with played_action(self.context.scene, ob, action, part.bag):
            for frame in frames:
                whole = math.floor(frame)
                self.context.scene.frame_set(whole, subframe=frame - whole)
                evaluated = ob.evaluated_get(self.context.evaluated_depsgraph_get())

                for bone in evaluated.pose.bones:
                    location, rotation, scale = local_matrix(bone).decompose()
                    previous = rotations[bone.name][-1:]

                    # A bone scaled down to nothing has no rotation
                    if previous and min(map(abs, scale)) < TOLERANCE:
                        rotation = previous[0]
                    else:
                        rotation = rotation.to_euler('XYZ', *previous)

                    locations[bone.name].append(location)
                    rotations[bone.name].append(rotation)
                    scales[bone.name].append(scale)

        return {
            name: [
                *sampled_channels('location', frames, locations[name], 0),
                *sampled_channels('rotation', frames, rotations[name], 0),
                *sampled_channels('scale', frames, scales[name], 1),
            ]
            for name in locations
        }

    def write_key(self, key, offset):
        render = self.context.scene.render
        ticks = TICKS_PER_SECOND * render.fps_base / render.fps
        time, left, right = ((frame - offset) * ticks for frame in (key.frame, key.left_x, key.right_x))

        self.write('kf %s %f %s %f %f %f %f' % (
            int(time) if self.settings.whole_ticks else '%f' % time,
            key.value, key.interpolation, left, key.left_y, right, key.right_y))


def vertex_weights(vertex, groups):
    """The strongest bones of a vertex as (name, weight), adding up to 1 like in Blender."""
    weights = [(groups[item.group], item.weight) for item in vertex.groups if item.group in groups and item.weight > 0]
    weights = sorted(weights, key=lambda item: -item[1])[:MAX_WEIGHTS]
    total = sum(weight for _, weight in weights)
    weights = [(name, weight) for name, weight in weights if weight / total >= MIN_WEIGHT]
    total = sum(weight for _, weight in weights)

    return [(name, weight / total) for name, weight in weights]


def sampled_channels(path, frames, samples, default):
    channels = []

    for index, values in enumerate(zip(*samples)):
        keys = linear_keys(frames, values)

        if not is_default(keys, default):
            channels.append((path, index, keys))

    return channels


def local_matrix(pose_bone):
    """How a bone moved from its rest position, seen from its parent, like the mods apply it."""
    rest = pose_bone.bone.matrix_local
    matrix = pose_bone.matrix

    if pose_bone.parent:
        rest = pose_bone.parent.bone.matrix_local.inverted_safe() @ rest
        matrix = pose_bone.parent.matrix.inverted_safe() @ matrix

    return rest.inverted_safe() @ matrix


@contextmanager
def played_action(scene, ob, action, bag):
    """Make an armature play only the given action, from its rest pose, and put everything back after."""
    created = not ob.animation_data
    data = ob.animation_data_create()
    position = ob.data.pose_position
    frame = scene.frame_current, scene.frame_subframe
    tweaking = data.use_tweak_mode

    if tweaking:
        data.use_tweak_mode = False

    settings = ('use_nla', 'action_influence', 'action_blend_type', 'action_extrapolation')
    before = [getattr(data, name) for name in settings]
    used = data.action, data.action_slot
    transforms = ('location', 'rotation_quaternion', 'rotation_axis_angle', 'rotation_euler', 'scale', 'rotation_mode')
    pose = [(bone, name, copy_value(getattr(bone, name))) for bone in ob.pose.bones for name in transforms]
    paths = {curve.data_path for curve in bag.fcurves if not curve.data_path.endswith(transforms)}
    others = [(path, value) for path in paths if (value := read_property(ob, path)) is not None]

    try:
        ob.data.pose_position = 'POSE'
        data.action = action
        data.action_slot = bag.slot

        for name, value in zip(settings, (False, 1, 'REPLACE', 'HOLD')):
            setattr(data, name, value)

        # Bones without keys would keep the pose of the last action
        for bone in ob.pose.bones:
            bone.matrix_basis = Matrix()

        yield
    finally:
        data.action = used[0]

        if used[0]:
            data.action_slot = used[1]

        for name, value in zip(settings, before):
            setattr(data, name, value)

        for path, value in others:
            write_property(ob, path, value)

        for bone, name, value in pose:
            setattr(bone, name, value)

        if tweaking:
            data.use_tweak_mode = True

        if created:
            ob.animation_data_clear()

        ob.data.pose_position = position
        scene.frame_set(frame[0], subframe=frame[1])


def copy_value(value):
    return tuple(value) if hasattr(value, '__len__') and not isinstance(value, str) else value


def read_property(ob, path):
    try:
        return copy_value(ob.path_resolve(path))
    except ValueError:
        # Curves can be left over from a bone or a property that is gone
        return None


def write_property(ob, path, value):
    owner, name, custom_owner, custom_name = PROPERTY_PATH.match(path).groups()

    if name:
        setattr(ob.path_resolve(owner) if owner else ob, name, value)
    else:
        owner = ob.path_resolve(custom_owner) if custom_owner else ob
        owner[bpy.utils.unescape_identifier(custom_name)] = value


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
