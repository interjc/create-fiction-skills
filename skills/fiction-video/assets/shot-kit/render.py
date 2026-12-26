"""在 Blender 里逐帧渲染一个镜头，写多层 EXR。

    blender -b --factory-startup --python-exit-code 1 -P render.py -- SH010 --quality still

退出码：0 完成；1 出错；75 见到 renders/HOLD，画完当前帧后让路。
"""
import argparse
import hashlib
import importlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

import bpy

KIT = Path(__file__).resolve().parent
sys.path[:0] = [str(KIT), str(KIT / "shots")]
from store import safe  # noqa: E402  Blender 不会自动把脚本目录加进路径
from timeline import Timeline, pick_frames  # noqa: E402

# 三档只差分辨率、采样和抽哪些帧。先用便宜的两档看对，再花时间出正片。
QUALITY = {"still": dict(pct=50, spp=32, frames="@6"),
           "motion": dict(pct=30, spp=12, frames="::3"),
           "final": dict(pct=100, spp=32, frames="::1")}


def options():
    p = argparse.ArgumentParser(prog="render.py")
    p.add_argument("shot")
    p.add_argument("--quality", choices=QUALITY, default="still")
    p.add_argument("--frames", help="0,24,71 或 0:72:4 或 @6")
    p.add_argument("--pct", type=int, help="分辨率百分比")
    p.add_argument("--spp", type=int, help="每像素最多采样数")
    p.add_argument("--alpha", action=argparse.BooleanOptionalAction, help="透明底；默认听镜头文件里的 ALPHA")
    p.add_argument("--device", default="auto", choices=["auto", "metal", "optix", "cuda", "cpu"])
    a = p.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    for key, value in QUALITY[a.quality].items():
        if getattr(a, key) is None:
            setattr(a, key, value)
    return a


def only_one_blender():
    """两个 Blender 抢显存会一起变慢甚至崩掉。锁放在系统临时目录，同一个用户的其他书也会互相避让。
    只拦得住本工程开的渲染，拦不住作者自己打开的 Blender，也拦不住临时目录不同的环境。"""
    try:
        import fcntl
    except ImportError:               # Windows 没有 fcntl，只能靠人自觉
        return None
    lock = open(Path(tempfile.gettempdir()) / "fiction-shot-kit.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        raise SystemExit("另一个渲染正在跑。等它结束，或建 renders/HOLD 让它先停。")
    return lock                       # 进程退出时系统自动放锁，崩了也不会留死锁


def choose_device(scene, wanted):
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for kind in ["METAL", "OPTIX", "CUDA"] if wanted == "auto" else [wanted.upper()]:
        if kind == "CPU":
            break
        try:
            prefs.compute_device_type = kind
        except TypeError:             # 这个 Blender 或这台机器没有这种设备
            continue
        prefs.refresh_devices()
        found = [d for d in prefs.devices if d.type == kind]
        if found:
            for device in prefs.devices:
                device.use = device.type == kind
            scene.cycles.device = "GPU"
            return kind, found[0].name
    if wanted not in ("auto", "cpu"):
        raise SystemExit(f"这台机器没有可用的 {wanted}")
    scene.cycles.device = "CPU"
    return "CPU", "会慢很多"


def configure(scene, shot, a, alpha):
    r, c = scene.render, scene.cycles
    r.engine = "CYCLES"
    r.resolution_x, r.resolution_y, r.resolution_percentage = shot.width, shot.height, a.pct
    r.fps = shot.fps
    r.film_transparent = alpha
    r.use_persistent_data = True      # 网格和贴图留在显存里，第二帧起省掉重新上传
    c.samples, c.use_adaptive_sampling, c.adaptive_threshold = a.spp, True, 0.02
    c.use_denoising, c.denoiser = True, "OPENIMAGEDENOISE"
    c.max_bounces, c.sample_clamp_indirect = 8, 4.0
    c.use_animated_seed = True        # 每帧换噪声种子，残余噪点才不会像贴在镜头上的脏东西
    r.use_motion_blur, r.motion_blur_shutter = True, 0.5
    scene.view_layers[0].use_pass_mist = True
    image = r.image_settings
    image.media_type = "MULTI_LAYER_IMAGE"
    image.file_format, image.color_depth, image.exr_codec = "OPEN_EXR_MULTILAYER", "16", "ZIP"


def fingerprint(shot, module, a, alpha, backend):
    """画面由哪些东西决定，就把哪些东西算进去：代码、镜头声明的外部文件和时间表字段、尺寸、长度、画质、渲染后端。

    镜头用到贴图、字体、别的 .blend 时要写 DEPENDS = ["assets/wood.png"]（相对工程目录）；
    用到台词、画面文字这类字段时要写 USES = ["lines"]。没写的话，它们变了这里不会知道。
    """
    digest = hashlib.sha256()
    for name in sorted(getattr(module, "DEPENDS", [])):
        path = safe(KIT / name)
        if not path.is_file():
            raise SystemExit(f"{shot.id} 声明的依赖不存在：{name}")
        digest.update(name.encode() + path.read_bytes())
    digest.update(repr([(name, getattr(shot, name)) for name in sorted(getattr(module, "USES", []))]).encode())
    code = {KIT / "render.py"} | {Path(m.__file__) for m in list(sys.modules.values())
                                  if getattr(m, "__file__", None) and Path(m.__file__).is_relative_to(KIT / "shots")}
    for path in sorted(code):
        digest.update(path.name.encode() + path.read_bytes())
    digest.update(repr((shot.frames, shot.fps, shot.width, shot.height, a.pct, a.spp, alpha, backend, bpy.app.version_string)).encode())
    return digest.hexdigest()[:12]


def open_folder(folder, mark, info):
    """指纹对不上就把旧帧整个目录改名留着，绝不和新帧混在一起。"""
    record = folder / "render.json"
    if folder.exists():
        old = json.loads(record.read_text()).get("fingerprint", "unknown") if record.exists() else "unknown"
        if old != mark:
            parked = folder.with_name(f"{folder.name}~{old}-{int(time.time())}")
            folder.rename(parked)
            print(f"[kit] 代码或参数变了，旧帧挪到 {parked.name}", flush=True)
    folder.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps({"fingerprint": mark, **info}, ensure_ascii=False, indent=1))


