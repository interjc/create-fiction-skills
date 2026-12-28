#!/usr/bin/env python3
"""把代码镜头的正式渲染、查帧、调色出片交给 Google Colab 的 GPU。本机只打包和传文件。

    python3 colab/colab_render.py SH010 --list           只列出会上传哪些文件，不联网
    python3 colab/colab_render.py SH010 --trial          试渲 3 帧，报出整镜要多久、花多少
    python3 colab/colab_render.py SH010 SH020@16         正式渲染，@16 是这一镜的采样数
    python3 colab/colab_render.py SH010 --replace        代码改过，或本机渲过同一镜：旧帧改名留着，重新渲

结果和 ./make.sh final 一样：EXR 在 renders/，成片段在 ../clips/（混合镜在 layers/），之后可以照常只重跑调色。
中断后重跑同一条命令，只补缺的帧；Colab 断线会自动换一台接着画。正常结束、出错、Ctrl-C 都会关掉会话。
只有本进程被强杀或断电时关不掉，会话会继续计费：重跑同一条命令接上，或 colab stop -s fiction-render
"""
import argparse
import ast
import contextlib
import hashlib
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(KIT))
NAME = "fiction-render"
BACKEND = "OPTIX"
BATCH = 120 << 20                     # 每包约 120 MB：断一次最多白传这么多
SPARE = 3 << 30                       # 本机磁盘至少留 3 GB
SETTLE = 10 * 60                      # 申请没有下落时，至少过这么久才允许再申请
QUIET = 20 * 60                       # 这么久没有任何动静就当它卡死
NEEDED = ["render.py", "timeline.py", "store.py", "exr.py", "qc.py", "grade.py", "make.sh", "requirements.txt", "look.json", "timeline.json"]
LATER = {"timeline.json", "qc.py", "exr.py", "grade.py", "make.sh", "requirements.txt", "look.json"}      # 改了不用重渲；时间表由工程的指纹管
BOX = KIT / "renders" / ".colab-render"            # 本脚本自己的角落：临时文件、成片段的登记
HOUSE = Path.home() / ".cache" / "fiction-colab-render"      # 会话名是全账号共用的，锁和“开着会话”的记号也放在各书之外
LOCAL_PATH = re.compile(r"^(/System/|/Library/|/Users/|/Applications/|/opt/|/home/|~/|[A-Za-z]:[\\/])")


def say(*words):
    print(time.strftime("%H:%M:%S"), *words, flush=True)


def options():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("shots", nargs="+", metavar="镜号[@采样数]")
    p.add_argument("--list", action="store_true", help="只列出会上传的文件")
    p.add_argument("--trial", action="store_true", help="只试渲头、中、尾 3 帧，估时间和费用")
    p.add_argument("--replace", action="store_true", help="旧帧对不上时，改名留着，重新渲")
    p.add_argument("--overwrite", action="store_true", help="允许盖掉不是本工程生成的同名成片段")
    p.add_argument("--gpu", default="T4", choices=["T4", "L4", "G4", "A100", "H100"])
    p.add_argument("--blender", default="5.3.0", help="Colab 上装哪个版本，要和本机看样时用的一致")
    p.add_argument("--max-hours", type=float, default=10)
    p.add_argument("--keep", action="store_true", help="结束后不关会话，会一直计费")
    a = p.parse_args()
    if not (math.isfinite(a.max_hours) and a.max_hours > 0):
        p.error("--max-hours 要是大于 0 的数")
    if not re.fullmatch(r"\d+\.\d+\.\d+", a.blender):
        p.error("--blender 要写成 5.3.0 这样")
    a.jobs = {}
    for item in a.shots:
        found = re.fullmatch(r"([A-Za-z0-9][A-Za-z0-9_-]*)(?:@([1-9]\d*))?", item) or p.error(f"看不懂 {item}")
        a.jobs[found[1]] = ["--device", BACKEND.lower(), *(["--spp", found[2]] if found[2] else [])]
    return a


def sha256(path, _known={}):
    """文件内容指纹。没变过的不重算：EXR 一镜就有一两 GB。"""
    info = path.stat()
    key = (str(path), info.st_size, info.st_mtime_ns)
    if key not in _known:
        with open(path, "rb") as file:
            _known[key] = hashlib.file_digest(file, "sha256").hexdigest()
    return _known[key]


class Clock:
    end = math.inf                    # 到点就停，正在传的、正在装的也不多等


