---
name: fiction-video
description: >-
  把定稿分镜做成竖屏成片：逐镜决定用代码渲染、生视频模型、静帧、实拍、素材还是混合，写制作单与素材台账；用 Blender、FFmpeg、Python 渲染准确的道具、文字和图形，和生成片段叠在一起；先出占位样片看节奏，再合成整集并质检。用户说“把这一集做成片”“用代码做视频”“用 Blender 渲这一镜”“先出个 animatic”“生成的片段怎么和渲染的合到一起”“这镜用什么做法好”“合成整集”“查成片”时就用，即使没说 skill 名。只写提示词交给 fiction-visual-prompts，改镜头或时长交给 fiction-storyboard，点名要放到 Colab 或云端 GPU 上渲的交给 fiction-colab-render。本 skill 不调用生成接口。
  Turn a final storyboard into a finished vertical episode: pick a method per shot (code render, video model, still, live action, stock, hybrid), render accurate props and graphics with Blender and FFmpeg, composite them with generated clips, cut an animatic, assemble and QC. Use for making the video, code-driven shots, compositing or episode assembly. Send prompts to fiction-visual-prompts, shot changes to fiction-storyboard and cloud GPU rendering to fiction-colab-render.
license: MIT with Commons Clause v1.0 (see LICENSE)
compatibility: Agent Skills standard. Scripts need Node.js 22.5+. The optional shot kit needs Python 3.12+, FFmpeg and Blender 5.3; tested on macOS with Apple M4 only.
metadata:
  version: "0.1.0"
  suite: create-fiction-skills
---

# 成片制作

流水线的最后一步：把定稿的分镜变成能播放的一集。画面可以用代码渲染，可以用生视频模型，也可以在同一镜里叠起来用。

## 何时用 / 不用

- 有定稿分镜，要决定每镜用什么办法做、写制作单、出占位样片、渲染代码镜头、合成混合镜、拼整集、查成片。
- 只要提示词：交给 `fiction-visual-prompts`。改镜头设计、镜头时长、段的划分：交给 `fiction-storyboard`。改台词或戏：交给 `fiction-short-drama`。这里发现时长不对也不自己改，因为画面、声音、字幕都从分镜的时长推出来。
- 本机渲不动、渲的时候没法干别的活：静帧和动检仍在这里做，正式渲染交给 `fiction-colab-render`（可选，用作者自己的 Colab）。没装就在本机渲，按[选做法](references/choosing-a-method.md)里“时间对不上时”的顺序省。
- 兄弟 skill 没装时，不代做它们的事，交出材料和没跑的检查：
  - 缺 `fiction-storyboard`：给出要改的镜号、现在的时长和建议时长，请作者按 [SB §9.6](references/formats/storyboard.md) 手改 `storyboards/ep{NNN}.md`，再由本 skill 重跑 `storyboard-check`；台词认领对照的 `drama-check` 没有运行。
  - 缺 `fiction-visual-prompts`：给出要生成的段号、镜头画面和资产外观，请作者按 [SB §9.7](references/formats/prompts.md) 手写 `prompts/ep{NNN}-video.md`；`prompt-check` 没有运行。
  - 缺 `fiction-short-drama`：给出装不下的台词和镜长，请作者改 `episodes/ep{NNN}.md` 后再同步分镜；`drama-check` 与剧本 `lint` 没有运行。
- 本 skill **不调用任何生成接口**。生成类镜头由作者拿提示词去出片，再把文件交回来登记。

## 开始前

先读作者项目的 `AGENTS.md`「本书口径」、`.fiction/config.json`、`bible/sources.md`。没有项目骨架时请作者先用 `fiction-init`；没装就按 [SB §2](references/formats/project.md) 手工补齐。只缺 config 时按默认值继续，说明用的是 24 fps、1080x1920（[SB §8](references/formats/config.md)）。

要写或要改任何机读文件之前，先打开对应的摘录文件，照里面的格式写，不凭印象。

再按 [SB §4.1](references/formats/project.md) 读该集分镜、`visual/assets.md`、已有的 `production/ep{NNN}.md`；有生成镜头时读 `prompts/ep{NNN}-video.md`，用到外来素材时读 `production/sources.md`。下文路径都相对 `drama/{series}/`，命令在书根运行，`<series>` 换成剧目录名，`N` 换成集号。

## 流程

