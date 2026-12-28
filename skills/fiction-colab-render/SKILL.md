---
name: fiction-colab-render
description: >-
  把成片阶段最吃机器的一步（Blender 代码镜头的正式渲染、查帧、调色出片）交给 Google Colab 的 GPU，本机只传文件：先试渲 3 帧报时间和计算单元，作者同意后渲染，边渲边把帧拉回来，断线自动续，结束关会话。用户说“电脑太卡了，放到 Colab 上渲”“本机渲不动”“CPU 吃不消”“用云端 GPU 渲这一镜”“Colab 断了接着渲”“用 Colab 跑 FFmpeg 划不划算”时就用，即使没说 skill 名。选做法、写镜头代码、合成整集交给 fiction-video；本 skill 不做生视频，也不用多个账号凑额度。
  Offload final rendering of Blender code shots to a Google Colab GPU while the local machine only transfers files: trial cost estimate, resumable rendering, frame check, grading, automatic session shutdown. Use when the local machine is too slow or freezes, for cloud GPU rendering, or to resume a dropped Colab render. Shot design, code and episode assembly belong to fiction-video.
license: MIT with Commons Clause v1.0 (see LICENSE)
compatibility: Agent Skills standard. Needs a Google account with Colab access, google-colab-cli, Python 3.12+, and the shot kit from fiction-video. Tested on macOS (Apple M4) with a Colab T4 only.
metadata:
  version: "0.1.0"
  suite: create-fiction-skills
---

# Colab 渲染

成片阶段的可选一步：代码镜头已经在本机看对了，正式渲染这一段交给 Colab 的 GPU，作者的电脑腾出来干别的。

## 何时用 / 不用

- 作者的电脑渲得太慢、渲的时候没法干别的活，或者正式渲染估出来要几个小时。
- 渲到一半 Colab 断了、本机关过机，要接着渲。
- 作者问某个渲染或 FFmpeg 任务值不值得放到 Colab：看[什么该搬](references/lessons.md)第一节，照实说，不值得就劝他留在本机。
- 选做法、写镜头代码、看静帧和动检、合成整集：交给 `fiction-video`。没装时，这里只能渲已经有 `production/kit/` 的项目；没有工程就停下，请作者先装 `fiction-video`，或者按[经验与排错](references/lessons.md)第七节给自己的工程改写脚本。
- 用生视频模型出片不归这里，本 skill 不调用任何生成接口。

## 开始前

先读作者项目的 `AGENTS.md`「本书口径」、`.fiction/config.json`、`bible/sources.md`。没有项目骨架时请作者先用 `fiction-init`；没装就按 [SB §2](references/formats/project.md) 手工补齐。只缺 config 时按默认值继续并说明。

要写或要改任何机读文件之前，先打开对应的摘录文件，照里面的格式写，不凭印象。本 skill 只会改制作单里镜头块的状态和文件（[SB §9.10](references/formats/production.md)）。

下文路径相对 `drama/{series}/production/kit/`，命令也在那里运行。

## 流程

1. **确认镜头可以渲了。** 制作单里这一镜是 `状态：已确认`，静帧接触表和低清动检都看过。云上渲错一遍一样花钱，所以这两道关留在本机做，它们只要一两分钟。没过就交回 `fiction-video`。

2. **问作者三件事，都同意才往下走。**
   - 这一镜的工程文件（代码、贴图、时间表里整集的画面描述和台词）会上传到他自己的 Colab。放好脚本后可用 `--list` 列出清单，不联网。
   - 会花他账号里的计算单元。
   - 没装 `colab` 命令时，要联网装 `google-colab-cli`，由他本人在浏览器里登录。凭证不经你的手，见[账号与额度](references/lessons.md)第四节。

3. **放好脚本。** 把 `<本 skill 目录>/assets/colab-kit/` 整个复制成 `production/kit/colab/`。`colab usage` 能报出余额，就说明登录好了。

4. **试渲，报账。**

   ```sh
   python3 colab/colab_render.py SH010 SH020@16 --trial
   ```

   `@16` 是这一镜的采样数，要和本机看样时用的一致。它会渲头、中、尾 3 帧，报出整镜的分钟数、计算单元和余额。打开这几帧看一眼，再把时间和费用告诉作者，**等他点头**。这三帧之后会沿用，不白花。

5. **正式渲染。** 去掉 `--trial`，放后台跑。完整渲染、查坏帧、调色都在 Colab 上做完，EXR 和成片段随做随拉回来，位置和 `./make.sh final` 一样。

   - 中断了就重跑同一条命令，只补缺的帧。Colab 断线会自动换一台，不用管。
   - 本机要开着、连着网，不然帧拉不回来。macOS 上可在命令前加 `caffeinate -i`。
   - 停下来说“旧帧对不上”时，先弄清是代码真改过，还是采样数写错了；确定要重渲才加 `--replace`，旧帧会改名留着。
   - 报“没申请到”时不扣费。换型号或晚点再来，不要连着反复试。

6. **收尾。** 确认输出里有“会话已关闭”；没有就运行 `colab sessions` 查，还在就 `colab stop -s fiction-render`。抽几帧打开看，再把制作单里这一块改成 `状态：已出` 并填 `文件`（混合镜先交 `fiction-video` 叠层存成整镜再填），然后交回 `fiction-video` 合成整集。

**渲完以后**：只改颜色，在本机改 `look.json` 重跑 `grade.py`。**不要对这一镜再跑 `./make.sh final`**：本机显卡不同，工程会把 Colab 渲的帧当成旧帧挪走，从头重渲。改了镜头代码，就重复第 4、5 步并加 `--replace`。

## 检查

- 镜号存在、没用本机才有的路径、`DEPENDS` 的文件都在、成片段的位置可以写，都在开机器之前查。镜头的 `ALPHA` 写成算式时，成片段的位置要等搭过场景才查得到。[脚本]
- 旧帧和这次的代码、参数、显卡是不是同一版；本机的帧和查帧之后的那套内容一致；会话关掉了，确认不了就报失败。[脚本]
- 试渲的画面和本机看样时一致，没有缺贴图、缺字体、发黑。打开图看，不凭渲染成功就报通过。[模型]
- 值不值得搬：GPU 的活搬，CPU 的活留下；传输时间算进去。[模型]
- 上传工程、花计算单元、装软件、登录账号、开始长时间渲染。[作者]

## 产出

- `renders/ep{NNN}/final/<镜号>/` 的 EXR，`production/clips/ep{NNN}/` 的成片段（混合镜在 `layers/`）。体积大，默认不进 git。
- 汇报：各镜帧数与每帧用时／花了多少计算单元、余额多少／中途断过几次、有没有重画／**会话是否已确认关闭**／哪些画面看过、哪些还没人看／需要作者决定的事。

## 参考文档

| 遇到什么 | 读哪份 |
|---|---|
| 判断值不值得搬、挑 GPU、账号规定、报错、给自己的工程写远程脚本 | [经验与排错](references/lessons.md) |
| 脚本的依赖、选项、实测数据、没测过的情况 | [脚本说明](assets/colab-kit/README.md) |
| 改制作单里镜头的状态和文件 | [SB §9.10](references/formats/production.md) |
| 确认路径、必读文件、写回时机 | [SB §1–§5](references/formats/project.md) |