def colab(*args, inp=None, timeout=120):
    # CLI 自己的重试会让一次“没有空闲 GPU”卡上三分钟，关掉，由这里来等
    env = dict(os.environ, COLAB_CLI_ASSIGN_RETRIES="0")
    try:
        done = subprocess.run(["colab", *map(str, args)], input=inp, capture_output=True, text=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return False, "没有在时限内回应"
    return done.returncode == 0, done.stdout + done.stderr


def machines(tries=1):
    """账号下开着的机器 {编号: 会话名}。问不到就返回 None，绝不当成“一台都没有”。"""
    for left in reversed(range(tries)):
        ok, text = colab("sessions", timeout=60)
        rows = re.findall(r"^\[([^\]]+)\] (\S+) \|", text, re.M)
        if ok and (rows or "No active sessions" in text):
            return {number: name for name, number in rows}
        if left:
            time.sleep(8)
    return None


def left_time(wanted):
    remaining = Clock.end - time.time()
    if remaining <= 0:
        raise SystemExit("到了 --max-hours 的上限，先停。画好的都在，重跑同一条命令接着来")
    return min(wanted, remaining + 1)


def fetch(name, to, timeout):
    return colab("download", "-s", NAME, name, to, timeout=left_time(timeout))[0]


def upload(path, to):
    return colab("upload", "-s", NAME, path, to, timeout=left_time(600))[0]


def remote(what, arg=None, timeout=90):
    """在 Colab 上运行 colab_vm.py 的一个函数；没正常回答就返回 None。"""
    command = ["python3", "/content/colab_vm.py", what, *([arg] if arg else [])]
    code = (f"import subprocess\nr = subprocess.run({command!r}, capture_output=True, text=True)\n"
            "print(r.stdout if '@@J' in r.stdout else '@@E' + r.stderr[-700:])")
    _, text = colab("exec", "-s", NAME, "--timeout", timeout, inp=code, timeout=left_time(timeout + 30))
    try:
        return json.loads(re.search(r"@@J(.*)", text)[1])
    except (TypeError, ValueError):
        say(f"{what} 没有结果：{text.split('@@E')[-1].strip()[-500:]}")


def send_json(data, to):
    with tempfile.TemporaryDirectory() as box:
        path = Path(box) / "data.json"
        path.write_text(json.dumps(data))
        return upload(path, to)


class Lease:
    """“可能有机器在计费”的记号，跨进程、跨重启都在，只有确认没有了才擦掉。

    asked：什么时候申请的；before：申请之前就有的机器，好认出迟到的那一台；refused：对方明确说没给；
    machine：认下的机器编号。会话名只记在本机，CLI 看不到机器一次就会把名字忘掉，编号才靠得住。
    """
    path = HOUSE / "open"

    def write(**data):
        draft = HOUSE / "open.tmp"
        draft.write_text(json.dumps(data))
        draft.replace(Lease.path)

    def read():
        return load_json(Lease.path) if Lease.path.exists() else {}


WHERE = "到 Colab 网页的“管理会话”里看一眼，多出来的关掉"


def adopt(now):
    """清单里有没有我们的机器。有就认下；有一台说不清是谁的，停下来。"""
    lease = Lease.read()
    mine = [number for number, name in now.items() if name == NAME]
    if lease.get("machine") in now and not mine:
        raise SystemExit(f"机器 {lease['machine']} 还开着，但本机丢了它的会话名，用不了也关不掉。{WHERE}，再重跑")
    if "before" in lease and (extra := [number for number in now if number not in lease["before"] and number not in mine]):
        raise SystemExit(f"多了一台不是本脚本登记的机器：{'、'.join(extra)}。它可能在计费。{WHERE}，再重跑")
    if mine:
        Lease.write(machine=mine[0])
    return bool(mine)


def rent(gpu):
    """开一台机器。只有明确被拒绝才会再申请：回执丢了、清单更新慢，机器都可能已经在计费，再申请就是两台。"""
    for wait in (20, 40, 60, 80, 0):
        left_time(1)
        seen = set()                  # 两次里见过的都算原来就有，免得把作者自己开着的笔记本当成多出来的
        for _ in range(2):            # 连着两次都没有，才算真的没有：清单偶尔会漏
            before = machines(3)
            if before is None:
                raise SystemExit("问不到账号下有没有开着的会话，没有申请新的。检查网络和登录（colab sessions）后重跑")
            if adopt(before):
                return
            seen |= set(before)
            time.sleep(3)
        lease = Lease.read()
        if "asked" in lease and not lease.get("refused") and time.time() - lease["asked"] < SETTLE:
            raise SystemExit(f"上一次申请还没有下落，现在再申请可能变成两台。{WHERE}；{SETTLE // 60} 分钟后再重跑")
        say(f"申请 {gpu}")
        known = lease["before"] if lease.get("refused") else sorted(seen)       # 被拒绝过也接着盯：说没给，偶尔其实给了
        Lease.write(asked=time.time(), before=known)
        ok, text = colab("new", "-s", NAME, "--gpu", gpu, timeout=240)
        refused = not ok and re.search(r"Service Unavailable|TooManyAssignments|[Rr]efused|[Qq]uota|Bad Request|Forbidden|Unauthorized", text)
        for _ in range(2 if refused else 8):
            after = machines(5)
            if after is None:
                raise SystemExit("申请之后问不到结果，不敢再申请。运行 colab sessions 看有没有开成，开着就重跑同一条命令接上")
            if adopt(after):
                return
            time.sleep(6)
        why = (re.findall(r"[^\n]*(?:Error|Unavailable|[Rr]efused|quota)[^\n]*", text) or [text.strip() or "原因不明"])[-1].strip()[-160:]
        if not refused:
            raise SystemExit(f"申请{'说是成功了' if ok else '没有得到明确答复'}，清单里却一直没有这台机器（{why}）。不敢再申请")
        Lease.write(asked=time.time(), before=known, refused=True)
        say("没申请到：", why)
        time.sleep(min(wait, max(Clock.end - time.time(), 0)))
    raise SystemExit(f"Colab 现在没有空闲的 {gpu}，没有开成机器。换个 --gpu，过一阵再试，或在本机渲")


def close():
    """关会话，直到清单里连着两次都没有它。关的过程中不再理会 Ctrl-C。"""
    for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(number, signal.SIG_IGN)
    lease, gone = Lease.read(), 0
    unseen = "machine" not in lease and not lease.get("refused")
    for _ in range(6):                # 先关再对清单；stop 对不存在的会话也报成功，不能拿它当证据
        colab("stop", "-s", NAME)
        time.sleep(3)
        now = machines()
        ours = None if now is None else [number for number, name in now.items() if name == NAME or number == lease.get("machine")
                                         or "before" in lease and number not in lease["before"]]
        gone = gone + 1 if ours == [] else 0
        if ours and not any(now[number] == NAME for number in ours):
            say(f"注意：机器 {'、'.join(ours)} 还开着，但它没有登记在本脚本名下，从这里关不掉，可能在计费。{WHERE}")
            return False
        if gone == 2:
            if unseen:                # 从没见过的机器，清单里没有不能说明它不在
                say(f"注意：申请过一台机器，但一直没在清单里见到它，没法确认有没有开成。{WHERE}")
                return False
            Lease.path.unlink(missing_ok=True)
            say("没有开成机器，也没有会话开着" if lease.get("refused") else "会话已关闭")
            return True
    say(f"注意：没能确认会话已关闭，它可能还在计费。运行 colab sessions 查看，用 colab stop -s {NAME} 关掉")
    return False


# —— 开工前在本机就能查的 ——
def modules_of(*names):
    """这几个模块，和它们用到的工程内文件：{路径: 语法树}。只认真正写了 import 的，不把整个目录带上。"""
    seen, queue = {}, [(root, name.split(".")) for name in names for root in (KIT / "shots", KIT)]
    while queue:
        root, parts = queue.pop()
        steps = [root.joinpath(*parts[:i]) / "__init__.py" for i in range(1, len(parts) + 1)]
        for path in [*steps, root.joinpath(*parts).with_suffix(".py")]:
            if path in seen or not path.is_file():
                continue
            tree = seen[path] = ast.parse(path.read_text("utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    wanted, roots = [alias.name.split(".") for alias in node.names], (KIT / "shots", KIT)
                elif isinstance(node, ast.ImportFrom):
                    base = node.module.split(".") if node.module else []
                    wanted = [base] * bool(base) + [[*base, alias.name] for alias in node.names if alias.name != "*"]
                    roots = (path.parents[node.level - 1],) if node.level else (KIT / "shots", KIT)
                else:
                    continue
                queue += [(place, name) for place in roots for name in wanted]
    return seen


def constant(tree, name, other):
    """镜头文件最外层写的常量；写成算式的读不出来，返回 None。"""
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(target, "id", None) == name for target in node.targets):
            try:
                return ast.literal_eval(node.value)
            except ValueError:
                return None
    return other


def inspect(shot):
    """返回 (要上传的文件, 是不是透明底)。用了只有本机才有的路径就停下，免得花钱渲出缺字体、缺贴图的画面。"""
    trees = modules_of(shot)
    main = KIT / "shots" / f"{shot}.py"
    if main not in trees:
        raise SystemExit(f"没有 shots/{shot}.py")
    for path, tree in trees.items():
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and LOCAL_PATH.match(node.value):
                raise SystemExit(f"{path.name} 第 {node.lineno} 行用了本机路径 {node.value}，Colab 上没有。"
                                 "把文件放进工程的 assets/（字体先核对许可允不允许），改成相对路径并写进 DEPENDS")
    declared = constant(trees[main], "DEPENDS", [])
    if declared is None:
        raise SystemExit(f"{shot}.py 的 DEPENDS 要写成普通的字符串列表，才知道该上传哪些文件")
    return [*trees, *(KIT / name for name in declared)], constant(trees[main], "ALPHA", False)


def tidy_box():
    """自己的角落。里面有记号才认作自己的；上次被强杀留下的半包从这里清，别处的目录一概不碰。"""
    import store
    store.safe(BOX, KIT)
    flag = BOX / "这里归-colab_render-管"
    if BOX.exists() and not flag.is_file():
        raise SystemExit(f"{BOX} 不是本脚本建的，没有动它。把它改个名再来")
    BOX.mkdir(parents=True, exist_ok=True)
    flag.touch()
    for item in BOX.glob("tmp-*"):
        shutil.rmtree(item) if item.is_dir() and not item.is_symlink() else item.unlink()


def scratch():
    return tempfile.TemporaryDirectory(prefix="tmp-", dir=BOX)


def open_folder(path):
    """打开目录本身，之后都用这个句柄写。最后一级是链接就不开；上面几级由 store.safe 当场再查一遍。"""
    import store
    return os.open(store.safe(path, KIT), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)


def save_json(name, data, handle):
    """先在自己的角落写完，再换进已经打开的那个目录：不会写到一半，也不会顺着别人放的链接写出去。"""
    with scratch() as box:
        draft = Path(box) / name
        draft.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
        os.replace(draft, name, dst_dir_fd=handle)


def load_json(path):
    try:
        return json.loads(path.read_text("utf-8"))
    except (FileNotFoundError, ValueError):           # 写坏的当作没有
        return {}


class Receipts:
    """成片段换上去之前先记一笔它的指纹。登记到一半被杀，下次认得出是自己的；和帧目录分开放，挪旧帧时不会丢。"""

    def of(target):
        return load_json(BOX / "clips.json").get(str(target.relative_to(KIT.parent)))

    def add(target, mark):
        handle = open_folder(BOX)
        save_json("clips.json", {**load_json(BOX / "clips.json"), str(target.relative_to(KIT.parent)): mark}, handle)
        os.close(handle)


@contextlib.contextmanager
def kit_lock():
    """工程的渲染锁。拿着它，本机的 render.py 就不会开始，也就不会换掉帧目录；拿不到抛 BlockingIOError。"""
    import fcntl
    with open(Path(tempfile.gettempdir()) / "fiction-shot-kit.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


class Shot:
    """一个镜头在本机这一侧的样子。"""

    def __init__(self, spec, timeline, args, store):
        self.id, self.count, self.layers, self.args, self.store = spec.id, spec.frames, spec.layers, args, store
        self.folder = store.safe(KIT / "renders" / timeline.ep / "final" / spec.id, KIT)
        self.clips = timeline.clips
        self.done, self.failed, self.fingerprint = False, False, None
        self.partial = None
        self.key = self.look = None   # 渲染用到的东西、连同调色用到的东西，开工时定下，中途改文件不影响

    @property
    def samples(self):
        return sorted({round(i * (self.count - 1) / 2) for i in range(3)})

    def frames(self):
        return {p.stem: p for p in self.folder.glob("[0-9][0-9][0-9][0-9].exr")}

    def read(self, name):
        return load_json(self.folder / name)

    def missing(self):
        have = self.frames()
        return [f for f in range(self.count) if f"{f:04d}" not in have]

    def same(self, fingerprint):
        """本机的帧是不是同一版画的。工程的指纹只看 shots/ 里的代码，别处引用的文件靠 key。"""
        return self.read("render.json").get("fingerprint") == fingerprint and self.read("colab.json").get("key") == self.key

    def target(self, alpha):
        """成片段放哪，规则和 grade.py 一样。"""
        if not self.layers and not alpha:
            return self.clips / f"{self.id}.mp4"
        code = [layer["name"] for layer in self.layers if layer["route"] == "code"]
        if len(code) != 1:
            raise SystemExit(f"{self.id} 在制作单里有 {len(code)} 个代码层，要恰好 1 个才知道渲的是哪层")
        if code[0] != Path(code[0]).name or code[0].startswith("."):
            raise SystemExit(f"层名 {code[0]} 不能当文件名用")
        return self.clips / "layers" / self.id / f"{code[0]}{'.mov' if alpha else '.mp4'}"

    def ours(self, target):
        return target.is_file() and Receipts.of(target) == sha256(target)

    def check_target(self, alpha, overwrite):
        target = self.target(alpha)
        self.store.may_write(target, overwrite or self.ours(target))

    def settled(self):
        """上次就是用这套文件、参数做完的，而且帧和成片段一个字节都没变。"""
        note, record = self.read("colab.json"), self.read("render.json")
        if note.get("look") != self.look or not note.get("frames") or note.get("fingerprint") != record.get("fingerprint"):
            return False
        clip, have = self.target(record["alpha"]), self.frames()
        return (len(note["frames"]) == self.count and set(have) == set(note["frames"]) and bool(self.store.made_here(clip))
                and note["clip"] == sha256(clip) and all(sha256(have[name]) == mark for name, mark in note["frames"].items()))

    def quoted(self):
        """试渲过，报价还对得上，那 3 帧也在。"""
        note = self.read("colab.json")
        return bool(note.get("quote")) and self.same(note.get("fingerprint")) and {f"{f:04d}" for f in self.samples} <= set(self.frames())

    def park(self):
        old = self.read("render.json").get("fingerprint", "unknown")
        aside = self.folder.with_name(f"{self.id}~{old}-{int(time.time())}")
        self.folder.rename(aside)
        say(f"{self.id} 的旧帧挪到 {aside.name}")

    @contextlib.contextmanager
    def hold(self, alone=False):
        """抓住帧目录本身，确认还是这一轮的那个，再动它。作者可能正好在本机跑 final，把目录换成了另一套帧。

        alone：还要拿到工程的渲染锁，保证这期间本机没有渲染在换目录；拿不到就抛 BlockingIOError，等会儿再来。
        收单帧不需要：帧是照句柄写的，目录被挪走也只会跟着走，不会落进新目录。
        """
        with kit_lock() if alone else contextlib.nullcontext():
            handle = open_folder(self.folder)
            try:
                try:
                    with open(os.open("render.json", os.O_RDONLY, dir_fd=handle), encoding="utf-8") as file:
                        mark = json.load(file).get("fingerprint")
                except (OSError, ValueError):
                    mark = None
                if mark != self.fingerprint:
                    self.moved()
                self.check(handle)
                yield handle
            finally:
                os.close(handle)

    def check(self, handle):
        """路径现在指着的，还是手里这个目录吗。"""
        try:
            if os.path.samestat(os.stat(self.folder, follow_symlinks=False), os.fstat(handle)):
                return
        except OSError:
            pass
        self.moved()

    def moved(self):
        raise SystemExit(f"{self.id} 的渲染目录被别的渲染换过了（本机是不是同时跑了 ./make.sh final？）。没有写进去。留下要用的那一份，再重跑")


class Job:
    """不花钱就能准备好的一切。"""

    def __init__(self, a):
        for name in NEEDED:
            if not (KIT / name).is_file():
                raise SystemExit(f"工程里没有 {name}。" + ("先运行 ./make.sh timeline" if name == "timeline.json" else "把 fiction-video 的 shot-kit 整个复制过来"))
        import store
        from timeline import SERIES, Timeline
        self.a, self.store, self.series, self.timeline = a, store, SERIES, Timeline()
        store.safe(KIT / "renders", KIT)
        # 白名单：只有正式渲染要用的工程文件、选中的镜头和它们用到的东西
        common = [*(KIT / name for name in NEEDED), *modules_of("render", "qc", "grade")]
        self.shots, self.files = [], {}
        for name, args in a.jobs.items():
            shot = Shot(self.timeline.shot(name), self.timeline, args, store)
            used, alpha = inspect(name)
            self.files[name] = self.manifest([*common, *used])
            if not (a.trial or a.list):
                if isinstance(alpha, bool):
                    shot.check_target(alpha, a.overwrite)
                elif shot.layers:     # ALPHA 是算出来的：只查层名，文件归谁等搭过场景再查
                    shot.target(True)
            backend = shot.read("render.json").get("backend")
            if shot.frames() and backend != BACKEND and not (a.replace or a.list):
                raise SystemExit(f"{shot.id} 在本机已经有 {len(shot.frames())} 帧（{backend or '来历不明'}）。两种显卡的帧不混用：\n"
                                 "  要用本机的，继续跑 ./make.sh final；要全部交给 Colab，加 --replace，旧帧会改名留着")
            self.shots.append(shot)
        self.upload = dict(sorted(item for files in self.files.values() for item in files.items()))
        if "production/kit/render.py" not in self.upload:
            raise SystemExit(f"工程要放在 production/kit/，现在在 {KIT}")
        if not a.list and shutil.disk_usage(KIT).free < SPARE:
            raise SystemExit("本机磁盘剩不到 3 GB，EXR 放不下。先清出空间")

    def manifest(self, paths):
        """{在 drama/<series> 里的位置: 本机路径}。位置照工程里写的来；真身在外面的、不存在的，都停下。"""
        found = {}
        for path in paths:
            if not self.store.safe(path).is_file():
                raise SystemExit(f"要上传的 {path} 不存在")
            found[str(Path(os.path.normpath(path)).relative_to(self.series))] = path
        return found

    def freeze(self, box):
        """照现在的样子拍一份，打包和算指纹都用这一份。渲染途中作者改了代码，也不会把旧结果记成新代码的。"""
        marks = {}
        self.package = Path(box) / "kit.tgz"
        with tarfile.open(self.package, "w:gz") as bundle:
            for number, (name, path) in enumerate(self.upload.items()):
                copy = Path(box) / str(number)
                shutil.copyfile(self.store.safe(path), copy)
                marks[name] = sha256(copy)
                bundle.add(copy, name)
                copy.unlink()
        for shot in self.shots:
            mine = sorted((name, marks[name]) for name in self.files[shot.id])
            spec = self.timeline.shot(shot.id)
            print_of = lambda rows: hashlib.sha256(json.dumps([rows, shot.args, self.a.blender, spec.frames, spec.fps, spec.width, spec.height]).encode()).hexdigest()
            shot.look = print_of(mine)
            shot.key = print_of([row for row in mine if row[0].removeprefix("production/kit/") not in LATER])
        with tarfile.open(self.package) as bundle:
            packed = json.load(bundle.extractfile("production/kit/timeline.json"))
        if hashlib.sha256(json.dumps(packed, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16] != self.timeline.mark:
            raise SystemExit("时间表刚刚被重新导出，和开工时读到的不一样。重跑一遍")


# —— 渲染 ——
class Session:
    def __init__(self, job):
        self.job, self.a, self.ep = job, job.a, job.timeline.ep
        self.replaced = False

    def attach(self, left):
        """接上或新开一台机器，放好工程，对过指纹，开始干活。没成返回 False。"""
        rent(self.a.gpu)
        say(f"上传工程 {self.job.package.stat().st_size / 1e3:.0f} KB")
        if not (upload(self.job.package, "/content/kit.tgz") and upload(HERE / "colab_vm.py", "/content/colab_vm.py")):
            return False
        ready = remote("setup", self.a.blender, timeout=600)
        if not ready:
            return False
        say(f"机器就绪：{ready['gpu']}，Blender {self.a.blender}")
        if not ready["fast"]:
            say("提醒：没能在 render.py 里打开 GPU 降噪，会很慢。自己在里面加上 cycles.denoising_use_gpu = True")
        plan = dict(ep=self.ep, trial=self.a.trial, jobs=[dict(shot=s.id, args=s.args) for s in left])
        answer = remote("probe", "/content/ask.json", timeout=300) if send_json(plan, "/content/ask.json") else None
        if not answer:
            return False
        if "error" in answer:
            raise SystemExit(answer["error"])
        for shot in left:
            self.settle_in(shot, answer["found"][shot.id])
        self.replaced = True          # 旧帧只在头一次挪；之后再对不上就是出了怪事，要停
        for job, shot in zip(plan["jobs"], left):
            lack = shot.missing()
            job["count"], job["key"] = shot.count, shot.key
            job["frames"] = shot.samples if self.a.trial else lack
        return send_json(plan, "/content/ask.json") and bool(remote("start", "/content/ask.json"))

    def settle_in(self, shot, new):
        if not self.a.trial:          # 先确认成片段能写，再挪旧帧
            shot.check_target(new["alpha"], self.a.overwrite)
        shot.fingerprint = new["fingerprint"]
        if shot.same(new["fingerprint"]):
            with shot.hold():         # 接着上次的：记录都在，一个字不用改
                return
        for _ in range(12):           # 要新建或挪目录，得确定本机没有渲染正往里写
            try:
                with kit_lock():
                    return self.claim(shot, new)
            except BlockingIOError:
                say(f"本机正在渲染，等它让出来再给 {shot.id} 建目录")
                time.sleep(10)
        raise SystemExit("本机的渲染一直没停，Colab 又在计费，先停。等本机渲完重跑同一条命令")

    def claim(self, shot, new):
        if shot.frames():
            if not self.a.replace or self.replaced:
                raise SystemExit(f"{shot.id} 已有的 {len(shot.frames())} 帧是用另一版代码或参数渲的，没有动。确定要重渲就加 --replace，旧帧会改名留着")
            shot.park()
        shot.folder.mkdir(parents=True, exist_ok=True)
        handle = open_folder(shot.folder)
        try:                          # 收第一帧之前先写明这些帧是用什么画的
            save_json("render.json", new, handle)
            save_json("colab.json", {"fingerprint": shot.fingerprint, "key": shot.key}, handle)
            shot.check(handle)
        finally:
            os.close(handle)

    def pull(self, rows):
        """[(镜, 帧名, 字节)] 取一包回来。整包内容对得上才动正式目录。"""
        rows = batch(rows)
        if shutil.disk_usage(KIT).free < SPARE + sum(size for *_, size in rows) * 2:
            raise SystemExit("本机磁盘快满了，停在这里。清出空间后重跑同一条命令，会接着来")
        names = [f"{shot.id}/{name}.exr" for shot, name, _ in rows]
        with scratch() as box:
            tar = Path(box) / "out.tar"
            made = remote("pack", "/content/pack.json", timeout=180) if send_json(dict(ep=self.ep, names=names), "/content/pack.json") else None
            if not made or not fetch("/content/out.tar", tar, 600) or sha256(tar) != made["sha256"]:
                return False
            ready = {}
            with tarfile.open(tar) as bundle:
                members = bundle.getmembers()
                if [item.name for item in members] != names or not all(item.isreg() for item in members):
                    return False
                for number, (shot, name, _) in enumerate(rows):
                    draft = Path(box) / f"{number}.exr"
                    with open(draft, "wb") as file:
                        shutil.copyfileobj(bundle.extractfile(members[number]), file)
                    ready.setdefault(shot, {})[name] = draft
            for shot, files in ready.items():
                with shot.hold() as handle:
                    for name, path in files.items():
                        os.replace(path, f"{name}.exr", dst_dir_fd=handle)
        return True

    def push(self, rows):
        rows = batch(rows)
        with tempfile.TemporaryDirectory() as box:
            with tarfile.open(Path(box) / "in.tar", "w") as out:
                for shot in {row[0] for row in rows}:
                    with shot.hold() as handle:       # 打包前后都确认是这一轮的帧，不把本机刚渲的混上去
                        for _, name, _ in (row for row in rows if row[0] is shot):
                            out.add(shot.folder / f"{name}.exr", f"{shot.id}/{name}.exr")
                        shot.check(handle)
            return upload(Path(box) / "in.tar", "/content/in.tar") and (remote("unpack", self.ep, timeout=180) or {}).get("count") == len(rows)

    def collect(self, shot, final, sizes):
        """整镜做完：先让本机的帧和查帧之后的那套一字不差，再收成片段。返回 None 表示还没收完，False 表示要重试。"""
        def stale():
            have = shot.frames()
            return [name for name, mark in final["frames"].items() if name not in have or sha256(have[name]) != mark]

        if wrong := stale():
            return self.pull([(shot, name, sizes[name]) for name in wrong]) and None
        target, store = shot.target(shot.read("render.json")["alpha"]), self.job.store
        name = str(target.relative_to(self.job.series))
        if name not in final["clips"]:
            raise SystemExit(f"Colab 上没找到 {name}，只有：{'、'.join(final['clips']) or '无'}")
        mark = final["clips"][name]
        partial = shot.partial        # 等本机让出锁时会再来一遍，已经下好的不重下
        if not (partial and partial.exists() and sha256(partial) == mark):
            partial = shot.partial = store.scratch(target.parent, target.suffix)
            if not fetch(f"/content/s/{name}", partial, 900) or sha256(partial) != mark:
                return False
        with shot.hold(alone=True) as handle:   # 下载要一会儿，这期间目录可能被换掉，所以帧和成片段在这里一起定
            if stale():
                return None
            allowed = self.a.overwrite or shot.ours(target)
            store.may_write(target, allowed)
            Receipts.add(target, mark)
            save_json("colab.json", {**shot.read("colab.json"), "look": shot.look, "frames": final["frames"], "clip": mark}, handle)
            store.publish(partial, target, allowed)
        say(f"{shot.id} 完成 → {target}")
        return True

    def run(self):
        moved = time.time()
        up, stall, misses, seen, waited = False, 0, 0, None, 0
        while left := [shot for shot in self.job.shots if not (shot.done or shot.failed)]:
            left_time(1)
            if stall >= 5:
                say("连续 5 次没有进展，先停。做好的都留着")
                return 1
            if not up:
                if not self.attach(left):
                    stall += 1
                    time.sleep(5)
                    continue
                up, moved = True, time.time()
                say(f"开始：{'、'.join(s.id for s in left)}" + ("，各试渲 3 帧" if self.a.trial else f"，还差 {sum(len(s.missing()) for s in left)} 帧"))
            now = remote("state", self.ep, timeout=25)
            if now is None:           # 偶尔一次不回答很正常，连着来才算数
                open_now = machines()
                if open_now is not None and NAME not in open_now.values():
                    say("机器没了，换一台接着画")
                    up = False
                else:
                    misses += 1
                    if misses >= 6:
                        say("一直没回应，重新连接")
                        up, misses, stall = False, 0, stall + 1
                time.sleep(5)
                continue
            misses = 0
            status = lambda shot: now["status"].get(shot.id)
            line = now["said"][-1].removeprefix("[kit] ") if now["said"] else ""
            if seen is None or line != seen[0]:
                say(line or "等第一帧")
            for shot in left:
                if status(shot) == "调色" and (seen is None or seen[1].get(shot.id) != "调色"):
                    say(f"{shot.id} 帧齐了，在 Colab 上查帧、调色。那边只有 2 个核，要几分钟")
            if (line, now["status"]) != seen:
                seen, moved = (line, now["status"]), time.time()
            # 调色阶段两边都不动：工程正在查帧、把坏的挪开重画，这时传任何一帧都会搅乱它
            open_shots = [s for s in left if status(s) != "调色" and (self.a.trial or s.id not in now["final"])]
            # 1. 画好的帧先拿回来
            rows = [(s, n, b) for s in open_shots for n, b in sorted(now["frames"].get(s.id, {}).items()) if n not in s.frames()]
            if rows:
                stall = 0 if self.pull(rows) else stall + 1
                moved = time.time()
                continue
            # 2. 上一台机器画的帧送过去，调色要用整镜
            rows = [(s, n, p.stat().st_size) for s in open_shots if not self.a.trial and status(s) in ("排队", "渲染", "等帧")
                    for n, p in sorted(s.frames().items()) if n not in now["frames"].get(s.id, {})]
            if rows:
                say(f"把以前画好的 {len(rows)} 帧传上去")
                stall = 0 if self.push(rows) else stall + 1
                moved = time.time()
                continue
            busy = False              # 正收着东西就接着收，不空等：机器在计费
            for shot in left:
                if status(shot) == "失败":      # 别的镜照常做完、收回来，最后再按失败退出
                    say(f"{shot.id} 失败。日志末尾：\n{now['tail']}")
                    shot.failed = True
                    continue
                if status(shot) != "完成":
                    continue
                if self.a.trial:
                    shot.done = self.note_trial(shot, now["final"][shot.id]["quote"])
                    shot.failed = not shot.done
                    continue
                try:
                    result = self.collect(shot, now["final"][shot.id], now["frames"][shot.id])
                except BlockingIOError:
                    waited = waited or time.time()
                    if time.time() - waited > SETTLE:
                        raise SystemExit("本机的渲染一直没停，成片段收不进来，Colab 又在计费，先停。帧都在本机了，等本机渲完重跑同一条命令") from None
                    say("本机正在渲染，等它让出来再收成片段。急的话建 renders/HOLD 让它先停")
                    moved = time.time()
                    time.sleep(20)
                    continue
                waited = 0
                shot.done, moved = bool(result), time.time()
                stall, busy = (stall + 1, busy) if result is False else (0, True)
            if not now["working"] and any(status(s) not in ("完成", "失败") for s in left):
                say("Colab 上的进程提前退出，重新开始")
                up, stall = False, stall + 1
            elif time.time() - moved > QUIET:
                say(f"{QUIET // 60} 分钟没有动静，重新连接")
                up, stall = False, stall + 1
            time.sleep(0 if busy else 6)
        return int(any(shot.failed for shot in self.job.shots))

    def note_trial(self, shot, quote):
        if not quote:
            say(f"{shot.id} 试渲没有计时，报不出时间")
            return False
        _, usage = colab("usage", timeout=60)
        rate = re.search(r"([\d.]+)\s*/\s*hr", usage)
        with shot.hold() as handle:
            save_json("colab.json", {**shot.read("colab.json"), "quote": {**quote, "rate": float(rate[1]) if rate else 0}}, handle)
        return True


def batch(rows):
    taken, total = [], 0
    for row in rows:
        if taken and total + row[2] > BATCH:
            break
        taken.append(row)
        total += row[2]
    return taken


def report(job):
    """试渲的账：每帧取中位数乘帧数，费用按试渲那台机器的费率折算。"""
    for shot in job.shots:
        if shot.failed:
            continue
        quote = shot.read("colab.json")["quote"]
        minutes = quote["seconds"] * shot.count / 60
        cost = f"约 {minutes / 60 * quote['rate']:.2f} 计算单元" if quote["rate"] else "费率没读到，费用请看 colab usage"
        say(f"{shot.id}：整镜 {shot.count} 帧，每帧约 {quote['seconds']:.1f} 秒，渲染约 {max(minutes, 1):.0f} 分钟，EXR 约 {quote['megabytes'] * shot.count:.0f} MB，{cost}")
    balance = re.search(r"balance:\s*([\d.]+)", colab("usage", timeout=60)[1])
    say((f"余额 {balance[1]} 计算单元。" if balance else "") + "另加每次开机约 1 分钟、每镜查帧调色几分钟。作者同意后去掉 --trial 再跑，试渲的帧会沿用")


def work(a):
    job = Job(a)                      # 能在花钱之前发现的问题，都在这里停
    tidy_box()
    with scratch() as box:
        job.freeze(box)
        for shot in job.shots:
            if a.trial:
                shot.done = shot.quoted()
            elif shot.settled():
                shot.done = True
                say(f"{shot.id} 已经用同样的文件和参数做好了，跳过")
        if any(not shot.done and shot.read("colab.json").get("key") != shot.key for shot in job.shots):
            try:
                with kit_lock():
                    pass
            except BlockingIOError:
                raise SystemExit("本机正在渲染。等它结束，或建 renders/HOLD 让它先停，再开 Colab") from None
        code = Session(job).run()
        if a.trial:
            report(job)
        return code


def main():
    if sys.version_info < (3, 12):
        raise SystemExit("需要 Python 3.12 以上")
    a = options()
    if a.list:
        files = Job(a).upload
        print("\n".join(files))
        print(f"共 {len(files)} 个文件，{sum(path.stat().st_size for path in files.values()) / 1e6:.1f} MB，只传到作者自己的 Colab 会话")
        return 0
    if not shutil.which("colab"):
        raise SystemExit("没有 colab 命令。先问过作者，再装 google-colab-cli，并由作者本人登录")
    import fcntl
    HOUSE.mkdir(parents=True, exist_ok=True)
    lock = open(HOUSE / "lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        raise SystemExit("另一个 colab_render.py 正在跑，它们会抢同一个会话。等它结束") from None
    signal.signal(signal.SIGINT, signal.default_int_handler)      # 放后台启动时，shell 会让它忽略中断
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    signal.signal(signal.SIGHUP, lambda *_: sys.exit(129))
    Clock.end = time.time() + a.max_hours * 3600
    code, closed = 1, True
    try:
        code = work(a)
    except KeyboardInterrupt:
        say("已中断，画好的帧都在")
        code = 130
    finally:                          # 这次没走到开机器，也要管上次被强杀时留下的会话：它还在计费
        if not a.keep and Lease.path.exists():
            closed = close()
    return code if closed else code or 1


if __name__ == "__main__":
    sys.exit(main())
