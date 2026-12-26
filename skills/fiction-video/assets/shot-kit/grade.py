"""调色：EXR → 接触表 / 预览 / 成片段。改颜色只重跑这一步，不用重新渲染。

    python grade.py SH010 --quality still      → qa/ 下的接触表
    python grade.py SH010 --quality motion     → qa/ 下按真实速度播放的小视频
    python grade.py SH010 --quality final      → clips/ 下的成片段（透明底的镜头出 ProRes 4444）

每个镜头的曝光、色温等写在 look.json。颗粒不在这里加：全片在合成那一步统一加一次，
代码镜头和别处来的镜头才会有同样的颗粒。
"""
import argparse
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image, ImageDraw

import exr
import qc
import store
from timeline import KIT, Timeline

NEUTRAL = dict(exposure=0.0, warmth=0.0, saturation=1.0, contrast=1.0, lift=0.0, bloom=0.0, haze=0.0, haze_color=[0.5, 0.55, 0.6])


def look_for(shot_id):
    looks = json.loads((KIT / "look.json").read_text("utf-8"))
    look = {**NEUTRAL, **looks.get("default", {}), **looks.get(shot_id, {})}
    unknown = set(look) - set(NEUTRAL) - {"allow", "voice"}
    if unknown:
        raise SystemExit(f"look.json 里有不认识的参数：{sorted(unknown)}")
    return look


def bloom(rgb, amount):
    """亮处向外晕开。一窄一宽两个高斯在频域里合成一次乘法，比逐个卷积快。"""
    over = np.maximum(rgb - 0.8, 0)
    pad = rgb.shape[0] // 12          # 留边，免得左边的光从右边冒出来
    over = np.pad(over, ((pad, pad), (pad, pad), (0, 0)))
    h, w = over.shape[:2]
    fy, fx = np.fft.fftfreq(h)[:, None], np.fft.rfftfreq(w)[None]
    blur = sum(gain * np.exp(-2 * (np.pi * sigma) ** 2 * (fy ** 2 + fx ** 2))
               for sigma, gain in ((h / 300, 0.6), (h / 60, 0.4)))
    glow = np.fft.irfft2(np.fft.rfft2(over, axes=(0, 1)) * blur[..., None], (h, w), axes=(0, 1))
    return rgb + amount * np.maximum(glow[pad:h - pad, pad:w - pad], 0)


def shoulder(x, knee=0.72):
    """knee 以下原样保留，以上平滑压到 1：中间调的木色不变，高光不会一刀切白。"""
    over = np.maximum(x - knee, 0)
    return np.where(x > knee, knee + (1 - knee) * over / (over + 1 - knee), x)


def develop(rgba, mist, look):
    """线性光 → 0–1 的显示值。透明像素先除掉预乘，边缘才不会带黑边。"""
    alpha = np.clip(rgba[..., 3:], 0, 1)
    rgb = np.maximum(rgba[..., :3], 0) / np.maximum(alpha, 1e-4)
    if look["haze"]:
        fog = np.clip(mist, 0, 1)[..., None] * look["haze"]
        rgb = rgb * (1 - fog) + np.array(look["haze_color"], "f4") * fog
    rgb = rgb * 2 ** look["exposure"] * np.array([1 + look["warmth"], 1, 1 - look["warmth"]], "f4")
    if look["bloom"]:                 # 只在物体自己的范围里晕，溢到透明处的光交给合成
        rgb = bloom(rgb * alpha, look["bloom"]) / np.maximum(alpha, 1e-4)
    peak = rgb.max(axis=2, keepdims=True)
    rgb = rgb * shoulder(peak) / np.maximum(peak, 1e-6)      # 按最亮通道整体压，色相不偏
    gray = rgb @ np.array([0.2126, 0.7152, 0.0722], "f4")
    rgb = gray[..., None] + (rgb - gray[..., None]) * look["saturation"]
    rgb = np.clip(rgb, 0, 1)
    rgb = np.where(rgb <= 0.0031308, rgb * 12.92, 1.055 * rgb ** (1 / 2.4) - 0.055)      # sRGB
    rgb = np.clip((rgb - 0.4) * look["contrast"] + 0.4, 0, 1)
    return look["lift"] + rgb * (1 - look["lift"]), alpha


def encoder(target, size, fps, alpha):
    """往 ffmpeg 里灌原始帧，不落 PNG：没有中间图，就不会有忘了更新的旧图。"""
    partial = store.scratch(target.parent, target.suffix)
    # ffmpeg 把 RGB 转成 YUV 时默认按标清的 BT.601 算，不写明 bt709 颜色会偏
    color = ["-vf", f"scale=out_color_matrix=bt709:out_range=tv,format={'yuva444p10le' if alpha else 'yuv420p'},{qc.BT709}"]
    codec = (["-c:v", "prores_ks", "-profile:v", "4444", "-alpha_bits", "16", "-vendor", "apl0"] if alpha
             else ["-c:v", "libx264", "-crf", "12", "-preset", "medium", "-movflags", "+faststart"])
    command = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba64le" if alpha else "rgb48le",
               "-s", f"{size[0]}x{size[1]}", "-r", str(fps), "-i", "-", *color, *codec, str(partial)]
    return subprocess.Popen(command, stdin=subprocess.PIPE), partial


