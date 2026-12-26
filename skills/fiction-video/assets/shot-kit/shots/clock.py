"""老座钟：胡桃木壳、泛黄搪瓷表盘、两根蓝钢指针停在三点十分。外观以 visual/assets.md 为准。

宽约 25 厘米、高约 30 厘米。正面朝 -Y，原点在底座正下方。几个镜头共用这一个模型，
所以指针、罗马数字、镶线在每一镜里都一样，这正是用代码做它的理由。
"""
import math

from parts import Shader, add, band, slab, turned

DIAL_Z, DIAL_R = 0.176, 0.071
FACE_Y = -0.0585                      # 门板正面
HOUR, MINUTE = 3, 10


def arch(half, foot, spring, n=48):
    """拱顶门形轮廓：下面是直边，上面是半圆。正面看逆时针。"""
    top = [(half * math.cos(math.pi * i / n), spring + half * math.sin(math.pi * i / n)) for i in range(n + 1)]
    return [(-half, foot), (half, foot), *top]


def walnut(upright=True):
    """胡桃木。木纹顺着木料的长边走：立板竖着，底座横着。"""
    along = lambda across, length: (across, across * 0.7, length) if upright else (length, across * 0.7, across)
    s = Shader("walnut", Roughness=0.34, Coat_Weight=0.4, Coat_Roughness=0.10)
    warp = s.noise(s.coords(along(1, 0.5)), 9, 3)
    veins = s.noise(s.mix(0.06, s.coords(along(1, 0.06)), warp, "ADD"), 70, 9, 0.6, 1.4)
    pores = s.noise(s.coords(along(1, 0.03)), 900, 2)
    color = s.ramp(veins, (0.30, (0.016, 0.006, 0.003)), (0.47, (0.080, 0.029, 0.011)), (0.70, (0.235, 0.098, 0.038)))
    color = s.mix(s.ramp(pores, (0.36, 0.55), (0.46, 0.0)), color, (0.012, 0.005, 0.003))
    worn = s.noise(s.coords(), 26, 5)
    return s.finish(Base_Color=color, Roughness=s.ramp(worn, (0.35, 0.26), (0.70, 0.50)),
                    Normal=s.bump(s.mix(0.4, veins, pores), 0.00012))


def brass(name="brass", dull=0.0):
    s = Shader(name, Metallic=1.0)
    patina = s.noise(s.coords(), 60, 8, 0.65)
    color = s.ramp(patina, (0.38, (0.17, 0.095, 0.032)), (0.62, (0.60, 0.39, 0.145)))
    return s.finish(Base_Color=color, Roughness=s.ramp(patina, (0.35, 0.50 + dull), (0.65, 0.23 + dull)))


def enamel():
    """泛黄搪瓷：越靠边越黄，带几处受潮的淡斑和极细的裂纹。"""
    s = Shader("enamel", Roughness=0.2, Coat_Weight=0.7, Coat_Roughness=0.05)
    where = s.coords()
    radius = s.put("VectorMath", dict(operation="LENGTH"), Vector=where).outputs["Value"]
    blotch = s.noise(where, 38, 7, 0.6, 0.6)
    edge = s.put("MapRange", Value=radius, From_Min=0.028, From_Max=DIAL_R).outputs[0]
    base = s.mix(edge, (0.74, 0.66, 0.47), (0.58, 0.45, 0.25))
    base = s.mix(s.ramp(blotch, (0.50, 0.0), (0.78, 0.55)), base, (0.40, 0.26, 0.12))
    cells = s.put("TexVoronoi", dict(feature="DISTANCE_TO_EDGE"), Vector=s.mix(0.012, where, blotch, "ADD"), Scale=34)
    broken = s.ramp(s.noise(where, 21, 3), (0.50, 0.0), (0.62, 0.5))      # 裂纹只在几处，不满盘都是
    crack = s.mix(s.ramp(cells.outputs["Distance"], (0.0, 1.0), (0.008, 0.0)), (0.0, 0.0, 0.0), broken)
    return s.finish(Base_Color=s.mix(crack, base, (0.20, 0.13, 0.07)))


