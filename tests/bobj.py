"""Reads and plays .bobj files the way the Minecraft mods do.

This follows BOBJLoader, BOBJChannel, BOBJKeyframe and BOBJBone of the S&B and
BBS mods, so the tests see what players would see.
"""

import re

import numpy as np


class Model:
    def __init__(self, path):
        self.vertices, self.weights, self.uvs, self.normals = [], [], [], []
        self.meshes, self.armatures, self.actions = {}, {}, {}

        with open(path, encoding='utf-8') as file:
            for line in file.read().split('\n'):
                # Java's split("\\s"): every space counts, empty ends are dropped
                tokens = re.split(r'[ \t\r\f\v]', line)

                while len(tokens) > 1 and not tokens[-1]:
                    tokens.pop()

                read = getattr(self, 'read_' + tokens[0], None)

                if read:
                    read(*tokens[1:])
                elif tokens[0] and tokens[0] not in ('#', 'arm_action'):
                    raise ValueError('Unknown line: %r' % line)

    def read_o(self, name):
        assert name not in self.meshes, 'mesh %s is there twice' % name
        self.mesh = self.meshes[name] = {'faces': [], 'armature': None}

    def read_o_arm(self, name):
        self.mesh['armature'] = name

    def read_v(self, x, y, z):
        self.vertices.append((float(x), float(y), float(z)))
        self.weights.append([])

    def read_vw(self, bone, weight):
        self.weights[-1].append((bone, float(weight)))

    def read_vt(self, u, v):
        self.uvs.append((float(u), float(v)))

    def read_vn(self, x, y, z):
        self.normals.append((float(x), float(y), float(z)))

    def read_f(self, *corners):
        assert len(corners) == 3
        self.mesh['faces'].append([[int(index) - 1 for index in corner.split('/')] for corner in corners])

    def read_arm_name(self, name):
        assert name not in self.armatures, 'armature %s is there twice' % name
        self.armature = self.armatures[name] = {}

    def read_arm_bone(self, name, parent, x, y, z, *matrix):
        assert len(matrix) == 16 and name not in self.armature
        assert not parent or parent in self.armature, 'parents come first'
        self.armature[name] = (parent, np.array(matrix, float).reshape(4, 4))

    def read_an(self, name):
        assert name not in self.actions, 'action %s is there twice' % name
        self.action = self.actions[name] = {}

    def read_ao(self, bone):
        self.group = self.action[bone] = {}

    def read_ag(self, path, index):
        self.channel = self.group[path, int(index)] = []

    def read_kf(self, time, value, interpolation, *handles):
        self.channel.append((float(time), float(value), interpolation, *map(float, handles)))

    # Playing

    def duration(self, action):
        return max(keys[-1][0] for group in self.actions[action].values() for keys in group.values())

    def pose(self, armature, action, tick, scale_first=False):
        """Pose matrix of every bone. S&B scales before it rotates, BBS after."""
        bones, result = self.armatures[armature], {}

        for name, (parent, rest) in bones.items():
            group = self.actions[action].get(name, {})
            location, rotation, scale = (
                [sample(group[path, i], tick) if (path, i) in group else default for i in range(3)]
                for path, default in (('location', 0), ('rotation', 0), ('scale', 1))
            )
            t, s = np.eye(4), np.diag((*scale, 1))
            t[:3, 3] = location
            r = rotate(2, rotation[2]) @ rotate(1, rotation[1]) @ rotate(0, rotation[0])
            local = t @ s @ r if scale_first else t @ r @ s

            if parent:
                result[name] = result[parent] @ np.linalg.inv(bones[parent][1]) @ rest @ local
            else:
                result[name] = rest @ local

        return result

    def skin(self, mesh, action, tick):
        """{vertex index: position} of a mesh at the given time."""
        armature = self.meshes[mesh]['armature']
        pose = self.pose(armature, action, tick)
        skin = {name: pose[name] @ np.linalg.inv(self.armatures[armature][name][1]) for name in pose}
        result = {}

        for index in sorted({corner[0] for face in self.meshes[mesh]['faces'] for corner in face}):
            position = np.array((*self.vertices[index], 1))

            # Tiny weights are dropped, the rest add up to 1, and only four are used
            weights = [item for item in self.weights[index] if item[1] >= 0.01]
            total = sum(weight for _, weight in weights)
            weights = [(bone, weight / total) for bone, weight in weights][:4]

            if weights:
                position = sum(weight * (skin[bone] @ position) for bone, weight in weights if bone in skin)

            result[index] = position[:3]

        return result


def rotate(axis, angle):
    matrix = np.eye(4)
    a, b = [(1, 2), (2, 0), (0, 1)][axis]
    matrix[a, a] = matrix[b, b] = np.cos(angle)
    matrix[b, a] = np.sin(angle)
    matrix[a, b] = -matrix[b, a]

    return matrix


def sample(keys, tick):
    if tick < keys[0][0]:
        return keys[0][1]

    for key, following in zip(keys, keys[1:]):
        if following[0] > tick:
            return interpolate(key, following, (tick - key[0]) / (following[0] - key[0]))

    return keys[-1][1]


def interpolate(key, following, x):
    time, value, interpolation, _, _, right_x, right_y = key

    if interpolation == 'CONSTANT':
        return value

    if interpolation != 'BEZIER':
        return value + (following[1] - value) * x

    width = following[0] - time
    x1 = min(max((right_x - time) / width, 0), 1)
    x2 = min(max((following[3] - time) / width, 0), 1)
    low, high = 0, 1

    for _ in range(40):
        t = (low + high) / 2
        low, high = (t, high) if bezier(0, x1, x2, 1, t) < x else (low, t)

    return bezier(value, right_y, following[4], following[1], t)


def bezier(a, b, c, d, t):
    return a * (1 - t) ** 3 + 3 * b * t * (1 - t) ** 2 + 3 * c * t * t * (1 - t) + d * t ** 3
