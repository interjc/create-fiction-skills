# 工程说明：shot-kit

`assets/shot-kit/` 是一个小工程：渲染代码镜头、叠混合镜、合成整集、质检。它不是必须的，作者可以用自己的剪辑软件，只要遵守同一张时间表。依赖、版本、实测机器和没测过的平台写在工程自己的 [README](../assets/shot-kit/README.md) 里。

## 目录

- [一、放到哪、怎么开始](#一放到哪怎么开始)
- [二、文件分工](#二文件分工)
- [三、写一个新镜头](#三写一个新镜头)
- [四、片段放哪、怎么被找到](#四片段放哪怎么被找到)
- [五、日常循环](#五日常循环)
- [六、报错对照](#六报错对照)

## 一、放到哪、怎么开始

整个目录复制到 `drama/{series}/production/kit/`。各集共用一份，渲染结果按集号分开放。

```sh
cd drama/<series>/production/kit
./make.sh setup                                                    # 会联网装三个 Python 包，先问作者
./make.sh timeline <本 skill 目录>/scripts/production-check.mjs    # 第一次写路径，之后省略
./make.sh animatic                                                 # 全占位样片 → out/ep001.mp4
```

合成只需要 Python、Pillow 和 FFmpeg。没有 Blender 也能出样片、拼生成片段。

## 二、文件分工

| 文件 | 只负责 |
|---|---|
| `timeline.json` | `production-check --timeline` 的输出，不手改 |
| `timeline.py` | 读上面那份，换算帧号 |
| `render.py` | 在 Blender 里逐帧渲一个镜头 |
| `shots/` | 每镜一个文件；`parts.py` 是通用小工具，`clock.py` 是共用道具 |
| `exr.py` | 读 EXR，缺层、坏帧就报错 |
| `grade.py`、`look.json` | 调色与出片；每镜的曝光、色温等写在 `look.json` |
| `assemble.py` | 叠层、占位卡片、字幕、声音、整集合成 |
| `store.py` | 路径不越出工程，不盖掉作者的文件 |
| `qc.py` | 查帧、查外来片段、查整集 |
| `make.sh` | 上面这些的常用组合 |

## 三、写一个新镜头

文件名就是镜号，例如 `shots/SH004.py`：

```python
from parts import camera, ambient, softbox

ALPHA = False                     # True：透明底，出 ProRes 4444，给混合镜当前景

def stage(scene, shot):           # 搭场景，只跑一次
    ...
    def pose(f):                  # 第 f 帧（从 0 起）所有会动的东西在哪，只由 f 决定
        t = f / shot.fps
        ...
    return pose
```

长度、帧率、尺寸从 `shot` 取。镜头还用到别的东西时要声明，否则它们变了，旧帧会被当成新的接着用：

```python
DEPENDS = ["assets/wood.png"]      # 贴图、字体、别的 .blend，相对工程目录，按内容算指纹
USES = ["lines"]                   # 画面里用到的时间表字段，如台词、picture
```

换渲染后端（GPU 换成 CPU）、改 `--spp` 或 `--pct` 同样会换一批新帧，旧的改名留着。

拆共用道具时照 `clock.py` 的样子：一个 `build()` 返回根物体。

`look.json` 能调的有 `exposure`（档）、`warmth`、`saturation`、`contrast`、`lift`（抬黑位）、`bloom`（辉光）、`haze` 与 `haze_color`（按远近加雾）。计划内的黑屏或定格写 `"allow": ["black", "freeze"]`，质检就不报这一镜。`"voice": "层名"` 指定混合镜用哪一层的声音，写 `"none"` 就不要。

## 四、片段放哪、怎么被找到

合成时每镜按这个顺序找画面：

1. 制作单里 `状态：已出` 的 `文件`；段的文件按镜头偏移截取。
2. `clips/ep{NNN}/<镜号>.mp4`（或 `.mov`、`.png`、`.jpg`）。刚做好、还没登记的放这里就能进样片。图片会自动做极缓的推近。
3. 混合镜：`clips/ep{NNN}/layers/<镜号>/<层名>.mov`。层名和制作单的 `图层` 一字不差。没有就找 `<层名>.占位.mp4`。同一个名字只能有一个文件，`.mov` 和 `.mp4` 都在时会停下来问。
4. 都没有，用占位卡片。

片段的帧率不同、可变帧率、长度不够会直接报错，不会悄悄变速。确认可以接受抽帧或补帧时加 `--conform`。HDR 和广色域片段也会停下来，并给出一条转成 SDR 的命令；转完要看一眼高光和肤色。整集混音放 `production/audio/ep{NNN}.wav`，有它就不用片段自带的声音。

混合镜的层都齐了，运行 `./make.sh comp SH010` 存成 `clips/ep{NNN}/SH010.mp4` 再登记。它总是从图层重新叠，换了哪一层，同一条命令再跑一遍就行。用着占位层时会拒绝。

**混合镜的声音**：默认用最底下那个有声音的层，一般就是模型出的人物或环境。要换就加 `--voice 层名`，不要片段声音写 `--voice none`；想每次都这样，写进 `look.json`。只取一层，几层声音要混在一起时，另做整集混音。

**作者自己的文件不会被盖掉。** 工程写出的文件在同目录的 `.made-by-kit.json` 里记了内容指纹，同名文件对不上指纹就停下来。确定不要了，给 `grade.py` 或 `./make.sh comp` 加 `--overwrite`。改过的字幕另存一个名字，别留在 `out/ep{NNN}.srt`。所有文件都要真的放在短剧目录里，指到外面的链接会被拒绝。

**没过质检的整集**存成 `out/ep{NNN}-未通过.mp4`，上一次合格的还在原处。

## 五、日常循环

| 改了什么 | 重跑什么 |
|---|---|
| 分镜的镜头时长 | `timeline` → 帧数变了的代码镜头 `final` → `episode` |
| 台词文字 | `timeline` → `episode`，画面不用重渲 |
| 镜头代码、公共道具 | `still` 看对 → `motion` → `final` → `episode` |
| 只改颜色 | 改 `look.json`，跑 `.venv/bin/python grade.py SH010 --quality final` → `episode` |
| 换了一条生成片段 | `.venv/bin/python qc.py clip <文件> --frames <帧数>` → `episode` |
| 换了混合镜的某一层 | `comp SH010` → `episode` |

没变的镜会沿用上次压好的，重新合成很快。

## 六、报错对照

| 提示 | 做法 |
|---|---|
| 另一个渲染正在跑 | 等它结束，或建 `renders/HOLD` 让它停下。这把锁只管同一用户、同一临时目录下由本工程开的渲染；作者自己打开的 Blender、Windows 上的渲染都拦不住，开跑前看一眼 |
| 代码或参数变了，旧帧挪到… | 改过代码时正常。没改代码就是这次的 `--spp`、`--pct` 和上次不同，停下来用回原来的参数。确认新帧没问题后，请作者删旧目录 |
| 某镜只有 N 帧，要用到第 M 帧 | 片段短了。重出，或回分镜改时长后重新导出 |
| 某片段是 30 fps，本集是 24 | 优先重新导出 24；接受抽帧就加 `--conform` |
| 第 N 帧坏了，已改名 | 重跑同一条 `final` 命令，只补这一帧 |
| 没找到中文字体 | `--font` 指一个字体文件 |
| 合成之后时间表又变了；报告和这个成片对不上 | 重跑 `./make.sh episode` |
| 不是本工程生成的，或生成后被改过 | 先看看那个文件是谁的。改名或挪走；确定不要了再加 `--overwrite` |
| 实际指向…，不在…里面 | 把文件真正复制进来，不用链接 |
| 本工程只收 SDR | 用它给出的命令转换，或在剪辑软件里导出 Rec.709 |