def ink():
    return Shader("ink", Base_Color=(0.012, 0.009, 0.008), Roughness=0.42).material


def blued_steel():
    return Shader("blued steel", Base_Color=(0.022, 0.058, 0.23), Metallic=1.0, Roughness=0.28).material


# —— 罗马数字：每一笔都是多边形，不依赖任何字体文件 ——
def stroke(x0, x1, w):
    """从底到顶的一笔，w 是笔宽，0 为底、1 为顶。"""
    return [(x0 - w / 2, 0), (x0 + w / 2, 0), (x1 + w / 2, 1), (x1 - w / 2, 1)]


def serif(x, z, w):
    return [(x - w / 2, z - 0.035), (x + w / 2, z - 0.035), (x + w / 2, z + 0.035), (x - w / 2, z + 0.035)]


GLYPHS = {"I": (0.30, [stroke(0.15, 0.15, 0.15), serif(0.15, 0.02, 0.30), serif(0.15, 0.98, 0.30)]),
          "V": (0.66, [stroke(0.35, 0.14, 0.16), stroke(0.35, 0.54, 0.06), serif(0.14, 0.98, 0.30), serif(0.54, 0.98, 0.22)]),
          "X": (0.68, [stroke(0.54, 0.14, 0.16), stroke(0.14, 0.54, 0.06), serif(0.14, 0.98, 0.28), serif(0.54, 0.98, 0.22),
                       serif(0.14, 0.02, 0.22), serif(0.54, 0.02, 0.28)])}
# 老钟表的四点写作 IIII，和对面的 VIII 分量相称。
HOURS = ["XII", "I", "II", "III", "IIII", "V", "VI", "VII", "VIII", "IX", "X", "XI"]


def dome(r):
    """表盘微微鼓起，边上低中间高 2.2 毫米。"""
    return -0.0022 * (1 - (r / DIAL_R) ** 2)


def marks(face, paint):
    height, radius = 0.0145, 0.0475
    for hour, text in enumerate(HOURS):
        holder = add(text, parent=face)
        holder.rotation_euler.y = math.tau * hour / 12
        x = -sum(GLYPHS[c][0] for c in text) / 2
        for i, char in enumerate(text):
            width, strokes = GLYPHS[char]
            for j, shape in enumerate(strokes):
                points = [((x + px) * height * 0.92, radius + pz * height) for px, pz in shape]
                lift = dome(radius + height / 2) - 0.00012 - 0.00002 * (i % 2) - 0.00001 * j
                slab(f"{text}{i}{j}", points, lift - 0.0001, lift + 0.0012, paint, holder)
            x += width
    for r0, r1 in ((0.0646, 0.0650), (0.0676, 0.0680)):
        ring = lambda r: [(r * math.cos(math.tau * i / 180), r * math.sin(math.tau * i / 180)) for i in range(180)]
        band("minute ring", ring(r1), ring(r0), dome(r0) - 0.0002, dome(r0) + 0.0008, paint, face)
    for minute in range(60):
        holder = add("tick", parent=face)
        holder.rotation_euler.y = math.tau * minute / 60
        half = 0.00075 if minute % 5 == 0 else 0.00022
        slab("tick", [(-half, 0.0648), (half, 0.0648), (half, 0.0678), (-half, 0.0678)],
             dome(0.066) - 0.0002, dome(0.066) + 0.0008, paint, holder)


def hand(name, half_widths, degrees, y, material, face):
    """half_widths 是 [(离轴心的距离, 半宽), …]，左右对称。degrees 从十二点起顺时针。"""
    right = [(w, r) for r, w in half_widths]
    outline = right + [(-w, r) for r, w in reversed(half_widths) if w > 0]
    holder = add(name, parent=face, at=(0, y, 0))
    holder.rotation_euler.y = math.radians(degrees)
    slab(name, outline, -0.0004, 0.0004, material, holder, bevel=0.00022)
    return holder


