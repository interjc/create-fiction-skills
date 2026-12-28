# create-fiction-skills

A source-available suite of Agent Skills (MIT with Commons Clause: free to use, including for commercial writing, but not for sale) for writing **Chinese** web novels and vertical short dramas: **web novel → episodic script → storyboard → image / video prompts → finished video**. It includes 14 pipeline-split skills; any stage can serve as the stopping point—writing only the web novel is a complete workflow on its own.

The method is generalized from the actual production workflow of a serialized web novel of 600+ chapters. The author leads, while AI handles research, drafting, review, and bookkeeping.

中文版：[README.md](README.md)

## Features

- **Web novel straight to short drama**: The short-drama skills read the same story bible (characters, foreshadowing, timeline) directly and maintain a "chapter → episode" mapping in `adaptation-map.md`, avoiding adaptation from scratch.
- **One category, one primary write entry**: `bible/sources.md` specifies which single file owns each type of information, when to read it, and when to write it. Story bibles are human-readable Markdown—no JSON required.
- **Foreshadowing due / overdue scan**: The foreshadowing table includes a planned payoff chapter, allowing scripts to detect due, overdue, and long-dormant threads.
- **Works with existing manuscripts**: `fiction-init` can import existing drafts and reverse-extract a story bible, not just start books from scratch.
- **Reproducible eval fixtures**: `evals/fixtures/` includes a chapter seeded with lore contradictions, timeline mismatches, and AI-isms, paired with an answer key for regression testing review skills.
- **Honest check labeling**: Every skill labels checks as `[脚本]` (script-checked), `[模型]` (model-judged), or `[作者]` (author-judged), making clear what scripts guarantee versus what relies on the model or author.
- **All the way to video**: Choose per shot between code rendering, video models, stills, live action, stock or a hybrid, then assemble the episode from a single timeline. See [Making the Video](#making-the-video-code-local-tools-and-video-models-together).
- **Spoiler-safe visuals**: The storyboard and prompt stages start with a spoiler-filtered brief, and use an asset registry and continuity locks to keep characters and scenes consistent across episodes.

## Honest Notes

- Markdown files are the single source of truth; scripts only perform mechanical checks (word count, formatting, sanitization, banned words, due foreshadowing, presence of continuity lock terms, etc.) and do not judge prose quality.
- Check scripts have zero external dependencies, use only built-in `node:` modules, and require Node.js 22.5+. The rendering and assembly kit for the video stage is separate: it needs Python and FFmpeg, plus Blender for code-rendered shots.
- `fiction-publish` is **experimental**, operates through your logged-in browser, and currently supports Fanqie Novel only.
- Provider "dialect cards" for prompts were only verified on the check date stated on each card; provider APIs and syntax change, so confirm against official docs before use.
- This suite **does not call any image or video generation APIs**. For generated footage it writes prompts and lists a manifest for you to confirm, and you run the generation yourself. Code-rendered footage is rendered on your own machine.

## Installation

### Claude Code (Plugin Marketplace)

```text
/plugin marketplace add interjc/create-fiction-skills
/plugin install create-fiction@create-fiction-skills
/plugin install create-fiction-extras@create-fiction-skills
```

Two plugins:

- `create-fiction`: The 11 core skills.
- `create-fiction-extras`: Optional `fiction-colab-render` (render code shots on a Colab GPU), `fiction-story-db` (story index), and experimental `fiction-publish`.

### Other Hosts

Install with the skills CLI (needs Node.js 22.20+). It installs into the current project by default, so run it inside your book directory:

```bash
npx skills add interjc/create-fiction-skills
```

Or copy the entire `skills/<name>/` directory into your host's skills directory (following the Agent Skills specification). Each skill bundles the scripts and contract excerpts it uses and can be installed standalone.

### Requirements

- All scripts: Node.js 22.5+; `fiction-story-db` uses `node:sqlite`.
- Video stage only: FFmpeg and Python 3.12+, plus Blender 5.3 for code-rendered shots. Tested versions are listed in the [kit README](skills/fiction-video/assets/shot-kit/README.md) (Chinese).

## Quick Start

Inside your book project directory, just talk to the AI.

**1. Start a book from scratch**

> 我想写一本都市悬疑网文，主角是个修钟表的，帮我开书。  
> *I want to write an urban suspense web novel with a watchmaker protagonist—help me start the book.*

Start with `fiction-planner` to sharpen a vague idea into a premise with clear selling points, then use `fiction-init` to set up the project, return to `fiction-planner` for the blurb and volume plan, and use `fiction-chapter` to write chapter by chapter.

**2. Import an existing manuscript and continue writing**

> 我有 30 章旧稿在 manuscript/ 里，导入并整理出故事档案，然后告诉我伏笔哪些该收了。  
> *I have 30 existing chapters in manuscript/—import them, organize the story bible, and tell me which foreshadowing threads are ready to pay off.*

`fiction-init` imports the draft and reverse-extracts the story bible; `fiction-continuity` checks foreshadowing and the timeline.

**3. Adapt written chapters into a vertical short drama, through storyboards and prompts**

> 把前 3 章改成竖屏短剧，每集 80 秒左右，写到图片和视频提示词为止。  
> *Adapt the first 3 chapters into a vertical short drama at around 80 seconds per episode, through image and video prompts.*

`fiction-short-drama` adapts the chapters into episodic scripts, `fiction-storyboard` breaks them into storyboards, and `fiction-visual-prompts` writes the prompts.

When unsure where to start, turn to `fiction-workflow`: ask it "where is the project at?" or "what should I do next?"—it reads project state, helps set your endpoint, and hands the next step to the matching skill.

## Making the Video: Code, Local Tools and Video Models Together

The suite no longer stops at prompts. `fiction-video` picks up from the storyboard and turns an episode into something you can play. Not every frame has to come from a video model: the LLM writes scripts, Blender, FFmpeg and Python on your own machine render part of the footage, and that footage is cut together with model-generated clips, sometimes inside a single shot.

### How this differs from using a video model alone

Video models are quick and lively with people. Being exact is hard for them, and so is changing one thing. Clock hands drift, lettering changes, and nudging one object means regenerating a shot in which everything else may move too.

In code, positions, times and lettering are numbers in a file. Hands set to ten past three stay there in every shot. If a lamp looks dim, you change one number and re-render that shot only. The cost is time on your own machine, and code is poor at realistic faces and hands.

The strengths are complementary, so you choose per shot.

### Six methods and what each suits

| Method | Good for | Not good for |
|---|---|---|
| Code | Objects, machinery, buildings, maps, interfaces, lettering; anything exact or often revised | Realistic faces, hands, free cloth motion |
| Generated | Performance, dialogue, water, fire, smoke | Hands of a clock, engraving, exact counts |
| Still | Empty shots, keepsakes, memories, with a slow push-in | Shots that must show an action |
| Live action | Hands and real props, often just a phone | Sets, actors, effects |
| Stock | Generic inserts, archive footage with a usable license | Specific characters or props |
| Hybrid | Part must be exact, part must feel alive | Layers that keep crossing in front of each other |

The choice is recorded in a production sheet, `production/ep001.md`: a default per segment, then the few shots that need their own treatment. Episode 1 of the demo book has 22 shots, and 4 of them are handled separately.

### Mixing inside one shot

Demo book, episode 1, SH010: an old mantel clock stopped at ten past three in the foreground, with a blurred Lin Yan standing behind it.

![SH010 layers: clock layer, AI-generated background, composite](docs/media/sh010-layers.jpg)

- The **clock layer** is rendered in Blender with a transparent background. The felt under the clock is rendered with it, so the contact shadow comes for free.
- The **background layer** comes from a video model. The one shown here was generated with Gemini Omni 1.2 Flash. It took two tries, plus a little blur added locally. The prompt, and what went wrong the first time, are in section 5 of [`mixing-sources.md`](skills/fiction-video/references/mixing-sources.md) (in Chinese). Until the real background arrives, you can fix the seam against a placeholder plate drawn by a script.
- **Compositing** starts with light direction: the door is on the left, so both the clock and the person are lit from the left. Perspective, blur and black level come next, and one layer of grain goes over the whole film at the end.

You can also hand an accurate code-rendered still to the model as a first frame and let it add the motion, or block out camera and timing with rough geometry before deciding which shots to generate or film.

### Five steps

Once the storyboard is final, tell the AI:

> 把第 1 集做成片。先帮我定每一镜用什么办法做，再出个占位样片看节奏。
>
> *Turn episode 1 into a video. First decide how each shot should be made, then give me a placeholder cut so I can check the pacing.*

1. **Choose methods**: the AI writes the production sheet and you confirm it.
2. **Watch the animatic**: unfinished shots appear as cards with their picture notes and lines. If the pacing is off, change shot lengths in the storyboard.
3. **Make the shots**: code shots go through stills, a low-res motion check, then the full render. For generated shots, you run the prompts yourself and hand back the files.
4. **Assemble**: picture, sound and subtitles all follow one timeline, with size, frame rate and grain unified.
5. **Check**: scripts look for missing frames, black screens and frozen pictures. You watch and listen, then go through asset licenses and the platform's AI disclosure rules.

![Episode 1 contact sheet: SH010 and SH020 are finished shots, the rest are placeholder cards](docs/media/ep001-animatic.jpg)

### Measured results and limits

Measured on 2026-12-26 on an Apple M4 Mac with 16 GB of memory, Blender 5.3, 1080x1920 at 24 fps:

| What | Time |
|---|---|
| All-placeholder cut, 22 shots, 85 s | 23 s |
| SH010 clock layer, 3 s, 72 frames | 6 min 17 s, about 5.1 s per frame |
| SH020 tag flip, 5 s, 120 frames | 10 min 4 s, about 4.7 s per frame |
| Intermediate EXR files for both shots | about 2.2 GB in total |

- The full workflow has run on this one machine only. Windows is untested. Linux with an NVIDIA GPU has only been tried for final renders of code shots, on a Colab T4.
- If rendering ties up your computer, the optional `fiction-colab-render` sends final renders to your own Google Colab. The two shots above took 2.6 s and 3.0 s per frame on a T4, and dropped sessions resume automatically. It renders 3 trial frames and reports time and cost before you commit.
- Only 2 of the 22 demo shots are done, and the generated background clip is not in the repository, so there is no complete finished episode here.
- Scripts cannot tell whether the result looks or sounds good. The only automatic sound is a faint room tone. Voices, effects and music are up to you.
- It still calls no generation API. You produce the generated shots yourself.
- Blender, FFmpeg and Python are needed for this stage only. Novels, scripts, storyboards and prompts work without them.

### Case study and course

*GAME OF TOKENS* is a 140-second short made with the same approach: every frame was built by AI-written Python scripts and rendered in Blender, with no video model involved. The main score came from a music model. [Bilibili](https://www.bilibili.com/video/BV1GASgzREVE/) · [YouTube](https://youtu.be/zNIEyy0cSAM)

The process, the rework log and a 10-second single-shot exercise are covered in a Chinese-language course: [Making video with code: LLM + Blender](https://justincourse.com/courses/ai-edge/code-driven-video-llm-blender).

## Skills Overview

| Skill | Plugin | What It Does | Bundled Scripts |
|---|---|---|---|
| `fiction-workflow` | create-fiction | Entry point: inspects stage and per-episode progress, sets endpoint, routes next step | status |
| `fiction-init` | create-fiction | Scaffolds a book; imports drafts & reverse-extracts story bible; updates freeze checklist | lint, length |
| `fiction-planner` | create-fiction | Ideation, title & synopsis, opening three chapters, book & volume outlines, hooks & daily cadence | foreshadow-scan |
| `fiction-chapter` | create-fiction | Six-step single-chapter loop: check lore, outline, draft, script-check, write back | brief, length, lint, foreshadow-scan |
| `fiction-review` | create-fiction | Chapter review, approved revision, de-AI-ifying prose, cross-chapter verification | length, lint, foreshadow-scan |
| `fiction-continuity` | create-fiction | Story bible read/write protocol: foreshadowing, subplots, characters, timeline, conflict handling | foreshadow-scan, brief |
| `fiction-craft` | create-fiction | Craft library, genre packs, and per-book style guide | (none) |
| `fiction-short-drama` | create-fiction | Adapted or original vertical short drama: episode outlines, hooks, paywall beats, script checks | drama-check, lint |
| `fiction-storyboard` | create-fiction | Breaks scripts into "segment → shot" storyboards; builds minimal asset entries & continuity table | storyboard-check, drama-check |
| `fiction-visual-prompts` | create-fiction | Turns storyboards into reference image, keyframe, and video prompts; dialect cards; pre-gen confirmation | prompt-check, storyboard-check |
| `fiction-video` | create-fiction | Picks a method per shot, renders code shots, composites them with generated clips, cuts an animatic, assembles and checks the episode | production-check, storyboard-check |
| `fiction-colab-render` | create-fiction-extras | Optional: final rendering, frame check and grading of code shots on a Google Colab GPU, resuming after disconnects | (none; ships a Python template) |
| `fiction-story-db` | create-fiction-extras | Optional: rebuildable SQLite index for 300+ chapter serials | story-db suite (`node:sqlite`) |
| `fiction-publish` | create-fiction-extras | Experimental: scheduled Fanqie Novel publishing and status verification | length |

## Demo Book

`examples/demo-book/` is a small original demo book that also serves as a fixture for scripts and evals:

- Complete story bible: `bible/` (worldbuilding, characters, timeline, foreshadowing, subplots, style guide, etc.).
- 3 web novel chapters: `chapters/1/1` to `chapters/1/3`.
- Short drama *The Stopped Clock* (`drama/stopped-clock/`): 3 episode scripts, plus storyboards, visual asset registry, continuity table, and image/video prompts for those 3 episodes, and a production sheet for episode 1.

The seeded test draft is in `evals/fixtures/flawed-chapter/`, containing one flawed chapter and an answer key. `evals/prepare.mjs` prepares a draft book root for eval cases, and `evals/diff.mjs` compares changes before and after a run.

Run checks on the demo book (from the repository root):

```bash
node skills/fiction-short-drama/scripts/drama-check.mjs stopped-clock --root examples/demo-book
node skills/fiction-storyboard/scripts/storyboard-check.mjs stopped-clock --root examples/demo-book
node skills/fiction-visual-prompts/scripts/prompt-check.mjs stopped-clock --root examples/demo-book
node skills/fiction-video/scripts/production-check.mjs stopped-clock --root examples/demo-book
node skills/fiction-workflow/scripts/status.mjs --root examples/demo-book
```

The script and storyboard checks should report 0 blocking errors; the prompt check emits a few "advisory" notices (such as lock terms not appearing verbatim), which are non-blocking; the production check notes that shots are still pending, also non-blocking. To see how scripts report issues on the seeded draft, run:

```bash
node skills/fiction-review/scripts/lint.mjs 4 --root evals/fixtures/flawed-chapter
```

## Repository Structure

```text
.claude-plugin/marketplace.json   Manifest for the two plugins
skills/<name>/                    Individual skills: SKILL.md, references/, scripts/, assets/
skills/fiction-video/assets/shot-kit/   Rendering and assembly template (Python + Blender + FFmpeg)
skills/fiction-colab-render/assets/colab-kit/   Scripts that hand rendering to Colab; copied into the kit above
shared/lib/                       Single source of truth for shared script code
shared/manifest.json              Which scripts each skill bundles
examples/demo-book/               Original demo book
evals/                            Eval fixtures and helper scripts
docs/media/                       README images
docs/spec/                        Shared format contracts for skills and scripts
docs/agent-team/                  Development board, decisions and lessons
tools/                            validate.mjs, sync-shared.mjs
```

## Development

```bash
npm run validate   # Repo-wide structure and de-book-term validation
npm test           # node --test for scripts and tools
npm run sync       # Copy shared/lib/ into each skill
```

Maintain shared code only in `shared/lib/` and distribute changes with `npm run sync`; do not edit the copies inside individual skills directly. Use only original content from `examples/demo-book/` in examples and docs. Run `npm run validate` and `npm test` before committing.

### How this repo is developed

This repository is built with the [subagent-team](https://github.com/interjc/subagent-team-skills) method: the main session acts as director (orchestration and acceptance), in-house subagents design and review, and external agents (agy, Codex CLI, OpenCode) take drafting, rework and cross-review. The task board, decisions (D-01…), lessons and progress live in [`docs/agent-team/`](docs/agent-team/README.md), so anyone can pick up or reproduce the work.

To keep developing the same way, install the matching skills (`subagent-team`, `cli-agent-delegation`, `agent-handover`):

```bash
# Claude Code (plugin: three skills plus two read-only reviewer agents)
claude plugin marketplace add interjc/subagent-team-skills
claude plugin install subagent-team@subagent-team-skills
```

```bash
# Any other agent that supports Agent Skills (skills CLI)
npx skills add interjc/subagent-team-skills
```

```bash
# Codex
codex plugin marketplace add https://github.com/interjc/subagent-team-skills
codex plugin add subagent-team@subagent-team-skills
```

Restart the agent afterwards. See that repository's README for external-agent setup and quota handling.

## References & Acknowledgements

The following open-source projects inspired parts of our approach. All borrowing is strictly at the **idea level**: formats and wording are original, and no files were copied, so no Apache NOTICE is included.

| Project | License | Ideas Borrowed |
|---|---|---|
| [short-drama-factory](https://github.com/lixiaoxiao9888-create/short-drama-factory) | MIT | Per-episode length and episode-count ratios, tiered paywall beats and hard rules, cold-open taboos, four-gear episode pacing, OS / VO usage rules, trimming threads and merging characters during adaptation; script shootability checks (negative pseudo-actions, consecutive pure dialogue, OS / VO quotas and no-opening rule) |
| [short-drama](https://github.com/0xsline/short-drama) | MIT | Cliffhanger suspense patterns, ratios of key episodes and strong-hook episodes, tasks required of free episodes |
| [shuohao-skills](https://github.com/eternityspring/shuohao-skills) | Apache-2.0 | Cold opens must carry motion, "scripts govern drama, storyboards govern shooting", one main plot plus one subplot, character tiering, batched episode writing and revision discipline; two-level "segment (single generation) → shot" storyboard structure with default durations, dialogue fitting within shots, shots claiming source script lines |
| [drama-skills](https://github.com/zenstory-ai/drama-skills) | MIT | Adapt only owned or licensed works; staged Markdown documents as source of truth; three-layer visual asset boundary ("identity / stage state / single-shot action"); continuity lock terms with "exempt when reference image is attached"; prompt dialect cards; batch confirmation before paid generation; editing shots without renumbering; tiered review findings (only hard and reviewed constraints can fail a draft); confrontations judged by leverage, with earned breakthroughs; a threshold and exemptions for repeated formulas across episodes; opening types chosen by genre; a per-episode hand-off state for the next episode |
| [screenwriting-skills](https://github.com/jtydhr88/screenwriting-skills) | MIT | Action lines describe only what can be seen and heard |
| [awesome-short-drama-skills](https://github.com/UnderleveledBuilder/awesome-short-drama-skills) | CC0-1.0 | Short-drama skill ecosystem index, used for survey reference |
| [inkos](https://github.com/Narcooo/inkos) | AGPL-3.0 | One idea only: a static frame can only capture a single moment; no code or text copied |

## License

Starting 2026-11-23, this project is licensed under [MIT with Commons Clause v1.0](LICENSE).

- Free use, modification and redistribution are permitted, including use in commercial work, subject to the license terms.
- Novels, scripts, storyboards, prompts and videos you make with these skills are yours; this license does not restrict them.
- You may not sell the project or a product or service whose value derives entirely or substantially from its functionality (for example, a paid skill bundle or a paid prompt pack). This includes paid hosting, consulting or support when that condition is met.
- When redistributing the original or modified project, retain the copyright notice, the MIT permission notice and the Commons Clause notice.

This is a source-available license, not an OSI-approved open-source license. Previously released MIT versions remain under MIT; this change does not revoke existing MIT grants. The full license text controls.
