# colab-kit：把正式渲染交给 Colab

配合 `fiction-video` 的 `shot-kit` 使用。把整个目录复制成 `drama/<series>/production/kit/colab/`，在 `kit/` 里运行。工程自己的脚本不用改。

## 需要什么

| 依赖 | 实测版本 | 说明 |
|---|---|---|
| Python | 3.14.7（至少 3.12） | 只用标准库；要 macOS 或 Linux，Windows 没有 `fcntl`，跑不了 |
| [google-colab-cli](https://github.com/googlecolab/google-colab-cli) | 0.7.5 | `uv tool install google-colab-cli`，装之前先问作者；第一次用由作者本人登录 |
| Google 账号 | 有计算单元余额 | 免费额度没有测过 |
| shot-kit | 有 `render.py`、`make.sh`、`timeline.json` | 先在本机跑过 `./make.sh timeline` |

Blender、numpy、OpenEXR、Pillow 都装在 Colab 那边，本机不需要。

## 用法

```sh
python3 colab/colab_render.py SH010 SH020@16 --list      # 只列出会上传的文件，不联网
python3 colab/colab_render.py SH010 SH020@16 --trial     # 各试渲 3 帧，报时间、磁盘、计算单元
python3 colab/colab_render.py SH010 SH020@16             # 正式渲染，出片到 ../clips/
```

`@16` 是这一镜的采样数，不写就用工程默认值。其他选项见 `--help`。中断后重跑同一条命令就行。

## 两个文件

| 文件 | 在哪跑 | 做什么 |
|---|---|---|
| `colab_render.py` | 本机 | 开工前检查、申请机器、传文件、对指纹、断线重连、登记成片段、关会话 |
| `colab_vm.py` | Colab，自动上传 | 装 Blender、运行工程的 `render.py` 和 `make.sh final`、报进度 |

它在 Colab 的副本里只改一处：打开 GPU 降噪。Blender 默认用 CPU 降噪，Colab 只有 2 个核，同一帧实测 43 秒，打开后 2.5 秒。

## 会上传什么

正式渲染用到的工程文件、选中的镜头、它们引用的公共件，和镜头 `DEPENDS` 里声明的文件。别的镜头、备份、笔记不传。`timeline.json` 里有整集的画面描述和台词。`--list` 会逐个列出来。都只传到作者自己的 Colab 会话，会话关闭后机器就被收回。

## 实测

2026-12-28，示例书第 1 集两镜，1080x1920，24 fps，本机 Apple M4、16 GB，Colab T4，Blender 5.3.0。

| | SH010 座钟（72 帧，32 采样） | SH020 铜牌（120 帧，16 采样） |
|---|---|---|
| T4 每帧中位 | 2.6 秒 | 3.0 秒 |
| M4 每帧中位（shot-kit 的实测） | 5.1 秒 | 4.7 秒 |
| Colab 上查帧和调色 | 约 2 分钟（M4 上调色 14 秒） | 约 4 分钟（M4 上调色 13 秒） |

- 开一台机器到开始渲，约 1 分钟。两镜加上反复测试，一共用了不到 1 个计算单元。
- 同一帧 T4 和 M4 渲出来的线性画面相差 PSNR 72.6 dB，透明通道 88.5 dB。
- 渲到一半关掉会话，再渲到一半强杀本机进程：都用同一条命令接上，已经拉回来的 93 帧没有重画。
- 离线用替身模拟过：查询一直没回应、申请回执丢失、会话清单更新慢、关会话失败、坏帧重画后大小不变、登记成片段时被杀、渲染途中改了镜头代码、调色时断开重连、没关的机器上留着旧帧、收成片段时本机正在渲染或刚跑了 `final`、一批里有一镜失败、帧目录或记录文件是指到外面的链接。

没有测过：免费额度、T4 以外的 GPU、连续几小时的渲染、Linux 本机。Windows 不支持。

## 占地方的东西

EXR 和本机渲的一样大，两镜约 2.2 GB。带 `~` 的目录是 `--replace` 挪开的旧帧，确认不要了再删。帧目录里的 `colab.json` 记着这些帧是用什么画的、试渲报价、做完时每一帧的内容指纹；删了它，这一镜就要用 `--replace` 重渲。`renders/.colab-render/` 是脚本自己的临时目录和登记，不在渲染时可以删。锁和“开着会话”的记号在 `~/.cache/fiction-colab-render/`。
