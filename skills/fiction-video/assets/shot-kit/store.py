"""读写文件前的两道保险：路径没有跑出工程，和不盖掉作者自己放进来的文件。

本工程写出的每个文件都在同目录的 .made-by-kit.json 里记一笔内容指纹。要覆盖同名文件时先对指纹：
对得上，是上次自己写的，可以换；对不上，或没有记录，就当是作者的，停下来说明。
"""
import atexit
import hashlib
import json
import os
import tempfile
from pathlib import Path

from timeline import KIT, SERIES

LEDGER = ".made-by-kit.json"


def safe(path, root=SERIES):
    """返回原路径。符号链接也算进去：真实位置必须还在 root 里面。"""
    if not Path(path).resolve().is_relative_to(Path(root).resolve()):
        raise SystemExit(f"{path} 实际指向 {Path(path).resolve()}，不在 {root} 里面。把文件真正放进来，不要用链接")
    return Path(path)


def digest(path):
    with open(path, "rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def ledger(folder):
    path = Path(folder) / LEDGER
    return json.loads(path.read_text("utf-8")) if path.exists() else {}


def made_here(path):
    """这个文件是不是本工程写的，而且之后没人动过。是就返回那条记录。"""
    entry = ledger(path.parent).get(path.name)
    return entry if entry and path.exists() and entry["sha256"] == digest(path) else None


def may_write(target, overwrite=False):
    """开始费时间的工作之前先问一次，免得渲完才发现不能写。"""
    safe(target, KIT.parent)
    if not overwrite and os.path.lexists(target) and not made_here(target):
        raise SystemExit(f"{target} 不是本工程生成的，或生成后被改过，没有覆盖。先把它改名或挪走；确定不要了再加 --overwrite")


def scratch(folder, suffix=""):
    """独占的临时文件名，放在目标旁边，最后改名才是同一块磁盘上的一步操作。"""
    safe(folder, KIT.parent).mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(prefix="writing-", suffix=suffix, dir=folder)
    os.close(handle)
    atexit.register(lambda: Path(name).unlink(missing_ok=True))      # 中途出错也不留垃圾；成功的早已改名
    return Path(name)


def publish(partial, target, overwrite=False, **note):
    """把写完整的临时文件换到正式名下，并记一笔。"""
    may_write(target, overwrite)
    entry = {"sha256": digest(partial), **note}
    os.chmod(partial, 0o644)          # mkstemp 建的文件只有自己能读
    os.replace(partial, target)
    entries = {**ledger(target.parent), target.name: entry}
    draft = scratch(target.parent, ".json")
    draft.write_text(json.dumps(entries, ensure_ascii=False, indent=1), "utf-8")
    os.replace(draft, target.parent / LEDGER)
