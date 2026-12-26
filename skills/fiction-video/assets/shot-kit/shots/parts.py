"""几个镜头都用得到的小工具：网格、材质、灯、相机。单位是米，和真实尺寸一致，景深才算得对。"""
import math

import bpy
from mathutils import Vector


def add(name, data=None, parent=None, at=(0, 0, 0)):
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    obj.parent, obj.location = parent, at
    return obj


def solid(name, verts, faces, material, parent=None, bevel=0.0, smooth_below=40):
    """顶点加面变成物体。bevel 给棱角一点圆：真东西没有刀切一样的边，高光全靠它。"""
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    mesh.validate()
    mesh.shade_smooth()
    mesh.set_sharp_from_angle(angle=math.radians(smooth_below))
    mesh.materials.append(material)
    obj = add(name, mesh, parent)
    if bevel:
        mod = obj.modifiers.new("bevel", "BEVEL")
        mod.width, mod.segments, mod.limit_method = bevel, 3, "ANGLE"
        mod.harden_normals = True
    return obj


def slab(name, outline, front, back, material, parent=None, bevel=0.0):
    """XZ 平面上的轮廓（从正面看逆时针）沿 Y 拉出厚度。front 是靠镜头那一面的 y。"""
    n = len(outline)
    verts = [(x, front, z) for x, z in outline] + [(x, back, z) for x, z in outline]
    faces = [tuple(range(n)), tuple(range(2 * n - 1, n - 1, -1))]
    faces += [(i, n + i, n + (i + 1) % n, (i + 1) % n) for i in range(n)]
    return solid(name, verts, faces, material, parent, bevel)


def band(name, outer, inner, front, back, material, parent=None, bevel=0.0):
    """两圈点数相同的轮廓之间的框，做门框、镶线、刻度圈。"""
    n = len(outer)
    loops = [(outer, front), (inner, front), (inner, back), (outer, back)]
    verts = [(x, y, z) for loop, y in loops for x, z in loop]
    faces = [(a * n + i, a * n + (i + 1) % n, b * n + (i + 1) % n, b * n + i)
             for a, b in ((0, 1), (1, 2), (2, 3), (3, 0)) for i in range(n)]
    return solid(name, verts, faces, material, parent, bevel)


def turned(name, profile, material, parent=None, steps=128):
    """车床件：[(半径, y), …] 绕 Y 轴转一圈，做表圈、表盘、玻璃、铜套。"""
    verts = [(r * math.sin(t), y, r * math.cos(t)) for r, y in profile
             for t in (math.tau * i / steps for i in range(steps))]
    faces = [(k * steps + i, k * steps + (i + 1) % steps, (k + 1) * steps + (i + 1) % steps, (k + 1) * steps + i)
             for k in range(len(profile) - 1) for i in range(steps)]
    return solid(name, verts, faces, material, parent, smooth_below=30)


