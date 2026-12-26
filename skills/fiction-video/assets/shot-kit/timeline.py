"""读 timeline.json。镜头长度、帧率、尺寸只有这一个来源，别的文件不许再写死。

要改节奏：先改分镜的镜头时长，再重新导出（./make.sh timeline），不要手改 JSON。
帧号一律从 0 开始；frm / to 是全片帧号，左闭右开；镜头内部用 0 … frames-1。
"""
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

KIT = Path(__file__).resolve().parent
SERIES = KIT.parent.parent            # drama/<series>/production/kit → drama/<series>


@dataclass(frozen=True)
class Shot:
    id: str
    segment: str
    frm: int
    to: int
    frames: int
    fps: int
    width: int
    height: int
    route: str | None = None
    layers: list = field(default_factory=list)
    file: str | None = None
    offset: int = 0
    picture: str | None = None
    lines: list = field(default_factory=list)
    sound: str | None = None


class Timeline:
    def __init__(self, path=KIT / "timeline.json"):
        if not Path(path).exists():
            raise SystemExit(f"没有 {path}：先运行 ./make.sh timeline")
        data = json.loads(Path(path).read_text("utf-8"))
        # 内容指纹：合成时记进报告，质检时再比，挪了一镜的长短也查得出
        self.mark = hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]
        self.series, self.episode = data["series"], data["episode"]
        self.fps, self.width, self.height = data["fps"], data["width"], data["height"]
        self.frames = data["frames"]
        known = Shot.__dataclass_fields__
        self.shots = [Shot(frm=row["from"], fps=self.fps, width=self.width, height=self.height,
                           **{k: v for k, v in row.items() if k in known}) for row in data["shots"]]
        if any(s.frames < 1 for s in self.shots):
            raise SystemExit("timeline.json 里有不足 1 帧的镜头，请重新导出")
        if sum(s.frames for s in self.shots) != self.frames:
            raise SystemExit("timeline.json 自相矛盾：各镜帧数之和不等于总帧数，请重新导出")

    @property
    def ep(self):
        return f"ep{self.episode:03d}"

    @property
    def clips(self):
        """成片段目录；混合镜的单层放在 layers/<镜号>/<层名>.mov。"""
        return SERIES / "production" / "clips" / self.ep

    def shot(self, shot_id):
        for shot in self.shots:
            if shot.id == shot_id:
                return shot
        raise SystemExit(f"时间表里没有 {shot_id}，可用：{'、'.join(s.id for s in self.shots)}")


def pick_frames(spec, count):
    """把 0,24,71 / 0:72:4（起:止:步长，止不含）/ @6（均匀取 6 帧）变成帧号列表。"""
    if spec.startswith("@"):
        n = min(int(spec[1:]), count)
        return sorted({round(i * (count - 1) / max(n - 1, 1)) for i in range(n)})
    chosen = set()
    for part in spec.split(","):
        nums = [int(x) if x else None for x in part.split(":")]
        chosen.update(range(count)[slice(*nums)] if len(nums) > 1 else nums)
    outside = [f for f in chosen if not 0 <= f < count]
    if outside:
        raise SystemExit(f"帧号超出 0–{count - 1}：{sorted(outside)[:5]}")
    return sorted(chosen)
