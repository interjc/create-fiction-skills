"""第 1 集 SH020：镊子夹着残缺铜牌翻面，台灯光落进凹槽，露出数字「07」。

整镜用代码做：没有手和脸，而数字、断口和焦痕的位置一点都不能跑。
动作分三段：夹稳 → 提起翻面 → 放回绒布停住；镜头从头到尾极缓地推近。
"""
import math
import random

from parts import Shader, add, ambient, band, camera, ease, slab, softbox, solid

ALPHA = False
MM = 0.001
THICK = 1.3 * MM
LIFT, FLIP, SETTLE = (0.5, 1.1), (0.8, 2.7), (2.5, 3.1)      # 秒：提起、翻面、放下的起止


def scorched_brass():
    """旧黄铜：凹槽里积灰，右上角带火燎的黑褐色。Y 是牌子的厚度方向，正面在 -Y。"""
    s = Shader("scorched brass", Metallic=1.0)
    where = s.coords()
    axes = s.put("SeparateXYZ", Vector=where).outputs
    grime = s.noise(where, 420, 9, 0.62)
    metal = s.ramp(grime, (0.36, (0.085, 0.043, 0.016)), (0.62, (0.47, 0.285, 0.098)))
    # 焦痕：离右上角越近越黑，边界用噪声打散
    away = s.put("VectorMath", dict(operation="DISTANCE"), Vector=where).outputs["Value"]
    away.node.inputs[1].default_value = (9.0 * MM, 0, 7.5 * MM)
    ragged = s.put("Math", dict(operation="ADD")).outputs[0]
    s.tree.links.new(away, ragged.node.inputs[0])
    s.tree.links.new(s.put("MapRange", Value=s.noise(where, 380, 6, 0.65), To_Min=-2.6 * MM, To_Max=2.6 * MM).outputs[0], ragged.node.inputs[1])
    burn = s.put("MapRange", Value=ragged, From_Min=3.0 * MM, From_Max=6.4 * MM, To_Min=1.0, To_Max=0.0).outputs[0]
    sunk = s.put("MapRange", Value=axes["Y"], From_Min=-THICK / 2 + 0.10 * MM, From_Max=-THICK / 2 + 0.30 * MM).outputs[0]
    inside = s.put("MapRange", Value=axes["Y"], From_Min=THICK / 2 - 0.30 * MM, From_Max=THICK / 2 - 0.20 * MM, To_Min=1.0, To_Max=0.0).outputs[0]
    dust = s.put("Math", dict(operation="MULTIPLY")).outputs[0]
    s.tree.links.new(sunk, dust.node.inputs[0])
    s.tree.links.new(inside, dust.node.inputs[1])
    color = s.mix(burn, s.mix(dust, metal, s.ramp(grime, (0.36, (0.007, 0.0045, 0.003)), (0.66, (0.052, 0.029, 0.011)))), (0.012, 0.008, 0.006))
    dull = s.mix(burn, s.mix(dust, s.ramp(grime, (0.32, 0.55), (0.66, 0.24)), (0.62, 0.62, 0.62)), (0.75, 0.75, 0.75))
    scratch = s.noise(s.coords((1, 1, 0.05)), 2600, 3)
    return s.finish(Base_Color=color, Roughness=dull, Metallic=s.mix(dust, (1.0, 1.0, 1.0), (0.12, 0.12, 0.12)),
                    Normal=s.bump(s.mix(0.35, grime, scratch), 0.05 * MM))


def tag(parent):
    """半截铜牌，右边是斜剪的毛糙断口。数字用布尔挖进去，凹槽里的影子是真的影子。"""
    rng = random.Random(7)
    top, bottom = (10.6, 7.2), (6.6, -7.2)
    cut = [(bottom[0] + (top[0] - bottom[0]) * i / 22 + rng.uniform(-0.28, 0.28), bottom[1] + 14.4 * i / 22) for i in range(23)]
    outline = [(-10.0, -6.4), (-9.2, -7.2), *cut, (-9.2, 7.2), (-10.0, 6.4)]
    body = slab("tag", [(x * MM, z * MM) for x, z in outline], -THICK / 2, THICK / 2, scorched_brass(), parent)
    ellipse = lambda a, b: [((-4.3 + a * math.cos(math.tau * i / 72)) * MM, b * math.sin(math.tau * i / 72) * MM) for i in range(72)]
    ink = Shader("cutter").material
    floor = -THICK / 2 + 0.45 * MM
    seven = [(0.6, 4.3), (0.6, 2.9), (4.15, 2.9), (1.7, -4.3), (3.3, -4.3), (5.9, 3.1), (5.9, 4.3)]
    for cutter in (band("0", ellipse(2.75, 4.3), ellipse(1.35, 2.9), -THICK, floor, ink, body),
                   slab("7", [(x * MM, z * MM) for x, z in seven], -THICK, floor, ink, body)):
        cutter.hide_render = True
        dent = body.modifiers.new(cutter.name, "BOOLEAN")
        dent.operation, dent.solver, dent.object = "DIFFERENCE", "EXACT", cutter
    edge = body.modifiers.new("edge", "BEVEL")
    edge.width, edge.segments, edge.limit_method = 0.09 * MM, 3, "ANGLE"
    edge.harden_normals = True
    return body


