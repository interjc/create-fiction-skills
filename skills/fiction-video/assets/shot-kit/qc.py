"""机器质检。查得出：缺帧、坏帧、尺寸、帧率、帧数、黑屏、停住的画面、有没有声音。
查不出：好不好看、节奏对不对、台词好不好听。这些要人看、人听。

    python qc.py frames SH010 [--quality final]     逐帧真的解码一遍；坏帧挪走，重跑渲染就会补上
    python qc.py clip 某段.mp4 --frames 72          拿到生成、实拍或素材片段时先查这个
    python qc.py episode                            查 out/ 里合成好的整集

退出码：0 通过；1 有问题。
"""
import argparse
import functools
import itertools
import json
import re
import shlex
import subprocess
from fractions import Fraction
from pathlib import Path

import store
from timeline import KIT, Timeline

# 色彩标记要用滤镜写进画面。只在命令行给 -color_primaries，新版 ffmpeg 会被画面自带的“未知”盖掉
BT709 = "setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv"


# 本工程按标准动态范围、bt709 出片。能认的写在这里，别的一律停下来，不猜
KNOWN = dict(transfer={None, "unknown", "bt709", "smpte170m", "bt470bg", "bt470m", "iec61966-2-1"},
             primaries={None, "unknown", "bt709", "smpte170m", "bt470bg"},
             matrix={None, "unknown", "bt709", "smpte170m", "bt470bg", "gbr"})


def probe(path):
    """真的数一遍帧，不信文件头里写的数字。"""
    return _probe(str(path), Path(path).stat().st_mtime_ns)


@functools.lru_cache(maxsize=None)
def _probe(path, _changed):
    read = lambda *what: subprocess.run(["ffprobe", "-v", "error", *what, path], capture_output=True, text=True)
    out = read("-count_frames", "-show_streams", "-show_format", "-of", "json")
    if out.returncode:
        raise SystemExit(f"读不了 {path}：{out.stderr.strip()[:200]}")
    data = json.loads(out.stdout)
    video = next((s for s in data["streams"] if s["codec_type"] == "video"), None)
    audio = next((s for s in data["streams"] if s["codec_type"] == "audio"), None)
    if video is None:
        raise SystemExit(f"{path} 里没有画面")
    fps = Fraction(video["avg_frame_rate"] if video["avg_frame_rate"] != "0/0" else video["r_frame_rate"])
    # 平均帧率对得上，不等于每帧间隔都一样：手机和录屏常是可变帧率
    rows = [line.split(",") for line in read("-select_streams", "v:0", "-show_entries", "packet=pts_time,flags", "-of", "csv=p=0").stdout.split()]
    times = sorted(float(row[0]) for row in rows if row[0] != "N/A" and "D" not in row[1])
    drift = max((abs(t - times[0] - i / fps) * fps for i, t in enumerate(times)), default=0)
    return dict(width=video["width"], height=video["height"], fps=fps, steady=drift < 0.5,
                frames=int(video.get("nb_read_frames", 0)), pix_fmt=video.get("pix_fmt"), primaries=video.get("color_primaries"),
                matrix=video.get("color_space"), transfer=video.get("color_transfer"), audio=audio is not None,
                dolby=any(side.get("dv_profile") == 5 for side in video.get("side_data_list", [])),
                audio_seconds=float(audio.get("duration") or data["format"].get("duration", 0)) if audio else 0.0,
                seconds=float(data["format"].get("duration", 0)), megabytes=int(data["format"]["size"]) / 1e6)