def build():
    """返回整座钟的根物体。"""
    root = add("mantel clock")
    wood, plank, metal, paint, steel = walnut(), walnut(upright=False), brass(), ink(), blued_steel()
    old_metal = brass("old brass", 0.12)

    slab("case", arch(0.104, 0.030, DIAL_Z), -0.052, 0.060, wood, root, 0.0030)
    band("door", arch(0.1045, 0.036, DIAL_Z), arch(0.0915, 0.049, DIAL_Z), FACE_Y, -0.050, wood, root, 0.0026)
    band("inlay", arch(0.0885, 0.052, DIAL_Z), arch(0.0874, 0.0531, DIAL_Z), -0.0526, -0.050, metal, root)
    box = lambda x, z0, z1: [(-x, z0), (x, z0), (x, z1), (-x, z1)]
    slab("plinth", box(0.125, 0.006, 0.022), -0.073, 0.072, plank, root, 0.0030)
    slab("step", box(0.115, 0.021, 0.032), -0.064, 0.066, plank, root, 0.0045)
    for x in (-0.103, 0.103):
        for y in (-0.052, 0.052):
            foot = turned("foot", [(0, -0.0035), (0.009, -0.0035), (0.0115, 0), (0.009, 0.0035), (0, 0.0035)], old_metal, root, 48)
            foot.location, foot.rotation_euler.x = (x, y, 0.0035), math.pi / 2

    face = add("face", parent=root, at=(0, -0.0565, DIAL_Z))
    turned("dial", [(r, dome(r)) for r in (0, 0.012, 0.024, 0.036, 0.048, 0.060, DIAL_R)], enamel(), face, 192)
    turned("bezel", [(0.0700, -0.0002), (0.0705, -0.0050), (0.0722, -0.0092), (0.0746, -0.0108), (0.0768, -0.0098), (0.0780, -0.0064),
                     (0.0800, -0.0052), (0.0815, -0.0022), (0.0818, 0.0060)], metal, face, 192)
    marks(face, paint)
    # 上弦孔：黑洞里一根方轴，外面一圈铜套
    turned("grommet", [(0.0030, -0.0014), (0.0032, -0.0031), (0.0042, -0.0034), (0.0052, -0.0026), (0.0054, 0.0)], metal, face, 64).location.z = -0.026
    turned("keyhole", [(0, -0.0021), (0.0031, -0.0021)], ink(), face, 48).location.z = -0.026
    slab("arbor", [(-0.0011, -0.0271), (0.0011, -0.0271), (0.0011, -0.0249), (-0.0011, -0.0249)], -0.0030, -0.001, old_metal, face, 0.0002)

    hour_angle = (HOUR % 12 + MINUTE / 60) * 30      # 3:10 时针已经走过三点 5 度，不能正指 III
    hand("hour hand", [(-0.008, 0.0011), (0, 0.0021), (0.017, 0.0013), (0.021, 0.0012), (0.0245, 0.0048), (0.0275, 0.0052),
                       (0.0310, 0.0032), (0.0350, 0.0009), (0.0405, 0.0)], hour_angle, -0.0046, steel, face)
    hand("minute hand", [(-0.011, 0.0010), (0, 0.0019), (0.030, 0.0011), (0.040, 0.0010), (0.0435, 0.0030), (0.0465, 0.0031),
                         (0.0505, 0.0015), (0.0640, 0.0)], MINUTE * 6, -0.0060, steel, face)
    turned("hub", [(0, -0.0088), (0.0018, -0.0086), (0.0030, -0.0074), (0.0032, -0.0040)], metal, face, 48)
    # 玻璃做薄：只留一点反光，不做折射，免得把刻度压弯，也省采样
    glass = Shader("glass", Base_Color=(1, 1, 1), Roughness=0.03, Transmission_Weight=1.0, IOR=1.45, Thin_Wall=True).material
    pane = turned("glass", [(r, -0.0094 - 0.0032 * (1 - (r / 0.0715) ** 2)) for r in (0, 0.02, 0.04, 0.06, 0.0715)], glass, face, 128)
    pane.visible_shadow = False
    return root
