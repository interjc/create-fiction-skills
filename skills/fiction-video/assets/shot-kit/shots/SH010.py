"""第 1 集 SH010 的前景层：座钟和它脚下的绒布。透明底，叠在“后景虚化的人物”上面。

桌面跟着座钟一起渲：接触阴影和绒布上的反光是抠像最容易露馅的地方，留在同一层里就不用对。
"""
import math

import clock
from parts import Shader, ambient, camera, slab, softbox

ALPHA = True


def felt():
    """褪色的深绿绒布：细绒毛靠凹凸和 sheen，不真的长毛。"""
    s = Shader("felt", Roughness=0.95, Sheen_Weight=0.16, Sheen_Roughness=0.5, Sheen_Tint=(0.45, 0.62, 0.50))
    where = s.coords()
    fuzz, fade = s.noise(where, 1500, 3, 0.7), s.noise(where, 9, 5)
    color = s.ramp(fade, (0.32, (0.004, 0.019, 0.012)), (0.72, (0.015, 0.041, 0.026)))
    return s.finish(Base_Color=color, Normal=s.bump(fuzz, 0.0006))


def stage(scene, shot):
    slab("felt", [(-0.42, -0.004), (0.42, -0.004), (0.42, 0.0), (-0.42, 0.0)], -0.70, 0.20, felt(), bevel=0.0015)
    clock.build().rotation_euler.z = math.radians(-14)      # 稍微侧一点，露出木壳的厚度

    # 店门在左前方，白天的天光是主光；右后方是修表台的台灯，暖色勾边。背景层的光向必须照这个来。
    door = softbox("door daylight", (-1.0, -0.52, 0.66), (0, 0, 0.16), (0.34, 0.95), 15, (0.86, 0.93, 1.0))
    softbox("bench lamp", (0.62, 0.62, 0.62), (0.02, 0, 0.18), (0.16, 0.16), 16, (1.0, 0.66, 0.34), seen=False)
    softbox("counter bounce", (0.75, -0.65, 0.12), (0, 0, 0.14), (0.5, 0.5), 0.9, (1.0, 0.86, 0.70))
    ambient(scene, (0.030, 0.026, 0.022), (0.17, 0.19, 0.22), 0.30)
    camera(scene, at=(0.0, -1.20, 0.375), look=(0.0, 0, 0.232), lens=72, fstop=2.4, focus=(0.0, -0.066, 0.176))

    def pose(f):
        # 钟和机位都不动。只让门口的天光轻轻起伏，像门帘在晃，否则三秒的静物会像一张照片。
        t = f / shot.fps
        door.energy = 15 * (1 + 0.045 * math.sin(math.tau * t / 2.6) + 0.02 * math.sin(math.tau * t / 1.1 + 1))
    return pose