def color_trouble(path, info):
    """HDR、广色域的片段不能直接贴 bt709 标签：数值没换算，颜色和亮度全是错的。返回说明，没问题返回 None。"""
    odd = [info[key] for key, fine in KNOWN.items() if info[key] not in fine]
    if not odd and not info["dolby"]:
        return None
    if info["dolby"]:
        return f"{Path(path).name} 是杜比视界第 5 类，ffmpeg 换算不准。请在手机或拍摄软件里导出 SDR 版本"
    given = lambda key, other: info[key] if info[key] not in (None, "unknown") else other
    hdr = info["transfer"] in ("smpte2084", "arib-std-b67")
    wide = hdr or info["primaries"] == "bt2020"
    source = f"tin={given('transfer', 'bt709')}:pin={given('primaries', 'bt2020' if wide else 'bt709')}:min={given('matrix', 'bt2020nc' if wide else 'bt709')}"
    chain = (f"zscale={source}:t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p" if hdr
             else f"zscale={source}:t=bt709:p=bt709:m=bt709:r=tv,format=yuv420p")
    return (f"{Path(path).name} 的色彩是 {' / '.join(odd)}，本工程只收 SDR。先转换再放进来，转完看一眼高光和肤色：\n"
            f"  ffmpeg -i {shlex.quote(str(path))} -vf {shlex.quote(chain)} -c:v libx264 -crf 14 -c:a copy {shlex.quote(str(Path(path).with_name(Path(path).stem + '-sdr.mp4')))}\n"
            "  （需要带 zscale 的 ffmpeg；没有就在剪辑软件里导出 Rec.709）")


def spans(log, kind, fps, total):
    """从 blackdetect / freezedetect 的日志里取 [(起帧, 止帧)]。画面停到片尾时没有结束标记，补成总帧数。"""
    starts = [float(x) for x in re.findall(rf"{kind}_start:\s*([\d.]+)", log)]
    ends = [float(x) for x in re.findall(rf"{kind}_end:\s*([\d.]+)", log)]
    return [(round(s * fps), round(ends[i] * fps) if i < len(ends) else total) for i, s in enumerate(starts)]


def detect(path, fps, total, freeze_seconds=0.5):
    """黑屏两帧就报；画面停住半秒才报，正常的停顿一般不到这么死。"""
    done = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-an", "-vf",
                           f"blackdetect=d={1.5 / float(fps)}:pix_th=0.06,freezedetect=n=-62dB:d={freeze_seconds}", "-f", "null", "-"],
                          capture_output=True, text=True)
    if done.returncode:               # 没查成不等于没问题
        raise SystemExit(f"检测 {path} 时 ffmpeg 失败：{done.stderr.strip().splitlines()[-1]}")
    log = done.stderr
    return spans(log, "black", float(fps), total), spans(log, "freeze", float(fps), total)


