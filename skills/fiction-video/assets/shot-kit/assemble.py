"""把各镜拼成整集。每镜按时间表取准帧数，统一尺寸、帧率、色彩和颗粒；还没做的镜用占位卡片顶上。

    python assemble.py                       整集 → out/ep001.mp4（另有同名 .srt 和 .json）
    python assemble.py --no-subs             不压字幕
    python assemble.py --shot SH010 --save   从图层重新叠一个混合镜，连同声音存成 clips/ 下的成片段

每一镜的画面来源按这个顺序找：
    1. 制作单里状态为已出的“文件”
    2. clips/<集>/<镜号>.mp4、.mov、.png、.jpg（刚做好、还没登记的）
    3. 混合镜：clips/<集>/layers/<镜号>/<层名>.*，没有就找 <层名>.占位.*，再没有而又是最底层就垫灰板
    4. 占位卡片
只用 Python 标准库和 FFmpeg；画卡片和字幕时才需要 Pillow。
"""
import argparse
import functools
import hashlib
import json
import math
import re
import subprocess
import tempfile
from pathlib import Path

import qc
import store
from timeline import KIT, SERIES, Timeline

WORK = KIT / "work"
NO_START = "，。！？、；：”’）》…"
STILLS, VIDEOS = (".png", ".jpg", ".jpeg"), (".mov", ".mp4", ".webm", ".mkv")
ROUTES = {"code": "代码", "gen": "生成", "still": "静帧", "live": "实拍", "stock": "素材", "hybrid": "混合", None: "未定"}
TINT = {"code": "#3f7d8c", "gen": "#8a5a83", "still": "#7a7a3c", "live": "#4d7f55", "stock": "#6a6f7d", "hybrid": "#a0673a", None: "#8c3f3f"}
FONTS = ["/System/Library/Fonts/PingFang.ttc", "/System/Library/Fonts/Hiragino Sans GB.ttc", "/System/Library/Fonts/STHeiti Medium.ttc",
         "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
         "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc", "C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf"]


def ffmpeg(*args, log=False):
    done = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-y", *map(str, args)], capture_output=True, text=True)
    if done.returncode:
        raise SystemExit("ffmpeg 失败：\n" + "\n".join(done.stderr.strip().splitlines()[-6:]))
    return done.stderr if log else None


# —— 字、卡片、字幕：用 Pillow 画成图再叠，不依赖 ffmpeg 有没有编进字体库 ——
def pick_font(chosen):
    for path in [chosen] if chosen else FONTS:
        if Path(path).exists():
            return path
    raise SystemExit(f"找不到字体 {chosen}" if chosen else "没找到中文字体。用 --font 指一个 .ttf / .ttc / .otf 文件")


def wrap(text, font, width):
    """中文没有空格，按实际像素宽度折行；标点不放行首。"""
    lines = [""]
    for char in text:
        if font.getlength(lines[-1] + char) > width and char not in NO_START:
            lines.append("")
        lines[-1] += char
    return lines


def draw_card(shot, target, font_path):
    from PIL import Image, ImageDraw, ImageFont
    w, h = shot.width, shot.height
    unit = min(w, h) / 1080
    font = lambda size: ImageFont.truetype(font_path, max(round(size * unit), 10))
    image = Image.new("RGB", (w, h), "#1b1d21")
    pen = ImageDraw.Draw(image)
    left, room, y = round(w * 0.08), round(w * 0.84), round(h * 0.13)
    pen.rectangle((0, 0, round(w * 0.018), h), fill=TINT[shot.route])
    pen.text((left, y), shot.id, font=font(150), fill="#f1ede4")
    y += round(190 * unit)
    label = ROUTES[shot.route] + ("：" + " + ".join(f"{x['name']}（{ROUTES[x['route']]}）" for x in shot.layers) if shot.layers else "")
    for line in wrap(f"{shot.segment}　{shot.frames / shot.fps:g} 秒　{label}", font(40), room):
        pen.text((left, y), line, font=font(40), fill="#c9a36b")
        y += round(58 * unit)
    y += round(50 * unit)
    for line in wrap((shot.picture or "（分镜没写画面）")[:150], font(42), room):
        pen.text((left, y), line, font=font(42), fill="#b9bcc2")
        y += round(66 * unit)
    y += round(50 * unit)
    for row in shot.lines:
        for line in wrap(f"{row['speaker']}：{row['text']}", font(54), room):
            pen.text((left, y), line, font=font(54), fill="#ffffff")
            y += round(80 * unit)
    image.save(target)