1. **过入口门槛。** 运行：

   ```sh
   node <本 skill 目录>/scripts/storyboard-check.mjs <series> --ep N
   ```

   要零阻断，且分镜 `状态：定稿`（[SB §9.6](references/formats/storyboard.md)）。没过就停下，把问题交回 `fiction-storyboard`；没装时请作者按摘录手修。时长还会变的分镜不值得渲染。

2. **逐镜选做法，写制作单。** 先给每段一个默认做法，再把该单独处理的镜挑出来写 `SH` 块（[SB §9.10](references/formats/production.md)）。逐镜问下面几句，拿不准时看[选做法](references/choosing-a-method.md)：

   | 问 | 倾向 |
   |---|---|
   | 有没有必须准的东西：指针、刻字、界面、地图、反复出现的道具 | 有：代码；或让代码负责那一层（混合） |
   | 有没有脸、手、对话 | 有：生成或实拍 |
   | 会不会反复改 | 会：代码，改一处只重渲一镜 |
   | 手边有没有能用的素材，或手机就能拍到 | 有：素材、实拍 |
   | 画面几乎不动 | 是：静帧推拉 |
   | 这台机器渲得动吗，作者愿意花多少生成费用 | 先试渲再答；费用由作者查平台计费 |

   与该段默认做法不同的 `SH` 块写清 `理由`。写完运行 `node <本 skill 目录>/scripts/production-check.mjs <series> --ep N`，修到零阻断，把每镜做法列给作者确认。作者同意正式渲染或生成的块才改成 `状态：已确认`。

3. **查环境，算时间。** 查 Blender、FFmpeg、Python 的版本和剩余磁盘。全用生成、实拍或素材时不需要 Blender。要用模板工程就把 `<本 skill 目录>/assets/shot-kit/` 整个复制到 `production/kit/`，用法见[工程说明](references/kit-guide.md)。安装软件、下载依赖前先问作者。有代码镜头时，按正片画质试渲 3 帧，乘上帧数报出总时长，作者点头再开正式渲染。

4. **导出时间表。**

   ```sh
   node <本 skill 目录>/scripts/production-check.mjs <series> --ep N --timeline
   ```

   输出是 JSON，存成 `production/kit/timeline.json`（在工程里用 `./make.sh timeline`）。画面、声音、字幕只认这一份，不在别处另写时长。

5. **先出占位样片（animatic）。** 所有没做好的镜用卡片顶上，卡片写着镜号、做法、画面摘要和台词。第一天就把整集从头看一遍：哪镜太赶，哪句台词念不完，哪里拖。节奏不对就交回 `fiction-storyboard` 改镜头时长，再从第 1 步走一遍。这一步最省钱，不要跳过。

6. **做代码镜头**（细节见[代码镜头](references/code-rendered-shots.md)）。按这个顺序，前一道没过不进下一道：
   1. 静帧接触表：主体认不认得出、挡没挡住、曝光对不对，外观和 `visual/assets.md` 一致不一致。自己打开图看，再给作者看。
   2. 低清动检：走位、起停、运镜。
   3. 正式渲染：放后台，同一台机器同时只跑一个 Blender。要让出机器就建 `HOLD` 文件；中断后重跑同一条命令，只补缺的帧。已经由 `fiction-colab-render` 渲过的镜不要再在本机跑 `final`，显卡不同，旧帧会被挪走重渲。
   4. 逐帧解码查坏帧，再调色出片。颜色不对只改调色，不重渲。

7. **接生成镜头。** 确认对应段的提示词块已由作者确认；没有提示词就交给 `fiction-visual-prompts`。作者出片后把文件放进 `production/clips/ep{NNN}/`，核对帧率、帧数、画幅。模型给的片段常常比分镜长，按时间表截取；短了就回去重出或改分镜，不用慢放凑。HDR 或广色域的片段先转成 SDR 再用，工程会停下来并给出转换命令。生成工具名和版本、使用条款登记到 `production/sources.md`（[SB §9.11](references/formats/production.md)）。

