"""SH010 的占位背景板：虚化的铺子和一个人影，用 Pillow 画。不是成片素材。

作用有两个：没拿到生成片段之前先把接缝调好；拿到以后当对照，看新背景的光向、
虚化程度和人的大小是否合得上。用法（普通 Python，不进 Blender）：

    python shots/SH010_plate.py      → clips/<集>/layers/SH010/<最底层的层名>.占位.mp4

真正的背景出来后存成 <层名>.mp4，合成会优先用它；占位板不能存成成片段。
"""
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import qc  # noqa: E402
import store  # noqa: E402
from timeline import Timeline  # noqa: E402

W, H = 540, 960                       # 本来就要虚掉，画一半大小足够


def glow(image, box, color, blur):
    """叠一团光。"""
    light = Image.new("RGB", (W, H))
    ImageDraw.Draw(light).ellipse(box, fill=color)
    return ImageChops.add(image, light.filter(ImageFilter.GaussianBlur(blur)))


def room():
    image = Image.new("RGB", (W, H), "#1d1b19")
    pen = ImageDraw.Draw(image)
    pen.rectangle((0, 0, W, 650), fill="#2b2622")
    for x in range(-20, W, 74):       # 受潮的木护板
        pen.rectangle((x, 0, x + 66, 640), fill="#352d26")
    for y in (150, 330):              # 两层搁架，摆着几座看不清的钟
        pen.rectangle((0, y, W, y + 14), fill="#1a1512")
        for x, r, c in ((52, 34, "#77694c"), (150, 26, "#5d4a35"), (430, 36, "#7b6b4d"), (505, 25, "#574533")):
            pen.rectangle((x - r - 8, y - 2 * r - 14, x + r + 8, y), fill="#3a2517")
            pen.ellipse((x - r, y - 2 * r - 8, x + r, y - 8), fill=c)
    pen.rectangle((0, 640, W, H), fill="#241a13")        # 修表台
    return image


def person(shift):
    """深灰工装的人影。shift 0→1：头从偏向一侧慢慢转回来，看向座钟。"""
    layer = Image.new("RGBA", (W, H))
    pen = ImageDraw.Draw(layer)
    cx, turn = 292, 16 * (1 - shift)
    pen.polygon([(cx - 128, 700), (cx - 118, 372), (cx - 78, 312), (cx - 26, 288), (cx + 30, 288), (cx + 84, 314), (cx + 122, 376), (cx + 132, 700)], fill="#30343a")
    pen.polygon([(cx - 26, 288), (cx + 30, 288), (cx + 4, 352)], fill="#15161a")
    pen.rectangle((cx - 21, 236, cx + 23, 300), fill="#8a6650")
    head = (cx - 47 + turn * 0.4, 118, cx + 47 + turn * 0.4, 250)
    pen.ellipse(head, fill="#a37a61")
    pen.pieslice((head[0] - 7, 100, head[2] + 7, 236), 176, 364, fill="#14110f")
    pen.ellipse((cx - 38 + turn, 150, cx + 34 + turn, 246), fill="#b0866b")
    shade = Image.new("RGBA", (W, H))     # 门在左边：人的右半边压暗，和座钟的明暗方向一致
    ImageDraw.Draw(shade).rectangle((cx + 14, 90, W, 700), fill=(8, 8, 12, 140))
    shade = shade.filter(ImageFilter.GaussianBlur(26))
    return Image.composite(Image.alpha_composite(layer, shade), layer, layer.getchannel("A"))


def main():
    timeline = Timeline()
    shot = timeline.shot("SH010")
    target = timeline.clips / "layers" / shot.id / f"{shot.layers[0]['name']}.占位.mp4"
    store.may_write(target)
    partial = store.scratch(target.parent, ".mp4")
    back = glow(room(), (-190, 60, 70, 760), "#5d6a74", 90)      # 门口的天光
    back = glow(back, (424, 470, 484, 530), "#ffc476", 10)       # 台灯灯头
    back = glow(back, (330, 400, 600, 640), "#5a3a1c", 60)
    encode = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(shot.fps), "-i", "-",
                               "-vf", f"scale={shot.width}:{shot.height}:flags=bicubic:out_color_matrix=bt709:out_range=tv,format=yuv420p,{qc.BT709}",
                               "-c:v", "libx264", "-crf", "12", str(partial)], stdin=subprocess.PIPE)
    for f in range(shot.frames):
        t = f / max(shot.frames - 1, 1)
        frame = back.copy()
        figure = person(t * t * (3 - 2 * t))
        frame.paste(figure, (0, 0), figure)
        encode.stdin.write(frame.filter(ImageFilter.GaussianBlur(11)).tobytes())
    encode.stdin.close()
    if encode.wait():
        raise SystemExit("ffmpeg 编码失败")
    store.publish(partial, target)
    print(f"[kit] 占位背景 → {target}")


if __name__ == "__main__":
    main()