def frames(a, timeline):
    import exr                        # 只有这一步需要 numpy 和 OpenEXR
    shot = timeline.shot(a.target)
    folder = store.safe(KIT / "renders" / timeline.ep / a.quality / shot.id, KIT)
    found = exr.frames_in(folder)
    if not found:
        return [f"{folder} 里没有帧"]
    pct = json.loads((folder / "render.json").read_text())["pct"]
    size = (shot.width * pct // 100, shot.height * pct // 100)
    problems = []
    if a.quality == "final":
        missing = sorted(set(range(shot.frames)) - set(found))
        if missing:
            problems.append(f"缺 {len(missing)} 帧：{missing[:8]}")
    for number, path in found.items():
        try:
            exr.load(path, size)
        except exr.BadFrame as error:
            tries = (path.with_name(f"{path.stem}.bad{n or ''}") for n in itertools.count())
            aside = next(p for p in tries if not p.exists())      # 每次坏的都留着，反复坏在同一帧是线索
            path.rename(aside)
            problems.append(f"第 {number} 帧坏了（{error}），已改名 {aside.name}，重跑渲染会补这一帧")
    print(f"[kit] {shot.id}：应有 {shot.frames if a.quality == 'final' else '不限'} 帧，读到 {len(found)} 帧")
    return problems


def clip(a, timeline):
    info = probe(a.target)
    print(f"[kit] {info['width']}x{info['height']} {float(info['fps']):g} fps {info['frames']} 帧 {info['seconds']:.2f} 秒 "
          f"{info['pix_fmt']} {'有' if info['audio'] else '没有'}声音")
    problems = []
    trouble = color_trouble(a.target, info)
    if trouble:
        problems.append(trouble)
    if not info["steady"]:
        problems.append("是可变帧率，逐帧取用会让节奏和口型走样。合成时加 --conform 按时间换算成恒定帧率")
    if info["fps"] != timeline.fps:
        problems.append(f"帧率是 {float(info['fps']):g}，本集是 {timeline.fps}")
    if info["width"] * timeline.height != info["height"] * timeline.width:
        print(f"[kit] 提醒：画幅比例和本集 {timeline.width}x{timeline.height} 不同，合成时会裁边")
    elif info["width"] < timeline.width:
        print(f"[kit] 提醒：宽 {info['width']} 小于成片的 {timeline.width}，放大后会发软")
    if a.frames and info["frames"] < a.frames:
        problems.append(f"只有 {info['frames']} 帧，这一镜要 {a.frames} 帧")
    black, freeze = detect(a.target, info["fps"], info["frames"])
    problems += [f"第 {s}–{e} 帧是黑的" for s, e in black] + [f"第 {s}–{e} 帧画面停住" for s, e in freeze]
    return problems


def episode(a, timeline):
    target = Path(a.target) if a.target else KIT / "out" / f"{timeline.ep}.mp4"
    report = target.with_suffix(".json")
    if not target.exists() or not report.exists():
        return [f"没有 {target.name} 或它的 {report.name}，先合成"]
    return check_episode(target, json.loads(report.read_text("utf-8")), timeline)


def check_episode(target, made, timeline):
    """整集：规格直接量，黑屏量成片，停帧用合成时逐镜量好的结果（那时还没加颗粒，加了就量不出）。"""
    if made.get("video_sha256") != store.digest(target):
        return ["报告和这个成片对不上：成片被换过或改过，重新合成"]
    if made.get("timeline") != timeline.mark:
        return ["合成之后时间表又变了（镜长、做法、台词都算），重新合成"]
    info, problems = probe(target), []
    for name, got, want in (("宽", info["width"], timeline.width), ("高", info["height"], timeline.height),
                            ("帧率", info["fps"], timeline.fps), ("总帧数", info["frames"], timeline.frames), ("恒定帧率", info["steady"], True),
                            ("色彩标记", (info["primaries"], info["transfer"], info["matrix"]), ("bt709",) * 3)):
        if got != want:
            problems.append(f"{name}是 {got}，应为 {want}")
    want_seconds = timeline.frames / timeline.fps
    if not info["audio"]:
        problems.append("没有音轨")
    elif abs(info["audio_seconds"] - want_seconds) > 0.05:
        problems.append(f"音轨 {info['audio_seconds']:.2f} 秒，画面 {want_seconds:.2f} 秒")
    by_id = {row["id"]: row for row in made["shots"]}
    allowed = lambda shot, what: by_id[shot.id]["source"] == "card" or what in by_id[shot.id]["allow"]
    black, _ = detect(target, info["fps"], info["frames"])
    for start, end in black:
        for shot in timeline.shots:
            if shot.frm < end and shot.to > start and not allowed(shot, "black"):
                problems.append(f"{shot.id} 有黑屏：全片第 {max(start, shot.frm)}–{min(end, shot.to)} 帧")
    for shot in timeline.shots:
        for start, end in by_id[shot.id]["freeze"]:
            if not allowed(shot, "freeze"):
                problems.append(f"{shot.id} 画面停住：镜内第 {start}–{end} 帧")
    kinds = [row["source"] for row in made["shots"]]
    print(f"[kit] {timeline.ep}：{info['width']}x{info['height']} {float(info['fps']):g} fps {info['frames']} 帧 {info['seconds']:.2f} 秒，"
          f"{info['megabytes']:.1f} MB；成片段 {kinds.count('clip')} 镜，现场叠层 {kinds.count('layers')} 镜，占位卡片 {kinds.count('card')} 镜")
    unfinished = [f"{row['id']}（{'、'.join(row['missing'])}）" for row in made["shots"] if row["missing"]]
    if unfinished:
        print(f"[kit] 还在用占位层：{'；'.join(unfinished)}")
    return problems


def main():
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["frames", "clip", "episode"])
    p.add_argument("target", nargs="?")
    p.add_argument("--quality", choices=["still", "motion", "final"], default="final")
    p.add_argument("--frames", type=int)
    a = p.parse_args()
    if a.mode != "episode" and not a.target:
        p.error("要写镜号或文件")
    problems = {"frames": frames, "clip": clip, "episode": episode}[a.mode](a, Timeline())
    for problem in problems:
        print(f"[kit] 问题：{problem}")
    print("[kit] 通过" if not problems else f"[kit] 不通过，{len(problems)} 处")
    raise SystemExit(bool(problems))


if __name__ == "__main__":
    main()
