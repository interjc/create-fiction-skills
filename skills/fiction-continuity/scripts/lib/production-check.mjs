import { directMain, EXIT, failLevel, finding, integer, lexical, runCli } from './cli.mjs';
import { requireConfig } from './config.mjs';
import { selectedEpisodeRange } from './drama.mjs';
import { buildTimeline, parseMaterials, parseProduction, ROUTES, seriesFile } from './production.mjs';
import { episodeFileNumber, episodeFilename, parsePromptFile, parseVisualAssets } from './visual.mjs';
import { checkExit, checkSummary, filesIn, findingLines, loadStoryboard, numberInRange, readParsed, seriesBase } from './visual-project.mjs';

/** 这些规则出问题时，时间表会对不上分镜或做法，不能导出。 */
const STRUCTURAL = new Set(['pd-title', 'pd-storyboard', 'pd-meta', 'pd-heading', 'pd-id', 'pd-route', 'pd-layers', 'pd-status', 'pd-frames']);
/** 解析器丢掉或认错一个镜头，后面每一镜的帧区间都会跟着错，所以算作“无法解析出镜头”。 */
const LOST_SHOTS = new Set(['sb-heading', 'sb-id', 'sb-shot-seconds']);

const ratio = ([w, h]) => {
  const gcd = (a, b) => b ? gcd(b, a % b) : a;
  const d = gcd(w, h);
  return d ? `${w / d}:${h / d}` : null;
};

function load(root, slug, config) {
  const base = seriesBase(root, slug);
  const assets = readParsed(root, `${base}/visual/assets.md`, parseVisualAssets);
  return { root, base, config, metadata: assets.metadata,
    aspect: assets.metadata?.aspect_ratio ?? config.visual.aspect_ratio,
    materials: readParsed(root, `${base}/production/sources.md`, parseMaterials) };
}

function checkMaterials({ root, base, materials }) {
  return [...materials.errors, ...materials.items.filter(item => item.output && !seriesFile(root, base, item.output))
    .map(item => finding('mat-file', item.file, '台账里的文件不存在或不在短剧目录内',
      { line: item.output_line, excerpt: item.output, level: 'suggest' }))];
}

function checkEpisode(data, file) {
  const { root, base, config } = data;
  const { items: [sheet], errors } = readParsed(root, file, parseProduction, config.production);
  const findings = [...errors];
  const add = (rule, message, options) => findings.push(finding(rule, file, message, { line: 1, ...options }));
  const { episode, blocks } = sheet;
  const cover = sheet.status === 'final' ? 'block' : 'suggest';
  const active = blocks.filter(block => block.status !== 'void');
  const exists = output => seriesFile(root, base, output);

  const storyboard = episode === null ? { items: [], errors: [] } : loadStoryboard(root, base, episode);
  const lost = storyboard.errors.find(error => LOST_SHOTS.has(error.rule));
  const usable = storyboard.items.length > 0 && !lost;
  if (!storyboard.items.length) add('pd-storyboard', '没有同号分镜', { hint: '先写分镜，再定做法' });
  else if (lost) add('pd-storyboard', `分镜无法可靠地解析出镜头：${lost.message}${lost.line ? `（分镜第 ${lost.line} 行）` : ''}`,
    { excerpt: lost.excerpt, hint: '先让 storyboard-check 零阻断' });

  const segments = new Map(usable ? storyboard.items[0].segments.map(item => [item.key, item]) : []);
  const segmentOf = new Map([...segments.values()].flatMap(item => [[item.key, item], ...item.shots.map(shot => [shot.key, item])]));
  const timeline = usable && sheet.fps && sheet.width ? buildTimeline(sheet, storyboard.items[0], exists) : null;
  for (const shot of timeline?.shots ?? []) if (shot.frames < 1) {
    add('pd-frames', `按 ${sheet.fps} fps 换算后不足 1 帧`, { excerpt: shot.id, hint: '在分镜里加长这一镜，或提高帧率' });
  }
  if (usable) {
    const keys = new Set(active.map(block => block.key));
    for (const block of blocks) if (!segmentOf.has(block.key)) {
      add('pd-id', '制作块引用了分镜里没有的段号或镜号', { line: block.line, excerpt: block.key });
    }
    for (const segment of segments.values()) for (const shot of segment.shots) {
      if (!keys.has(shot.key) && !keys.has(segment.key)) add('pd-cover', '镜头没有负责它的制作块',
        { level: cover, excerpt: shot.key, hint: `补「## ${segment.key}」或「## ${shot.key}」` });
    }
    for (const block of active) {
      if (block.kind === 'segment' && segments.get(block.key)?.shots.every(shot => keys.has(shot.key))) {
        add('pd-idle', '该段的镜头都另有制作块，这一块不负责任何镜头', { line: block.line, excerpt: block.key, level: 'suggest' });
      }
    }
    const generated = active.filter(block => segmentOf.has(block.key)
      && (block.route === 'gen' || block.layers.some(layer => layer.route === 'gen')));
    if (generated.length) {
      const prompts = readParsed(root, `${base}/prompts/${episodeFilename(episode, '-video')}`, parsePromptFile,
        { config: config.prompts, metadata: data.metadata });
      const ready = new Set(prompts.items.filter(item => item.status !== 'void').map(item => item.key));
      for (const block of generated) {
        const { key } = segmentOf.get(block.key);
        if (!ready.has(key)) add('pd-prompt', `要生成画面，但没有 ${key} 的视频提示词`,
          { line: block.line, excerpt: block.key, level: 'suggest', hint: '交给 fiction-visual-prompts' });
      }
    }
  }

  const known = new Set(data.materials.items.map(item => item.key));
  for (const block of active) {
    if (block.status === 'done' && !exists(block.output)) add('pd-file', '已出的块缺少短剧目录内的成片段文件',
      { line: block.fields.get('文件')?.line ?? block.line, excerpt: block.output ?? block.key });
    for (const id of block.materials) if (!known.has(id)) add('pd-material', '素材号不在台账里',
      { line: block.fields.get('素材').line, excerpt: id, hint: '先登记到 production/sources.md' });
  }
  const pending = active.filter(block => block.status !== null && block.status !== 'done');
  if (pending.length) add('pd-done', `还有 ${pending.length} 块没出成片段`,
    { line: pending[0].line, level: cover, excerpt: pending.map(block => block.key).join('、') });
  const aspect = /^(\d+):(\d+)$/.exec(data.aspect ?? '');
  if (sheet.width && aspect && ratio([sheet.width, sheet.height]) !== ratio([Number(aspect[1]), Number(aspect[2])])) {
    add('pd-size', `尺寸与本剧画幅 ${data.aspect} 不一致`,
      { line: sheet.size_line, level: 'suggest', excerpt: `${sheet.width}x${sheet.height}` });
  }

  const shots = timeline?.shots ?? [];
  const routes = Object.fromEntries([...Object.keys(ROUTES), 'none'].map(route =>
    [route, shots.filter(shot => (shot.route ?? 'none') === route).length]));
  return { findings, timeline, structural: findings.some(item => STRUCTURAL.has(item.rule)),
    summary: { episode, file, status: sheet.status, fps: sheet.fps, width: sheet.width, height: sheet.height,
      shots: shots.length, seconds: usable ? storyboard.items[0].seconds : null, frames: timeline?.frames ?? null,
      routes, done: shots.filter(shot => shot.status === 'done').length } };
}