def units(text):
    """字幕宽度按全角字算，半角算半个。不量字体像素，这样没装 Pillow 也能出 .srt，两边断句还一致。"""
    return sum(0.5 if ord(char) < 0x2E80 else 1 for char in text)


def caption_lines(text, room=14):
    lines = [""]
    for char in text:
        if units(lines[-1] + char) > room and char not in NO_START:
            lines.append("")
        lines[-1] += char
    return lines


def split_caption(text):
    """一条字幕最多两行，长句拆成几条，尽量断在标点后面。原文一个字、一个标点都不动。"""
    pieces, current = [], ""
    for part in re.findall(r"[^，。！？；：…]*[，。！？；：…”’）》]+|[^，。！？；：…]+$", text) or [text]:
        if current and len(caption_lines(current + part)) > 2:
            pieces.append(current)
            current = ""
        current += part
    pieces.append(current)
    return ["".join(lines[i:i + 2]) for piece in pieces for lines in [caption_lines(piece)] for i in range(0, len(lines), 2)]


def cues(shot):
    """[(起帧, 止帧, 文字)]：按字数分时间。只是试映用的估计，配音定了要重新对。"""
    pieces = [piece for row in shot.lines if row["text"].strip() for piece in split_caption(row["text"].strip())]
    total, at, result = sum(map(len, pieces)), 0, []
    for piece in pieces:
        start = round(shot.frames * at / total)
        at += len(piece)
        result.append((start, max(round(shot.frames * at / total), start + 1), piece))
    return result