8. **叠混合镜**（做法与接缝见[混合与接缝](references/mixing-sources.md)）。五种常用组合：
   - **代码静帧当参考图**：渲一张准确的道具图，交给生视频模型当首帧或参考图，让它去做动作。
   - **代码前景叠模型背景**（背景层另写提示词，段提示词里带着前景道具，不能直接用）：代码渲道具、屏幕内容、图形，带透明通道，叠在模型出的人物或环境上。
   - **灰模预演**：代码先搭粗模定机位和节奏，再决定哪几镜换成生成或实拍。
   - **静帧加视差**：把一张图拆成前后几层，各层推的幅度不同。
   - **全片统一收口**：调色、颗粒、底噪在合成时统一加，不同来源才像一部片子。

   先用占位背景把接缝调好，再去等真正的背景。图层齐了用 `./make.sh comp <镜号>` 存成整镜，默认带上最底下那个有声音的层的原声，换层用 `--voice`。接缝先查光向，再查透视、虚化、黑位、颗粒、帧率。

9. **合成整集。** 声音、字幕、响度见[声音与交付](references/sound-and-delivery.md)。每镜做完就把制作单里那一块改成 `状态：已出` 并填 `文件`，重跑 `production-check`。全部完成后把制作单改成 `状态：定稿`，此时缺片段会变成阻断。

10. **质检与发布前核对。** 机器查规格、黑屏、停帧；人从头看一遍、戴耳机听一遍；最后逐条对 `production/sources.md`：许可允不允许这样用、署名写没写、平台要不要披露 AI 内容。发布由作者决定。

**改动之后**：分镜改了时长，先过第 1 步，重新导出时间表，再合成一次。帧数变了的代码镜头重渲，片段不够长的生成镜头重出，其余的沿用。只改台词文字不用重渲画面。

## 检查

- 每镜恰好一个负责的块，段号、镜号、素材号都存在，已出的块文件存在，时间表的帧区间换算。[脚本]
- 台账每条有类型、来源、许可；`待核` 的一直提示。[脚本]
- 用模板工程时：帧齐不齐、坏没坏，成片的尺寸、恒定帧率、总帧数、音轨长度、色彩标记、黑屏，报告是否对应当前的成片和时间表。停帧取的是合成时逐镜量下的结果。[脚本]
- 脚本的“通过”只管上面这些。初稿的制作单缺块、没出片只是建议，定稿才阻断；整集质检通过时，里面仍可能有占位卡片和占位层，要看它列出的数目。[模型]
- 做法选得合不合适，图层拆得对不对，道具外观与资产库一致，接缝处光向、透视、虚化、黑位对得上。看过图再说，不凭渲染成功就报通过。[模型]
- 画面没有提前泄底：代码渲的刻字、暗格同样受揭示集约束（[SB §9.9](references/formats/storyboard.md)）。[模型]
- 开始长时间渲染、付费生成、装软件；节奏、表演、声音好不好；许可是否真的允许；是否发布。[作者]

## 产出

- `production/ep{NNN}.md` 制作单，`production/sources.md` 素材台账。
- `production/clips/ep{NNN}/` 各镜成片段；用模板工程时，整集在 `production/kit/out/`。体积大，默认不进 git。
- 汇报：各做法的镜数与已出镜数／渲染用时与每帧中位数／哪些机器查过、结果如何／**哪些只能人看、人听，还没人看过听过的照实说**／还在用占位的镜／台账里待核的许可／需要作者决定的事。

## 参考文档

| 遇到什么 | 读哪份 |
|---|---|
| 拿不准一镜用什么做法，或作者嫌贵、嫌慢 | [选做法](references/choosing-a-method.md) |
| 写代码镜头、排查渲染问题、几个模型分工写镜头 | [代码镜头](references/code-rendered-shots.md) |
| 同一镜叠不同来源，或整集看着不像一部片子 | [混合与接缝](references/mixing-sources.md) |
| 配音、音效、字幕、响度、许可、披露、导出规格 | [声音与交付](references/sound-and-delivery.md) |
| 用 `assets/shot-kit/` 模板工程 | [工程说明](references/kit-guide.md) |
| 写制作单、素材台账之前 | [SB §9.10–§9.11](references/formats/production.md) |
| 读分镜、资产外观、揭示边界 | [SB §9.4–§9.6、§9.9](references/formats/storyboard.md) |
| 核对提示词块与状态 | [SB §9.7–§9.8](references/formats/prompts.md) |
| 改帧率、尺寸、流水线终点 | [SB §8](references/formats/config.md) |
| 确认路径、必读文件、写回时机 | [SB §1–§5](references/formats/project.md) |