/** 台账始终全量检查；--ep 只筛选制作单。 */
export function checkProduction(root, slug, opts = {}) {
  failLevel(opts.failOn);
  const range = selectedEpisodeRange(opts.ep);
  const config = opts.config ?? requireConfig(root).config;
  const data = load(root, slug, config);
  const inRange = dir => filesIn(root, `${data.base}/${dir}`, /^ep.*\.md$/).filter(file => numberInRange(file, range));
  const checked = inRange('production').map(file => checkEpisode(data, file));
  const have = new Set(checked.map(item => item.summary.episode));
  const skipped = inRange('storyboards').map(file => episodeFileNumber(file)).filter(ep => ep !== null && !have.has(ep));
  const episodes = checked.map(item => item.summary)
    .sort((a, b) => (a.episode ?? 0) - (b.episode ?? 0) || lexical(a.file, b.file));
  const { file, exists, items } = data.materials;
  return { series: slug, episodes, skipped: [...new Set(skipped)].sort((a, b) => a - b),
    materials: { file, exists, items: items.length },
    ...checkSummary({ episodes: episodes.length }, [...checked.flatMap(item => item.findings), ...checkMaterials(data)]) };
}

/** 单集时间表；有结构问题时返回 null，由入口改为输出检查报告。 */
export function episodeTimeline(root, slug, episode, opts = {}) {
  episode = integer(episode, '集号', 1);
  const data = load(root, slug, opts.config ?? requireConfig(root).config);
  const file = `${data.base}/production/${episodeFilename(episode)}`;
  if (!filesIn(root, `${data.base}/production`, /^ep.*\.md$/).includes(file)) throw new Error(`没有制作单：${file}`);
  const { timeline, structural } = checkEpisode(data, file);
  return structural || !timeline ? null
    : { tool: 'production-check', spec_version: 1, series: slug, episode, ...timeline };
}

function render(fields) {
  const lines = fields.episodes.map(item => {
    const routes = Object.entries(item.routes).filter(([, count]) => count)
      .map(([route, count]) => `${ROUTES[route] ?? '未定'} ${count}`).join('，') || '没有可用镜头';
    return `第${item.episode ?? '?'}集：${item.shots} 镜，${item.seconds ?? '?'} 秒 / ${item.frames ?? '?'} 帧（${item.fps ?? '?'} fps，`
      + `${item.width ?? '?'}x${item.height ?? '?'}）；${routes}；已出 ${item.done}/${item.shots} 镜`;
  });
  if (fields.skipped.length) lines.push(`没有制作单，跳过：第 ${fields.skipped.join('、')} 集。`);
  if (!fields.episodes.length) lines.push('选中的集没有制作单。');
  return [`# 制作单检查：${fields.series}`, ...lines, `检查 ${fields.summary.episodes} 集，台账 ${fields.materials.items} 条。`,
    ...findingLines(fields)].join('\n');
}

const usage = '用法：node scripts/production-check.mjs <短剧名> [--ep N|N-M] [--fail-on block|suggest] [--root DIR] [--json]\n'
  + '      node scripts/production-check.mjs <短剧名> --ep N --timeline [--root DIR]';

export async function main(argv) {
  return runCli('production-check', argv, { ep: { type: 'string' }, 'fail-on': { type: 'string' }, timeline: { type: 'boolean' } },
    usage, (root, values, args) => {
      // 时间表本身就是 JSON，再套信封会让下游多写一层解析，所以不与 --json 同用。
      if (args.length !== 1 || (values.timeline && (values.ep === undefined || values['fail-on'] !== undefined || values.json))) {
        throw new Error(usage);
      }
      const { config, found } = requireConfig(root);
      const timeline = values.timeline ? episodeTimeline(root, args[0], values.ep, { config }) : null;
      if (timeline) return { text: JSON.stringify(timeline, null, 2) };
      const fields = checkProduction(root, args[0], { config, ep: values.ep, failOn: values['fail-on'] });
      return { fields, text: render(fields), code: values.timeline ? EXIT.FAIL : checkExit(fields, values['fail-on']), found };
    });
}

await directMain(import.meta.url, main);