class Shader:
    """少打几行字的节点搭建器。put 建节点，join 连线，最后都汇到 Principled。"""

    def __init__(self, name, **inputs):
        self.material = bpy.data.materials.new(name)
        self.tree = self.material.node_tree
        self.bsdf = self.tree.nodes["Principled BSDF"]
        self.set(self.bsdf, **inputs)

    @staticmethod
    def set(node, **inputs):
        for key, value in inputs.items():
            socket = node.inputs[key.replace("_", " ")]
            if hasattr(value, "links"):
                socket.id_data.links.new(value, socket)
            else:
                socket.default_value = (*value, 1) if isinstance(value, tuple) and len(value) == 3 and len(socket.default_value) == 4 else value

    def put(self, kind, props=None, **inputs):
        node = self.tree.nodes.new("ShaderNode" + kind)
        for key, value in (props or {}).items():
            setattr(node, key, value)
        self.set(node, **inputs)
        return node

    def coords(self, stretch=(1, 1, 1)):
        """物体自身坐标：东西移动或转动时，木纹和污渍跟着走，不会在表面上滑。"""
        return self.put("Mapping", Vector=self.put("TexCoord").outputs["Object"], Scale=stretch).outputs[0]

    def noise(self, vector, scale, detail=6.0, rough=0.55, distort=0.0):
        return self.put("TexNoise", Vector=vector, Scale=scale, Detail=detail, Roughness=rough, Distortion=distort).outputs["Fac"]

    def ramp(self, value, *stops):
        node = self.put("ValToRGB", Fac=value)
        points = node.color_ramp.elements
        while len(points) < len(stops):
            points.new(1.0)
        for point, (position, color) in zip(points, stops):
            point.position = position
            point.color = (*color, 1) if isinstance(color, tuple) else (color, color, color, 1)
        return node.outputs["Color"]

    def mix(self, amount, a, b, blend="MIX"):
        node = self.put("Mix", dict(data_type="RGBA", blend_type=blend))
        self.tree.links.new(amount, node.inputs[0]) if hasattr(amount, "links") else setattr(node.inputs[0], "default_value", amount)
        for socket, value in ((node.inputs[6], a), (node.inputs[7], b)):
            if hasattr(value, "links"):
                self.tree.links.new(value, socket)
            else:
                socket.default_value = (*value, 1)
        return node.outputs[2]

    def bump(self, height, distance, strength=1.0, under=None):
        node = self.put("Bump", Height=height, Distance=distance, Strength=strength)
        if under is not None:
            self.set(node, Normal=under)
        return node.outputs[0]

    def finish(self, **inputs):
        self.set(self.bsdf, **inputs)
        return self.material


def softbox(name, at, look, size, watts, color, seen=True):
    """面光。seen=False 时金属里照不出它的方框。"""
    lamp = bpy.data.lights.new(name, "AREA")
    lamp.shape, lamp.energy, lamp.color = "RECTANGLE", watts, color
    lamp.size, lamp.size_y = size
    obj = add(name, lamp, at=at)
    obj.rotation_euler = (Vector(look) - Vector(at)).to_track_quat("-Z", "Y").to_euler()
    obj.visible_glossy = seen
    obj.visible_camera = False
    return lamp


def ambient(scene, low, high, strength):
    """上下渐变的环境光。纯色环境会让金属发灰，有明暗过渡才像在屋里。"""
    world = scene.world = bpy.data.worlds.new("room")
    tree = world.node_tree
    axis = tree.nodes.new("ShaderNodeSeparateXYZ")
    span = tree.nodes.new("ShaderNodeMapRange")
    ramp = tree.nodes.new("ShaderNodeValToRGB")
    span.inputs["From Min"].default_value = -1
    tree.links.new(tree.nodes.new("ShaderNodeTexCoord").outputs["Generated"], axis.inputs[0])
    tree.links.new(axis.outputs["Z"], span.inputs["Value"])
    tree.links.new(span.outputs[0], ramp.inputs[0])
    ramp.color_ramp.elements[0].color, ramp.color_ramp.elements[1].color = (*low, 1), (*high, 1)
    sky = tree.nodes["Background"]
    tree.links.new(ramp.outputs[0], sky.inputs["Color"])
    sky.inputs["Strength"].default_value = strength


def camera(scene, at, look, lens, fstop, focus):
    data = bpy.data.cameras.new("camera")
    data.lens, data.sensor_width, data.clip_start = lens, 36, 0.005
    data.dof.use_dof, data.dof.aperture_fstop, data.dof.aperture_blades = True, fstop, 9
    data.dof.focus_distance = (Vector(focus) - Vector(at)).length
    obj = scene.camera = add("camera", data, at=at)
    obj.rotation_euler = (Vector(look) - Vector(at)).to_track_quat("-Z", "Y").to_euler()
    return obj


def ease(x):
    """0→1 的缓起缓停，超出范围就停在两端。动作全由帧号算，任何一帧都能单独重画。"""
    x = min(max(x, 0.0), 1.0)
    return x * x * x * (x * (6 * x - 15) + 10)
