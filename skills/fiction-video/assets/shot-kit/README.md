# shot-kit：渲染、叠层、合成

把整个目录复制到 `drama/<series>/production/kit/` 使用。它读分镜导出的时间表，渲染代码镜头，把各种来源的片段拼成一集；没做好的镜用占位卡片顶上。

## 需要什么

| 依赖 | 实测版本 | 用在哪 |
|---|---|---|
| Python（至少 3.12，固定的 numpy 版本要求） | 3.14.7 | 除渲染外的全部步骤 |
| numpy、OpenEXR、pillow | 见 `requirements.txt` | 调色、查帧；卡片和字幕 |
| FFmpeg（含 ffprobe、libx264） | 9.0.1 | 编码、合成、质检 |
| Blender | 5.3.0 | 只有代码镜头需要 |
| Node.js | 22.5 以上 | 导出时间表 |

Blender 不在 `/Applications/Blender.app` 时，设环境变量 `BLENDER` 为可执行文件路径。

## 步骤

```sh
./make.sh setup                                   # 建 .venv，联网装三个包
./make.sh timeline <skill 目录>/scripts/production-check.mjs
./make.sh animatic                                # 全占位样片，先看节奏
./make.sh still SH010                             # 静帧接触表 → qa/
./make.sh motion SH010                            # 低清动检 → qa/
./make.sh cost SH010                              # 试渲 3 帧，报出整镜大约多久、多大
./make.sh final SH010                             # 正式渲染，出片到 ../clips/
./make.sh final SH020 --spp 16                    # 绒布纹理细碎，16 采样就够；补渲时要带同样的参数
./.venv/bin/python shots/SH010_plate.py           # 示例：画一块占位背景，先调接缝
./make.sh episode                                 # 合成整集并质检 → out/
./make.sh comp SH010                              # 真背景放进 layers/ 之后，连声音存成整镜
```

`comp` 默认取最底下那个有声音的层的原声，`--voice 层名` 换一层，`--voice none` 不要。工程不会盖掉不是它自己写的文件，遇到会停下来说明，确定不要了再加 `--overwrite`。

需要让出机器：`touch renders/HOLD`，它画完当前帧就停。删掉后重跑同一条命令接着画。

## 自带的示例

都来自示例书《停摆的钟》第 1 集，模型和画面全部由脚本生成，没有外来素材。

- `shots/SH010.py`：透明前景层，老座钟和它脚下的绒布，叠在虚化的人物背景上。`shots/SH010_plate.py` 画一块占位背景，让你在拿到真背景之前先调接缝。
- `shots/SH020.py`：完整的代码镜头，镊子夹着铜牌翻面，露出数字「07」。

做自己的书时，留下 `shots/parts.py`，其余三个当参考，用完可以删。

## 实测

2026-12-26，Apple M4（10 核 GPU，16 GB 内存），macOS，Cycles + Metal，1080x1920，24 fps，降噪打开。

| 步骤 | 结果 |
|---|---|
| 全占位样片，22 镜 85 秒 | 23 秒 |
| SH010，72 帧，默认 32 采样 | 中位 5.1 秒/帧，整镜 6 分 17 秒，EXR 473 MB |
| SH020，120 帧，`--spp 16` | 中位 4.7 秒/帧，整镜 10 分 4 秒，EXR 1.7 GB |
| 调色出片 | SH010 14 秒，SH020 13 秒 |
| 整集合成，两镜真画面加 20 张卡片，全部重压 | 36 秒 |
| 整集合成，没有改动，全部沿用 | 9 秒 |

2026-12-28 在 Colab 的 Linux + T4 上用 OptiX 跑通过 `final`（渲染、查帧、调色），见 `fiction-colab-render`。那里要另外打开 GPU 降噪，否则降噪会卡在 CPU 上。

没有测过：Windows；Linux 上的样片与整集合成；CUDA（代码里有这个选项，按 Blender 的接口写的，没有机器验证）；横屏和 30 fps 的整集。`make.sh` 需要 bash。CPU 只用一张小图试过能出帧，没量过速度。

渲染锁只管同一用户、同一临时目录下由本工程开的渲染。作者自己打开的 Blender 和 Windows 上的渲染都拦不住，要自己保证同时只跑一个。

只收 SDR 片段。HDR、广色域的会停下来，并给出转换命令；转换效果要人看。

## 占地方的东西

`renders/`、`work/`、`out/`、`qa/`、`.venv/` 都可以重新生成，`fiction-init` 的忽略清单里已经包含它们。`renders/` 里带 `~` 的目录是改代码前的旧帧，确认不要了再删。