def tweezers(parent, grip):
    """两片渐宽的钢臂，尖端夹住牌子的两面，往 +X 方向伸出画外。"""
    steel = Shader("steel", Base_Color=(0.52, 0.54, 0.57), Metallic=1.0, Roughness=0.27, Anisotropic=0.5).material
    # (离尖端的距离, 离中线的高度, 半宽, 半厚)，单位毫米
    stations = [(0, 0.0, 0.55, 0.22), (3, 0.0, 0.75, 0.32), (9, 0.9, 1.2, 0.45), (22, 2.9, 2.3, 0.55), (60, 6.5, 4.2, 0.6), (120, 5.0, 4.6, 0.6)]
    for side in (1, -1):
        verts = []
        for x, height, wide, thick in stations:
            middle = side * (THICK / 2 / MM + thick + height)
            verts += [((grip + x) * MM, y * MM, (middle + z) * MM) for y, z in ((-wide, -thick), (wide, -thick), (wide, thick), (-wide, thick))]
        last = len(verts) - 4
        faces = [(3, 2, 1, 0), (last, last + 1, last + 2, last + 3)]
        faces += [(4 * k + i, 4 * k + (i + 1) % 4, 4 * k + 4 + (i + 1) % 4, 4 * k + 4 + i) for k in range(len(stations) - 1) for i in range(4)]
        solid("arm", verts, faces, steel, parent, bevel=0.10 * MM)


def felt():
    """微距下绒布是一根根乱纤维，光靠凹凸贴图会像塑料，所以真的铺一层细丝。"""
    import bpy
    s = Shader("felt", Roughness=1.0, Sheen_Weight=0.10, Sheen_Roughness=0.6, Sheen_Tint=(0.5, 0.7, 0.55))
    fuzz = s.noise(s.coords(), 2400, 4, 0.7)
    cloth = s.finish(Base_Color=s.ramp(fuzz, (0.3, (0.004, 0.018, 0.011)), (0.75, (0.016, 0.048, 0.030))), Normal=s.bump(fuzz, 0.15 * MM))
    slab("felt", [(-0.09, -0.002), (0.09, -0.002), (0.09, 0), (-0.09, 0)], -0.09, 0.09, cloth)
    rng = random.Random(3)
    lint = bpy.data.curves.new("lint", "CURVE")
    lint.dimensions, lint.bevel_depth, lint.bevel_resolution = "3D", 0.016 * MM, 0
    for _ in range(26000):
        x, y, heading = rng.uniform(-0.024, 0.024), rng.uniform(-0.034, 0.040), rng.uniform(0, math.tau)
        length, arch, bend = rng.uniform(1.2, 4.0) * MM, rng.uniform(0.05, 0.75) * MM, rng.uniform(-1.2, 1.2)
        line = lint.splines.new("POLY")
        line.points.add(5)
        for i, point in enumerate(line.points):
            t = i / 5
            turn = heading + bend * t
            point.co = (x + math.cos(turn) * length * t, y + math.sin(turn) * length * t, arch * math.sin(math.pi * t) - 0.02 * MM, 1)
    lint.materials.append(Shader("lint", Base_Color=(0.030, 0.092, 0.056), Roughness=0.85).material)
    add("lint", lint)


def stage(scene, shot):
    felt()
    # 翻面的轴就是镊子的方向，从右下角伸进来；牌子挂在轴上，翻完正好字正。
    heading = math.radians(-38)
    aim = add("tweezer direction")
    aim.rotation_euler.z = heading
    wrist = add("wrist", parent=aim)
    holder = add("tag holder", parent=wrist)
    holder.rotation_euler = (-math.pi / 2, 0, 0)      # 把竖着建的牌子放平，正面朝上
    body = tag(holder)
    body.rotation_euler.y = heading                   # 抵消轴的偏转
    tweezers(wrist, grip=5.4)

    softbox("bench lamp", (-0.10, 0.15, 0.17), (0, 0, 0), (0.035, 0.035), 0.80, (0.90, 0.95, 1.0))
    softbox("warm fill", (0.20, -0.16, 0.10), (0, 0, 0), (0.12, 0.12), 0.055, (1.0, 0.78, 0.55))
    ambient(scene, (0.02, 0.02, 0.02), (0.10, 0.12, 0.14), 0.22)
    lens = camera(scene, at=(0.0, -0.062, 0.150), look=(0.0, 0.0022, 0), lens=100, fstop=11, focus=(0, 0, 0.0008))
    start = lens.location.copy()

    def pose(f):
        t = f / shot.fps
        part = lambda span: ease((t - span[0]) / (span[1] - span[0]))
        # 翻面时最宽处要离开布面，否则断口会扎进绒布里
        height = 8.5 * MM * (part(LIFT) - part(SETTLE))
        aim.location.z = THICK / 2 + 0.25 * MM + height
        wrist.rotation_euler.x = math.pi * (1 - part(FLIP))
        # 停住以后手上还有一点点颤，完全不动会像定格
        calm = part(SETTLE)
        aim.rotation_euler.z = heading + math.radians(0.18) * math.sin(t * 5.3) * (1 - 0.7 * calm)
        closer = 1 - 0.17 * ease(t / (shot.frames / shot.fps) * 0.92)
        lens.location = start * closer
        lens.data.dof.focus_distance = lens.location.length - height * 0.9
    return pose
