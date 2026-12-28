"""在 Colab 机器上跑的那一半，由 colab_render.py 上传和调用，不要在本机运行。

/content/s 对应 drama/<series>，目录关系和本机一样，工程里的脚本直接能跑。唯一的改动是打开 GPU 降噪，
只改这边的副本，见 denoise_on_gpu。
"""
import glob
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import time
from pathlib import Path

HOME = Path("/content")
SERIES = HOME / "s"
KIT = SERIES / "production" / "kit"
BLENDER = HOME / "blender" / "blender"
STATUS, FINAL, LOG = HOME / "status.json", HOME / "final.json", HOME / "work.log"
FRAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*/\d{4}\.exr")
LIBS = "libxrender1 libxi6 libxkbcommon0 libsm6 libgl1 libegl1 libxxf86vm1 libxfixes3"      # Colab 没带，Blender 启动要


def write(path, data):
    draft = Path(f"{path}.tmp")
    draft.write_text(json.dumps(data, ensure_ascii=False))
    draft.replace(path)


def read(path, other):
    return json.loads(Path(path).read_text()) if Path(path).exists() else other


def digest(path):
    with open(path, "rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def crew():
    """干活的那一组进程里还活着的：总控、make.sh、Blender、查帧、调色、编码都在同一组。"""
    group = read(HOME / "crew.json", 0)
    rows = subprocess.run(["ps", "-e", "-o", "pgid=", "-o", "pid=", "-o", "stat="], capture_output=True, text=True).stdout.split("\n")
    return [row.split()[1] for row in rows if group and row.split()[:1] == [str(group)] and not row.split()[2].startswith("Z")]


def stop():
    """整组一起停，确认停干净才往下走。只杀总控的话，它开的调色、编码会接着写同一批文件。"""
    group = read(HOME / "crew.json", 0)
    for _ in range(20):
        if not crew():
            break
        try:
            os.killpg(group, signal.SIGKILL)
        except ProcessLookupError:
            break
        time.sleep(0.5)
    else:
        raise SystemExit("上一轮的进程停不下来")
    subprocess.run(["pkill", "-x", "blender"])      # 对指纹时被打断留下的，不在那一组里


def blender(shot, *args, hold=False):
    """直接叫 render.py。hold=True：借用工程的让路机制，只搭场景、写指纹，一帧不画。"""
    flag = KIT / "renders" / "HOLD"
    flag.parent.mkdir(exist_ok=True)
    flag.touch() if hold else flag.unlink(missing_ok=True)
    try:
        with open(LOG, "a") as log:
            return subprocess.run([BLENDER, "-b", "--factory-startup", "--python-exit-code", "1", "-P", "render.py", "--", shot, *args],
                                  cwd=KIT, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL).returncode
    finally:
        if hold:
            flag.unlink(missing_ok=True)


def denoise_on_gpu():
    """Blender 默认用 CPU 降噪。Colab 只有 2 个核，不改的话降噪比渲染慢十几倍：同一帧实测 43 秒对 2.5 秒。"""
    path = KIT / "render.py"
    code = path.read_text("utf-8")
    if "denoising_use_gpu" in code:
        return True
    code, count = re.subn(r"^( *)(\w+)\.use_denoising\b.*$", r"\g<0>\n\1\2.denoising_use_gpu = True", code, count=1, flags=re.M)
    path.write_text(code, "utf-8")
    return count == 1


def setup(version):
    """软件每台机器只装一次；工程文件每次都换成刚上传的，已经画好的帧留着，新旧由工程自己的指纹判断。"""
    stop()
    os.chdir(HOME)
    if not Path("blender.ok").exists() or Path("blender.ok").read_text() != version:
        Path("blender.ok").unlink(missing_ok=True)
        libs = subprocess.Popen(f"apt-get update -qq; apt-get install -y -qq {LIBS}", shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        series = version.rsplit(".", 1)[0]
        subprocess.run(["curl", "-sSfL", "--retry", "3", "-o", "b.txz", f"https://download.blender.org/release/Blender{series}/blender-{version}-linux-x64.tar.xz"], check=True)
        shutil.rmtree("blender", ignore_errors=True)
        Path("blender").mkdir()
        subprocess.run(["tar", "xf", "b.txz", "-C", "blender", "--strip-components=1"], check=True)
        Path("b.txz").unlink()
        libs.wait()
        Path("blender.ok").write_text(version)
    KIT.mkdir(parents=True, exist_ok=True)
    for item in KIT.iterdir():
        if item.name not in ("renders", ".venv"):
            shutil.rmtree(item) if item.is_dir() else item.unlink()
    with tarfile.open("kit.tgz") as bundle:
        bundle.extractall(SERIES, filter="data")
    wanted = (KIT / "requirements.txt").read_text()
    if not Path("venv.ok").exists() or Path("venv.ok").read_text() != wanted:
        # Colab 的 python3 常缺 ensurepip，make.sh setup 会失败；它自带 uv，用 uv 建出同样的 .venv
        shutil.rmtree(KIT / ".venv", ignore_errors=True)
        subprocess.run("uv venv -q --python python3 .venv && uv pip install -q --python .venv/bin/python -r requirements.txt", shell=True, cwd=KIT, check=True)
        Path("venv.ok").write_text(wanted)
    LOG.unlink(missing_ok=True)
    STATUS.unlink(missing_ok=True)
    FINAL.unlink(missing_ok=True)
    return dict(fast=denoise_on_gpu(), gpu=subprocess.run("nvidia-smi --query-gpu=name --format=csv,noheader", shell=True, capture_output=True, text=True).stdout.strip())


def folder(ep, shot):
    return KIT / "renders" / ep / "final" / shot


def probe(path):
    """正式开画之前先拿到每个镜头的指纹，本机据此决定旧帧能不能接着用。"""
    plan, found = json.loads(Path(path).read_text()), {}
    for job in plan["jobs"]:
        code = blender(job["shot"], "--quality", "final", *job["args"], "--frames", "0", hold=True)
        record = folder(plan["ep"], job["shot"]) / "render.json"
        if code not in (0, 75) or not record.exists():
            return dict(error=f"{job['shot']} 在 Colab 上搭不起场景：\n" + LOG.read_text(errors="ignore")[-1200:])
        found[job["shot"]] = json.loads(record.read_text())
    return dict(found=found)


def start(path):
    """path 里的计划：{ep, trial, jobs: [{shot, args, key, frames: [要画的帧], count}]}"""
    stop()
    plan = json.loads(Path(path).read_text())
    for job in plan["jobs"]:              # 工程的指纹不看 shots/ 以外引用的文件；机器没换过时，旧帧要靠这个认出来
        out = folder(plan["ep"], job["shot"])
        mark = out / "colab.key"
        if not mark.exists() or mark.read_text() != job["key"]:
            for old in out.glob("*.exr"):
                old.unlink()
            out.mkdir(parents=True, exist_ok=True)
            mark.write_text(job["key"])
    write(HOME / "plan.json", plan)
    LOG.unlink(missing_ok=True)       # 查指纹时的日志不再有用
    write(STATUS, {job["shot"]: "排队" for job in plan["jobs"]})
    boss = subprocess.Popen([sys.executable, str(HOME / "colab_vm.py"), "work"], stdout=open(HOME / "work.out", "a"), stderr=subprocess.STDOUT,
                            stdin=subprocess.DEVNULL, start_new_session=True)
    write(HOME / "crew.json", boss.pid)
    return dict(ok=True)


def work(_=None):
    plan, status, final = json.loads((HOME / "plan.json").read_text()), read(STATUS, {}), {}

    def mark(shot, what):
        status[shot] = what
        write(STATUS, status)

    for job in plan["jobs"]:
        shot, args = job["shot"], ["--quality", "final", *job["args"]]
        out = folder(plan["ep"], shot)
        if job["frames"]:
            seen = LOG.stat().st_size if LOG.exists() else 0
            if plan["trial"]:             # 要的是用时，画过也重画
                for number in job["frames"]:
                    (out / f"{number:04d}.exr").unlink(missing_ok=True)
            mark(shot, "渲染")
            if blender(shot, *args, "--frames", ",".join(map(str, job["frames"]))):
                mark(shot, "失败")
                continue
        if plan["trial"]:
            spent = sorted(float(x) for x in re.findall(rf"^\[kit\] {shot} 第 \d+ 帧 ([\d.]+) 秒", LOG.read_bytes()[seen:].decode(errors="ignore"), re.M))
            sizes = [(out / f"{number:04d}.exr").stat().st_size for number in job["frames"]]
            final[shot] = dict(quote=dict(seconds=spent[len(spent) // 2], megabytes=sum(sizes) / len(sizes) / 1e6) if spent else None)
            write(FINAL, final)
            mark(shot, "完成")
            continue
        # 上一台机器画好的帧由本机传回来，到齐了才查帧、调色
        mark(shot, "等帧")
        while len(list(out.glob("[0-9][0-9][0-9][0-9].exr"))) < job["count"]:
            time.sleep(2)
        mark(shot, "调色")
        with open(LOG, "a") as log:       # 就是工程自己的正式流程：补缺帧 → 查坏帧 → 坏的重画 → 调色出片
            code = subprocess.run(["bash", "make.sh", "final", shot, *job["args"]], cwd=KIT, stdout=log, stderr=subprocess.STDOUT,
                                  stdin=subprocess.DEVNULL, env=dict(os.environ, BLENDER=str(BLENDER))).returncode
        if code:
            mark(shot, "失败")
            continue
        # 查帧时坏的那几帧重画过。报出每一帧的内容指纹，本机照着换，不靠文件大小猜
        clips = SERIES / "production" / "clips"
        made = [p for p in (*clips.glob(f"*/{shot}.mp4"), *clips.glob(f"*/layers/{shot}/*")) if p.suffix in (".mp4", ".mov") and not p.name.startswith("writing-")]
        final[shot] = dict(frames={p.stem: digest(p) for p in sorted(out.glob("[0-9][0-9][0-9][0-9].exr"))}, clips={str(p.relative_to(SERIES)): digest(p) for p in made})
        write(FINAL, final)
        mark(shot, "完成")


def state(ep):
    frames = {}
    for path in glob.glob(str(KIT / "renders" / ep / "final" / "*" / "[0-9][0-9][0-9][0-9].exr")):
        shot, name = path.split("/")[-2:]
        if "~" not in shot:
            frames.setdefault(shot, {})[name[:4]] = os.path.getsize(path)
    log = LOG.read_text(errors="ignore") if LOG.exists() else ""
    return dict(status=read(STATUS, {}), frames=frames, working=bool(crew()),
                final=read(FINAL, {}), said=[line for line in log.splitlines() if line.startswith("[kit]")][-1:], tail=log[-900:])


def unpack(ep):
    """/content/in.tar：<镜号>/<帧号>.exr。先解到旁边再逐个改名，正在数帧的进程看不到半张图。"""
    box, count = HOME / "in", 0
    shutil.rmtree(box, ignore_errors=True)
    with tarfile.open(HOME / "in.tar") as bundle:
        if not all(item.isreg() and FRAME.fullmatch(item.name) for item in bundle.getmembers()):
            raise SystemExit("包里有不该有的东西，没有解开")
        bundle.extractall(box, filter="data")
    (HOME / "in.tar").unlink()
    for path in box.glob("*/*.exr"):
        target = folder(ep, path.parent.name) / path.name
        target.parent.mkdir(parents=True, exist_ok=True)
        path.replace(target)
        count += 1
    return dict(count=count)


def pack(path):
    ask = json.loads(Path(path).read_text())
    with tarfile.open(HOME / "out.tar", "w") as bundle:
        for name in ask["names"]:
            if not FRAME.fullmatch(name):
                raise SystemExit(f"不认识的文件名 {name}")
            bundle.add(KIT / "renders" / ask["ep"] / "final" / name, name)
    return dict(sha256=digest(HOME / "out.tar"))


if __name__ == "__main__":
    print("@@J" + json.dumps(globals()[sys.argv[1]](*sys.argv[2:])))