def contact_sheet(images, target, columns, checker, overwrite):
    """静帧拼成一张图。透明底垫上棋盘格，边缘干不干净一眼能看出来。"""
    width = 420
    tiles = []
    for number, (rgb, alpha) in images:
        if checker:
            y, x = np.mgrid[:rgb.shape[0], :rgb.shape[1]] // max(rgb.shape[1] // 24, 1)
            rgb = rgb * alpha + (0.42 + 0.12 * ((x + y) % 2))[..., None] * (1 - alpha)
        tile = Image.fromarray((rgb * 255 + 0.5).astype("u1"))
        tile = tile.resize((width, round(width * tile.height / tile.width)), Image.Resampling.LANCZOS)
        ImageDraw.Draw(tile).text((10, 8), f"frame {number}", fill="white", stroke_width=2, stroke_fill="black")
        tiles.append(tile)
    columns = min(columns, len(tiles))
    rows = -(-len(tiles) // columns)
    sheet = Image.new("RGB", (columns * width, rows * tiles[0].height))
    for i, tile in enumerate(tiles):
        sheet.paste(tile, (i % columns * width, i // columns * tile.height))
    partial = store.scratch(target.parent, target.suffix)
    sheet.save(partial, quality=90)
    store.publish(partial, target, overwrite)
    print(f"[kit] 接触表 {target}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("shot")
    p.add_argument("--quality", choices=["still", "motion", "final"], default="still")
    p.add_argument("--columns", type=int, default=3)
    p.add_argument("--overwrite", action="store_true", help="允许盖掉不是本工程生成的同名文件")
    a = p.parse_args()
    timeline = Timeline()
    shot, look = timeline.shot(a.shot), look_for(a.shot)
    folder = store.safe(KIT / "renders" / timeline.ep / a.quality / shot.id, KIT)
    found = exr.frames_in(folder)
    if not found:
        raise SystemExit(f"{folder} 里没有画好的帧，先渲染")
    alpha = json.loads((folder / "render.json").read_text())["alpha"]
    numbers = sorted(found)
    if a.quality == "final" and numbers != list(range(shot.frames)):
        missing = sorted(set(range(shot.frames)) - set(numbers))
        raise SystemExit(f"{shot.id} 应有 {shot.frames} 帧，缺 {len(missing)} 帧（{missing[:6]}…），不出成片段")

    def one(number):
        try:
            return develop(*exr.load(found[number]), look)
        except exr.BadFrame as error:
            raise SystemExit(f"{shot.id} 第 {number} 帧坏了：{error}。先跑 qc.py frames") from None

    if a.quality == "still":
        contact_sheet([(n, one(n)) for n in numbers], KIT / "qa" / f"{timeline.ep}-{shot.id}-still.jpg", a.columns, alpha, a.overwrite)
        return
    steps = {after - before for before, after in zip(numbers, numbers[1:])} or {1}      # 只有一帧时没有间隔
    if len(steps) != 1:
        raise SystemExit("帧号间隔不一致，拼不成动检。换过抽帧方式的话，先把这一档的渲染目录挪走再渲")
    fps = shot.fps / steps.pop()      # 抽帧渲的动检按抽帧后的帧率放，速度才和成片一样
    code_layers = [layer["name"] for layer in shot.layers if layer["route"] == "code"]
    if a.quality == "motion":
        target, alpha_out = KIT / "qa" / f"{timeline.ep}-{shot.id}-motion.mp4", False
    elif shot.layers or alpha:
        if len(code_layers) != 1:
            raise SystemExit(f"{shot.id} 在制作单里有 {len(code_layers)} 个代码层，要恰好 1 个才知道这次渲的是哪层")
        # 混合镜的代码层不管透不透明都放进 layers/，放到外面会被当成做完的整镜
        target, alpha_out = timeline.clips / "layers" / shot.id / f"{code_layers[0]}{'.mov' if alpha else '.mp4'}", alpha
    else:
        target, alpha_out = timeline.clips / f"{shot.id}.mp4", False
    store.may_write(target, a.overwrite)
    height, width = exr.load(found[numbers[0]])[1].shape
    even = (width // 2 * 2, height // 2 * 2)
    process, partial = encoder(target, even, fps, alpha_out)
    # 分批算：每帧浮点图近百兆，一次全排进内存，16 GB 的机器会开始换页
    with ThreadPoolExecutor(4) as pool:
        for start in range(0, len(numbers), 8):
            for rgb, matte in pool.map(one, numbers[start:start + 8]):
                rgb, matte = rgb[:even[1], :even[0]], matte[:even[1], :even[0]]
                if alpha and not alpha_out:
                    rgb = rgb * matte + 0.35 * (1 - matte)
                frame = np.concatenate([rgb, matte], 2) if alpha_out else rgb
                process.stdin.write((frame * 65535 + 0.5).astype("<u2").tobytes())
    process.stdin.close()
    if process.wait():
        raise SystemExit("ffmpeg 编码失败")
    store.publish(partial, target, a.overwrite)
    print(f"[kit] {len(numbers)} 帧 → {target}")


if __name__ == "__main__":
    main()