def draw_subtitle(shot, text, target, font_path):
    from PIL import Image, ImageDraw, ImageFont
    size = round(min(shot.width, shot.height) * 0.052)
    font = ImageFont.truetype(font_path, size)
    image = Image.new("RGBA", (shot.width, shot.height))
    pen = ImageDraw.Draw(image)
    lines = caption_lines(text)
    # 竖屏平台的按钮和文案压在最下面两成左右，字幕要让开
    y = round(shot.height * 0.76) - len(lines) * round(size * 1.4)
    for line in lines:
        pen.text(((shot.width - font.getlength(line)) / 2, y), line, font=font, fill="white", stroke_width=max(size // 14, 2), stroke_fill=(0, 0, 0, 210))
        y += round(size * 1.4)
    image.save(target)


# —— 找每一镜的画面 ——
def first_file(folder, stem, kinds):
    found = [folder / f"{stem}{kind}" for kind in kinds if (folder / f"{stem}{kind}").exists()]
    if len(found) > 1:
        raise SystemExit(f"{folder} 里有几个都叫 {stem}：{'、'.join(p.name for p in found)}。只留要用的那个")
    return store.safe(found[0]) if found else None


def layers_of(shot, timeline):
    folder = timeline.clips / "layers" / shot.id
    return [(x["name"], first_file(folder, x["name"], VIDEOS + STILLS) or first_file(folder, x["name"] + ".占位", VIDEOS + STILLS), 0)
            for x in shot.layers]


def source_of(shot, timeline, from_layers=False):
    """返回 (种类, [(层名, 路径或 None, 起始帧)])。存混合镜时只看图层，不看上次存下的成片段。"""
    layers = layers_of(shot, timeline)
    if not from_layers:
        found = store.safe(SERIES / shot.file) if shot.file else first_file(timeline.clips, shot.id, VIDEOS + STILLS)
        if found:
            saved = (store.made_here(found) or {}).get("layers") if layers else None
            if saved and any(path and saved.get(name) != store.digest(path) for name, path, _ in layers):
                print(f"[kit] 提醒：{shot.id} 的图层比成片段新，用的还是旧的。要更新就重跑 ./make.sh comp {shot.id}")
            return "clip", [(shot.id, found, shot.offset if shot.file else 0)]
    if any(path for _, path, _ in layers):
        return "layers", layers
    return "card", []


def look_of(shot):
    return json.loads((KIT / "look.json").read_text("utf-8")).get(shot.id, {})


def voice_of(shot, kind, layers, chosen=None):
    """这一镜用谁的声音：默认取最底下那个有声音的层，通常是模型出的人物或环境。

    --voice 或 look.json 里的 "voice" 可以改成别的层名，写 none 就不要片段的声音。
    """
    chosen = chosen or look_of(shot).get("voice")
    if chosen == "none" or kind == "card":
        return None
    if kind == "clip":                # 整镜的片段只有一条音轨，选层是存它的时候定的
        chosen = None
    voiced = {name: path for name, path, _ in layers if path and path.suffix.lower() in VIDEOS and qc.probe(path)["audio"]}
    if chosen and chosen not in voiced:
        raise SystemExit(f"{shot.id} 的“{chosen}”没有声音可用，有声音的是：{'、'.join(voiced) or '无'}")
    return voiced[chosen] if chosen else next(iter(voiced.values()), None)


def check_clip(shot, path, offset, conform):
    """时间表说几帧就要有几帧，宁可报错也不悄悄补帧或变速。"""
    info = qc.probe(path)
    trouble = qc.color_trouble(path, info)
    if trouble:
        raise SystemExit(f"{shot.id}：{trouble}")
    if info["fps"] != shot.fps and not conform:
        raise SystemExit(f"{shot.id}：{path.name} 是 {float(info['fps']):g} fps，本集是 {shot.fps}。确认可以接受抽帧或补帧，再加 --conform")
    if not info["steady"] and not conform:
        raise SystemExit(f"{shot.id}：{path.name} 是可变帧率，直接取会让节奏和口型走样。加 --conform 按时间换算成恒定帧率")
    usable = math.floor(info["frames"] * shot.fps / info["fps"])
    if usable < offset + shot.frames:
        raise SystemExit(f"{shot.id}：{path.name} 只有 {usable} 帧，要用到第 {offset + shot.frames} 帧。补长片段，或回分镜改这一镜的时长")
    if info["width"] * shot.height != info["height"] * shot.width:
        print(f"[kit] 提醒：{path.name} 是 {info['width']}x{info['height']}，画幅不同，会裁掉多出来的边")
    return info


def layer_graph(shot, index, path, offset, conform, name):
    """一层的输入参数和滤镜。静帧做极缓推近，视频取准帧段；两者都铺满画面。"""
    w, h, n = shot.width, shot.height, shot.frames
    if path.suffix.lower() in STILLS:
        trouble = qc.color_trouble(path, qc.probe(path))
        if trouble:
            raise SystemExit(f"{shot.id}：{path.name} 不是 SDR 图片，请另存成 sRGB 的 PNG 或 JPG")
        # 先放大一倍再推，zoompan 按整像素取景，直接推会一格一格地抖
        motion = (f"scale={2 * w}:{2 * h}:force_original_aspect_ratio=increase,crop={2 * w}:{2 * h},"
                  f"zoompan=z='1+0.06*on/{n}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d={n}:s={w}x{h}:fps={shot.fps}")
        return ["-i", path], f"[{index}:v]{motion},format=gbrap,setsar=1[{name}]"
    # 片段自己写明是标清色彩就照它解读；没写的按高清算，如今的生成工具和手机多半如此
    matrix = "bt601" if check_clip(shot, path, offset, conform)["matrix"] in ("smpte170m", "bt470bg") else "bt709"
    rate = f"fps={shot.fps}," if conform else ""
    return ["-i", path], (f"[{index}:v]{rate}trim=start_frame={offset}:end_frame={offset + n},setpts=N/{shot.fps}/TB,"
                          f"scale={w}:{h}:force_original_aspect_ratio=increase:in_color_matrix={matrix}:flags=lanczos,crop={w}:{h},format=gbrap,setsar=1[{name}]")


def picture(shot, kind, layers, a, folder):
    """整镜画面的输入与滤镜，输出标签 [pic]。"""
    w, h, seconds = shot.width, shot.height, shot.frames / shot.fps
    if kind == "card":
        card = folder / f"{shot.id}-card.png"
        draw_card(shot, card, pick_font(a.font))
        # 底边一条走动的进度条：看样片时知道这一镜还剩多久，也证明画面没有卡住
        bar = max(h // 160, 4)
        return (["-loop", 1, "-framerate", shot.fps, "-i", card, "-f", "lavfi", "-i", f"color=0xc9a36b:s={w}x{bar}:r={shot.fps}"],
                f"[0:v]format=gbrp[c];[c][1:v]overlay=x='-W+W*t/{seconds}':y=H-h:shortest=1,format=gbrp[pic]", 2)
    inputs, graph, count, below = [], [], 0, None
    for number, (name, path, offset) in enumerate(layers):
        if path is None:
            if number:
                print(f"[kit] 提醒：{shot.id} 缺“{name}”层，先不叠")
                continue
            print(f"[kit] 提醒：{shot.id} 缺最底层“{name}”，先垫一块灰板")
            inputs += ["-f", "lavfi", "-i", f"gradients=s={w}x{h}:r={shot.fps}:c0=0x4a4d52:c1=0x24262a:x0=0:y0=0:x1=0:y1={h}:speed=0.00001"]
            graph.append(f"[{count}:v]format=gbrap,setsar=1[l{number}]")
        else:
            args, chain = layer_graph(shot, count, path, offset, a.conform, f"l{number}")
            inputs += args
            graph.append(chain)
        count += 1
        if below is None:
            below = f"l{number}"
        else:
            graph.append(f"[{below}][l{number}]overlay=format=gbrp:alpha=straight:eof_action=repeat[m{number}]")
            below = f"m{number}"
    graph.append(f"[{below}]format=gbrp[pic]")
    return inputs, ";".join(graph), count


@functools.lru_cache(maxsize=None)
def tool_marks():
    """换了 ffmpeg 或 Pillow，压出来的东西可能不同，也算配方的一部分。"""
    try:
        import PIL
        pillow = PIL.__version__
    except ImportError:
        pillow = None
    return [subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True).stdout.splitlines()[0], pillow]


def stamp(path):
    return [str(path), path.stat().st_size, path.stat().st_mtime_ns] if path else None


def build_shot(shot, timeline, a, grain, subs, crf, from_layers=False, voiced=True):
    """出一镜的中间片段（没有声音）。返回 (路径, 报告行)。内容没变就直接用上次的。

    voiced=False：这次用不到片段自带的声音，选层设置失效了也不拦。
    """
    kind, layers = source_of(shot, timeline, from_layers)
    captions = cues(shot) if subs and kind != "card" else []      # 卡片上已经写了台词
    font = pick_font(a.font) if captions or kind == "card" else None
    recipe = [[Path(f).read_text("utf-8") for f in (__file__, qc.__file__)], repr(shot), kind, [[n, stamp(p), o] for n, p, o in layers],
              captions, grain, crf, a.conform, stamp(Path(font)) if font else None, tool_marks()]
    # 文件名就是配方的指纹。改了字幕、素材、编码参数或本脚本，名字就变，旧片段没有机会混进来
    key = hashlib.sha256(json.dumps(recipe, ensure_ascii=False).encode()).hexdigest()[:16]
    folder = store.safe(WORK / timeline.ep, KIT)
    folder.mkdir(parents=True, exist_ok=True)
    target, note = folder / f"{shot.id}-{key}.mp4", folder / f"{shot.id}-{key}.json"
    voice = voice_of(shot, kind, layers, a.voice) if voiced else None
    fresh = dict(allow=look_of(shot).get("allow", []), voice=str(voice) if voice else None, voice_at=layers[0][2] / shot.fps if voice else 0)
    if target.exists() and note.exists():
        return target, {**json.loads(note.read_text("utf-8")), **fresh}

    with tempfile.TemporaryDirectory(dir=folder) as temporary:
        temporary = Path(temporary)
        inputs, graph, count = picture(shot, kind, layers, a, temporary)
        # 停帧必须在加颗粒之前查：颗粒每帧都不同，加完以后再死的画面也“在动”
        graph += ";[pic]freezedetect=n=-62dB:d=0.5,format=yuv444p"
        graph += f",noise=c0s={grain}:c0f=t+u[v0]" if grain and kind != "card" else "[v0]"
        for i, (start, end, text) in enumerate(captions):
            image = temporary / f"sub{i}.png"
            draw_subtitle(shot, text, image, font)
            inputs += ["-loop", 1, "-framerate", shot.fps, "-i", image]
            graph += f";[v{i}][{count + i}:v]overlay=format=yuv444:shortest=1:enable='between(n,{start},{end - 1})'[v{i + 1}]"
        graph += f";[v{len(captions)}]scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,{qc.BT709}[out]"
        partial = temporary / "shot.mp4"
        log = ffmpeg(*inputs, "-filter_complex", graph, "-map", "[out]", "-frames:v", shot.frames, "-r", shot.fps,
                     "-c:v", "libx264", "-preset", "veryfast" if kind == "card" else "medium", "-crf", crf,
                     "-profile:v", "high", "-g", shot.fps * 2, "-video_track_timescale", 90000, partial, log=True)
        got = qc.probe(partial)["frames"]
        if got != shot.frames:
            raise SystemExit(f"{shot.id}：出了 {got} 帧，应为 {shot.frames} 帧")
        row = dict(id=shot.id, source=kind, files=[str(p) for _, p, _ in layers if p],
                   missing=[n for n, p, _ in layers if p is None or ".占位" in p.name], freeze=qc.spans(log, "freeze", shot.fps, shot.frames))
        partial.replace(target)
        note.write_text(json.dumps(row, ensure_ascii=False), "utf-8")
    print(f"[kit] {shot.id} {({'clip': '成片段', 'layers': '现场叠层', 'card': '占位卡片'})[kind]} {shot.frames} 帧", flush=True)
    return target, {**row, **fresh}


def save_hybrid(shot, timeline, a):
    """从源图层叠出整镜，连声音一起存成片段。图层都还在，所以改了哪层都能原样再跑一遍。"""
    if not shot.layers:
        raise SystemExit(f"{shot.id} 不是混合镜，没有图层可叠")
    layers = layers_of(shot, timeline)
    missing = [name for name, path, _ in layers if path is None or ".占位" in path.name]
    if missing:
        raise SystemExit(f"{shot.id} 不存成片段：还缺真正的“{'、'.join(missing)}”层")
    target = timeline.clips / f"{shot.id}.mp4"
    store.may_write(target, a.overwrite)
    # 颗粒、字幕、底噪留到整集统一加；整集还要再压一次，这里压得轻一点
    made, row = build_shot(shot, timeline, a, 0, False, 12 if a.crf is None else a.crf, from_layers=True)
    partial = store.scratch(target.parent, ".mp4")
    voice = ["-i", row["voice"], "-filter_complex", f"[1:a]{voice_cut(shot, row)}[a]", "-map", "0:v", "-map", "[a]", "-c:a", "aac", "-b:a", "256k"] if row["voice"] else ["-map", "0:v"]
    ffmpeg("-i", made, *voice, "-c:v", "copy", "-movflags", "+faststart", partial)
    if qc.probe(partial)["frames"] != shot.frames or qc.probe(partial)["audio"] != bool(row["voice"]):
        raise SystemExit(f"{shot.id} 存出来的片段帧数或声音不对，没有替换旧文件")
    store.publish(partial, target, a.overwrite, layers={name: store.digest(path) for name, path, _ in layers}, voice=row["voice"])
    print(f"[kit] 声音：{Path(row['voice']).name if row['voice'] else '图层都没有声音，或选了 none'}\n[kit] → {target}")


# —— 声音 ——
RATE = 48000


def voice_cut(shot, row):
    """截出这一镜用的那段声音。比画面晚开始的照样晚，不够长就补静音，总长和画面分毫不差。"""
    samples = round(shot.frames * RATE / shot.fps)
    return (f"atrim=start={row['voice_at']},asetpts=PTS-{row['voice_at']}/TB,aresample={RATE}:first_pts=0,aformat=channel_layouts=stereo,"
            f"apad,atrim=end_sample={samples},asetpts=N/SR/TB")


def episode_mix(timeline, a):
    """整集混音：--mix 指定的，或 audio/ 里和集号同名的。没有就是 None。"""
    mix = Path(a.mix) if a.mix else first_file(SERIES / "production" / "audio", timeline.ep, (".wav", ".flac", ".m4a", ".mp3"))
    if mix and not mix.exists():
        raise SystemExit(f"没有混音文件 {mix}")
    return mix


def sound(timeline, rows, mix, target):
    """有整集混音就用混音；没有就铺一层很轻的底噪，再把片段自带的声音放到各自的位置。"""
    samples = round(timeline.frames * RATE / timeline.fps)
    exact = f"aresample={RATE},apad,atrim=end_sample={samples},asetpts=N/SR/TB"
    if mix:
        ffmpeg("-i", mix, "-af", exact, "-ac", 2, target)
        return f"混音 {mix.name}"
    inputs = ["-f", "lavfi", "-i", f"anoisesrc=r={RATE}:color=brown:amplitude=0.02:seed=7:d={timeline.frames / timeline.fps}"]
    graph, labels = ["[0:a]highpass=f=60,lowpass=f=900,volume=-24dB,aformat=channel_layouts=stereo[bed]"], ["[bed]"]
    heard = []
    for shot, row in zip(timeline.shots, rows):
        if not row["voice"]:
            continue
        i = len(labels)
        inputs += ["-i", row["voice"]]
        # 头尾各收 20 毫秒，切点才不会“啪”一声
        length = shot.frames / shot.fps
        graph.append(f"[{i}:a]{voice_cut(shot, row)},afade=t=in:d=0.02,afade=t=out:st={max(length - 0.02, 0)}:d=0.02,"
                     f"adelay={round(shot.frm / shot.fps * RATE)}S:all=1[a{i}]")
        labels.append(f"[a{i}]")
        heard.append(shot.id)
    graph.append(f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0:duration=longest,{exact}[out]")
    ffmpeg(*inputs, "-filter_complex", ";".join(graph), "-map", "[out]", target)
    return f"底噪 + {len(heard)} 段片段自带的声音" + (f"（{'、'.join(heard)}）" if heard else "")


def srt(timeline):
    clock = lambda f: "{:02d}:{:02d}:{:02d},{:03d}".format(*(lambda ms: (ms // 3600000, ms // 60000 % 60, ms // 1000 % 60, ms % 1000))(round(f * 1000 / timeline.fps)))
    rows = [(s.frm + a, s.frm + b, "\n".join(caption_lines(text))) for s in timeline.shots for a, b, text in cues(s)]
    return "\n".join(f"{i}\n{clock(a)} --> {clock(b)}\n{text}\n" for i, (a, b, text) in enumerate(rows, 1))


def save_episode(timeline, a):
    out = KIT / "out"
    passed, failed = ([out / f"{timeline.ep}{mark}{kind}" for kind in (".mp4", ".srt", ".json")] for mark in ("", "-未通过"))
    for path in passed:               # 先问合格版的位置能不能写，免得合成完才发现
        store.may_write(path, a.overwrite)
    crf = 16 if a.crf is None else a.crf
    mix = episode_mix(timeline, a)
    voiced = not mix and not a.mute_clips
    parts, rows = zip(*(build_shot(shot, timeline, a, a.grain, a.subs, crf, voiced=voiced) for shot in timeline.shots))
    folder = WORK / timeline.ep
    listing, audio, partial = store.scratch(folder, ".txt"), store.scratch(folder, ".wav"), store.scratch(out, ".mp4")
    # 清单和片段在同一个目录，只写文件名：绝对路径里若有引号，会被清单的语法截断
    listing.write_text("".join(f"file {part.name}\n" for part in parts), "utf-8")
    heard = sound(timeline, rows, mix, audio)
    # 各段编码参数完全一样，直接接起来就行，画面不再压第二遍
    ffmpeg("-f", "concat", "-i", listing, "-i", audio, "-map", "0:v", "-map", "1:a", "-c:v", "copy",
           "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", partial)
    report = dict(series=timeline.series, episode=timeline.episode, timeline=timeline.mark, video_sha256=store.digest(partial), sound=heard, shots=rows)
    print(f"[kit] 声音：{heard}", flush=True)
    problems = qc.check_episode(partial, report, timeline)
    # 没过质检的另起名字，上一次合格的成片留着
    target, captions, note = failed if problems else passed
    for path in (target, captions, note):
        store.may_write(path, a.overwrite)
    for path, text in ((captions, srt(timeline)), (note, json.dumps(report, ensure_ascii=False, indent=1))):
        draft = store.scratch(out, path.suffix)
        draft.write_text(text, "utf-8")
        store.publish(draft, path, a.overwrite)
    store.publish(partial, target, a.overwrite)
    if not problems:
        for path in failed:           # 只清掉本工程上次写的；作者放的、改过的都留着，--overwrite 也一样
            if store.made_here(path):
                path.unlink()
    for problem in problems:
        print(f"[kit] 问题：{problem}")
    print(f"[kit] {'不通过，%d 处' % len(problems) if problems else '通过'} → {target}")
    raise SystemExit(bool(problems))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--shot", help="只做这一镜")
    p.add_argument("--save", action="store_true", help="配合 --shot：从图层叠好，连声音存成 clips/ 下的成片段")
    p.add_argument("--voice", metavar="层名", help="配合 --shot：用哪一层的声音，none 为不要；整集的写在 look.json")
    p.add_argument("--subs", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument("--grain", type=int, default=5, help="全片统一的颗粒强度，0 为不加")
    p.add_argument("--conform", action="store_true", help="允许片段帧率不同或不恒定（会抽帧或补帧）")
    p.add_argument("--mix", help="整集混音文件")
    p.add_argument("--mute-clips", action="store_true", help="不用片段自带的声音")
    p.add_argument("--font", help="中文字体文件")
    p.add_argument("--crf", type=int, help="画质，越小越好；整集默认 16，存混合镜默认 12")
    p.add_argument("--overwrite", action="store_true", help="允许盖掉不是本工程生成的同名文件")
    a = p.parse_args()
    if (a.save or a.voice) and not a.shot:
        p.error("--save 和 --voice 要配合 --shot")
    timeline = Timeline()
    if not a.shot:
        save_episode(timeline, a)
    shot = timeline.shot(a.shot)
    if a.save:
        save_hybrid(shot, timeline, a)
    else:
        print(f"[kit] → {build_shot(shot, timeline, a, a.grain, a.subs, 16 if a.crf is None else a.crf, voiced=False)[0]}")


if __name__ == "__main__":
    main()
