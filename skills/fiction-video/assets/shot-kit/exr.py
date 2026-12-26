"""读渲染出来的多层 EXR，顺便判断它是不是完整。

OpenEXR 遇到写了一半的文件往往只在 stderr 打一行警告，然后悄悄少给一层，
所以不能只看“打开没报错”：先从文件头数出该有哪几层，再和真正读到的比，最后核对尺寸和数值。
"""
from pathlib import Path

import numpy as np
import OpenEXR


class BadFrame(Exception):
    pass


def load(path, size=None):
    """返回 (rgba, mist)：线性光、alpha 已预乘的画面，和 0–1 的远近。size 为 (宽, 高) 时顺便核对。"""
    try:
        with OpenEXR.File(str(path), header_only=True) as file:
            promised = {part.name() for part in file.parts}
        with OpenEXR.File(str(path)) as file:
            read = {part.name() for part in file.parts}
            layers = {name.split(".", 1)[-1]: channel.pixels
                      for part in file.parts for name, channel in part.channels.items()}
    except Exception as error:        # 坏文件抛什么都有可能，统一换成 BadFrame
        raise BadFrame(f"打不开：{error}") from None
    if promised != read:              # 哪怕坏的是用不到的层，也说明文件没写完
        raise BadFrame(f"文件不完整，读不出：{'、'.join(sorted(promised - read))}")
    rgba, mist = layers.get("Combined"), layers.get("Mist.Z")
    if rgba is None or mist is None:
        raise BadFrame(f"缺层，只读到 {sorted(layers)}")
    if rgba.ndim != 3 or rgba.shape[2] != 4 or rgba.shape[:2] != mist.shape:
        raise BadFrame(f"层的形状不对：{rgba.shape} / {mist.shape}")
    if size and rgba.shape[1::-1] != tuple(size):
        raise BadFrame(f"尺寸是 {rgba.shape[1]}x{rgba.shape[0]}，应为 {size[0]}x{size[1]}")
    if not np.isfinite(rgba).all():
        raise BadFrame("含有 NaN 或无穷大")
    return rgba.astype("f4"), mist.astype("f4")


def frames_in(folder):
    """{帧号: 路径}，只认写完的正式文件。"""
    return {int(p.stem): p for p in sorted(Path(folder).glob("[0-9][0-9][0-9][0-9].exr"))}