def main():
    a = options()
    timeline = Timeline()
    shot = timeline.shot(a.shot)
    lock = only_one_blender()         # 变量要活到进程结束，锁才一直在
    bpy.ops.wm.read_factory_settings(use_empty=True)
    module = importlib.import_module(a.shot)
    alpha = getattr(module, "ALPHA", False) if a.alpha is None else a.alpha
    scene = bpy.context.scene
    pose = module.stage(scene, shot)
    configure(scene, shot, a, alpha)
    backend, device = choose_device(scene, a.device)
    print(f"[kit] {shot.id} {a.quality} 设备：{backend} · {device}", flush=True)

    out = safe(KIT / "renders" / timeline.ep / a.quality / shot.id, KIT)
    open_folder(out, fingerprint(shot, module, a, alpha, backend), {"alpha": alpha, "backend": backend, "pct": a.pct, "spp": a.spp, "fps": shot.fps})
    if lock:                          # 拿着锁，说明没有别人在写：这些是上次中断剩下的半张图
        for leftover in out.glob("writing-*.exr"):
            leftover.unlink()
    wanted = pick_frames(a.frames, shot.frames)
    todo = [f for f in wanted if not (out / f"{f:04d}.exr").exists()]
    spent = []
    for f in todo:
        if (KIT / "renders" / "HOLD").exists():
            print(f"[kit] 见到 HOLD，让路。已画 {len(spent)} 帧，还差 {len(todo) - len(spent)} 帧。", flush=True)
            sys.exit(75)
        began = time.time()
        scene.frame_set(f)
        pose(f)
        # 先写临时名，整帧落盘再改名：断电或被杀时，正式名下永远不会有半张图。
        partial = out / f"writing-{os.getpid()}-{f:04d}.exr"
        scene.render.filepath = str(partial)
        bpy.ops.render.render(write_still=True)
        partial.replace(out / f"{f:04d}.exr")
        spent.append(time.time() - began)
        left = sorted(spent)[len(spent) // 2] * (len(todo) - len(spent))
        print(f"[kit] {shot.id} 第 {f} 帧 {spent[-1]:.1f} 秒，还需约 {left / 60:.1f} 分钟", flush=True)
    middle = f"，中位 {sorted(spent)[len(spent) // 2]:.1f} 秒/帧，共 {sum(spent):.0f} 秒" if spent else ""
    print(f"[kit] 完成：新画 {len(spent)} 帧，沿用 {len(wanted) - len(todo)} 帧{middle}", flush=True)
    if spent and a.quality == "final" and len(wanted) < shot.frames:      # 试渲：顺手把整镜的账算出来
        size = sum((out / f"{f:04d}.exr").stat().st_size for f in wanted) / len(wanted)
        minutes = sorted(spent)[len(spent) // 2] * shot.frames / 60
        print(f"[kit] 整镜 {shot.frames} 帧，估计约 {minutes:.0f} 分钟，EXR 约 {size * shot.frames / 1e6:.0f} MB。确定要渲再跑 final", flush=True)


main()
