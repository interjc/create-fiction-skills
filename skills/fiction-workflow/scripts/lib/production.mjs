import { realpathSync, statSync } from 'node:fs';
import path from 'node:path';
import { finding, sortFindings } from './cli.mjs';
import { parseSize } from './config.mjs';
import { episodeStatus } from './drama.mjs';
import { cell, linesOf, parseFields, splitList } from './md.mjs';
import { episodeFileNumber, episodeFilename, PROMPT_STATUS, SEGMENT_ID, SHOT_ID } from './visual.mjs';

export const ROUTES = Object.freeze({ code: '代码', gen: '生成', still: '静帧', live: '实拍', stock: '素材', hybrid: '混合' });
export const MATERIAL_ID = /^MAT\d{3,}$/;
/** 层名会直接用作文件名：不许有分隔符、点号和看不见的字符。 */
export const LAYER_NAME = /^(?!-)[\p{L}\p{M}\p{N}_-]{1,24}$/u;

const enumValue = (value, table) =>
  Object.entries(table).find(([en, cn]) => value === cn || value === en)?.[0] ?? null;

function positive(value) {
  const n = Number(value);
  return /^\d+$/.test(value ?? '') && Number.isSafeInteger(n) && n > 0 ? n : null;
}

/** 按标题切块。注释已屏蔽；围栏不特殊处理，制作单里本来就不该有围栏。 */
function chunksOf(text) {
  const raw = linesOf(text);
  const chunks = [{ level: 0, line: 1, header: '', lines: [] }];
  for (const [i, line] of linesOf(text, { mask: true }).entries()) {
    if (i === 0) continue;
    const level = /^ {0,3}(#{1,6})(?:[ \t]|$)/.exec(line)?.[1].length;
    if (level) chunks.push({ level, line: i + 1, header: raw[i].trimEnd(), lines: [] });
    else chunks.at(-1).lines.push(line.trim() ? line : '');
  }
  return { title: raw[0], chunks };
}

/** 同名字段取第一个，其余交给 repeated 报告。 */
function fieldsOf({ lines, line }, repeated = () => {}) {
  const fields = new Map();
  for (const { key, value, line: offset } of parseFields(lines)) {
    if (fields.has(key)) repeated(key, line + offset);
    else fields.set(key, { value: cell(value), line: line + offset });
  }
  return fields;
}

function illegalLines({ lines, line }) {
  let continuation = false;
  return lines.flatMap((text, i) => {
    if (/^- (?:\*\*)?([^*：:]+?)(?:\*\*)?[：:]/.test(text)) continuation = true;
    else if (!continuation || !/^ {2,}/.test(text)) {
      continuation = false;
      if (text) return [{ line: line + i + 1, text }];
    }
    return [];
  });
}

/** 层列表保持从最底层到最上层；problem 为 null 表示可用。 */
function parseLayers(value) {
  const layers = [];
  const names = new Set();
  let problem = null;
  for (const item of splitList(value)) {
    const [, name, way] = /^([^=]+)=([^=]+)$/.exec(item) ?? [];
    const route = enumValue(way?.trim(), ROUTES);
    // 有的磁盘不分大小写、会改写组合字符，两个名字可能落到同一个文件上
    const file = name?.trim().normalize('NFC').toLowerCase();
    if (!file || !route || route === 'hybrid') problem ??= `图层「${item}」须写成「层名=做法」，做法不能是混合`;
    else if (!LAYER_NAME.test(name.trim())) problem ??= `层名「${name.trim()}」不能当文件名：只用文字、数字、- 和 _，最多 24 个字，不以 - 开头`;
    else if (names.has(file)) problem ??= `图层名重复：${name.trim()}`;
    else {
      names.add(file);
      layers.push({ name: name.trim(), route });
    }
  }
  return { layers, problem: problem ?? (layers.length < 2 ? '混合至少要写两层' : null) };
}

/** 只解析制作单自身；与分镜、台账、文件的关系由检查入口核对。 */
export function parseProduction(text, file = 'ep001.md', { fps = 24, size = '1080x1920' } = {}) {
  const errors = [];
  const add = (rule, line, message, options) => errors.push(finding(rule, file, message, { line, ...options }));
  const { title, chunks } = chunksOf(text);
  const episode = episodeFileNumber(file);
  const number = /^# 第(\d+)集制作单$/.exec(title)?.[1];
  if (!number || episode === null || Number(number) !== episode || episodeFilename(episode) !== path.posix.basename(file)) {
    add('pd-title', 1, '制作单标题非法或集号与文件名不符', { excerpt: title });
  }

  const meta = fieldsOf(chunks[0], (key, line) => {
    if (['状态', '帧率', '尺寸'].includes(key)) add('pd-meta', line, `字段重复：${key}`);
  });
  const metaValue = (key, fallback, parse, message) => {
    if (!meta.has(key)) return fallback;
    const { value, line } = meta.get(key);
    const parsed = parse(value);
    if (parsed === null) add('pd-meta', line, message, { excerpt: value });
    return parsed;
  };
  const status = metaValue('状态', 'draft', episodeStatus, '制作单状态不在词表内');
  const rate = metaValue('帧率', fps, positive, '帧率须为正整数');
  const dimensions = metaValue('尺寸', parseSize(size), parseSize, '尺寸须为「宽x高」，宽高都是正偶数');

  const blocks = [];
  const seen = new Set();
  for (const chunk of chunks.slice(1)) {
    const { level, header, line } = chunk;
    const heading = (message, at = line, excerpt = header) => add('pd-heading', at, message, { excerpt });
    const key = header.slice(3);
    if (level !== 2 || !header.startsWith('## ') || !(SEGMENT_ID.test(key) || SHOT_ID.test(key))) {
      heading(level > 2 ? '制作单里不能有三级及以下标题' : '块标题须为「## 段号」或「## 镜号」');
      continue;
    }
    for (const { line: at, text: row } of illegalLines(chunk)) heading('制作块内出现非字段行', at, row);
    const fields = fieldsOf(chunk, (name, at) => heading(`字段重复：${name}`, at, name));
    const get = name => fields.get(name)?.value ?? null;
    const at = name => fields.get(name)?.line ?? line;
    const state = fields.has('状态') ? enumValue(get('状态'), PROMPT_STATUS) : 'draft';
    if (state === null) add('pd-status', at('状态'), '制作块状态不在词表内', { excerpt: get('状态') });
    if (state !== 'void') {
      if (seen.has(key)) add('pd-id', line, '未作废的制作块重复', { excerpt: key });
      seen.add(key);
    }
    const route = enumValue(get('做法'), ROUTES);
    if (route === null) add('pd-route', at('做法'), '缺少做法或做法不在词表内', { excerpt: get('做法') ?? key });
    const { layers, problem } = parseLayers(get('图层'));
    if (route === 'hybrid' && problem) add('pd-layers', at('图层'), problem, { excerpt: get('图层') ?? key });
    if (route !== null && route !== 'hybrid' && get('图层')) {
      add('pd-layers', at('图层'), '只有混合才写图层', { excerpt: get('图层') });
    }
    blocks.push({ key, kind: SEGMENT_ID.test(key) ? 'segment' : 'shot', route, layers: route === 'hybrid' ? layers : [],
      status: state, output: get('文件'), materials: splitList(get('素材')), fields, file, line });
  }
  return { items: [{ episode, status, fps: rate, width: dimensions?.[0] ?? null, height: dimensions?.[1] ?? null,
    size_line: meta.get('尺寸')?.line ?? 1, blocks, file, line: 1 }], errors: sortFindings(errors) };
}

/** 素材台账：必填项与重复在这里报，文件是否存在由检查入口核对。 */
export function parseMaterials(text, file = 'sources.md') {
  const errors = [];
  const items = [];
  const seen = new Set();
  for (const chunk of chunksOf(text).chunks.slice(1)) {
    const { level, header, line } = chunk;
    const add = (rule, message, options) => errors.push(finding(rule, file, message, { line, excerpt: header, ...options }));
    const key = header.slice(3);
    if (level !== 2 || !header.startsWith('## ') || !MATERIAL_ID.test(key)) {
      // 作者可以另写说明小节，但写歪的素材号会让引用悄悄失效。
      if (level === 2 || /MAT\d/i.test(header)) add('mat-heading', '台账块标题须为「## MAT001」');
      continue;
    }
    if (seen.has(key)) add('mat-heading', '素材号重复');
    seen.add(key);
    const fields = fieldsOf(chunk);
    const get = name => fields.get(name)?.value ?? null;
    const missing = ['类型', '来源', '许可'].filter(name => !get(name));
    if (missing.length) add('mat-field', `缺少${missing.join('、')}`);
    const license = get('许可');
    const at = { line: fields.get('许可')?.line ?? line, excerpt: key, level: 'suggest' };
    if (license?.startsWith('待核')) add('mat-license', '许可还没查清', { ...at, hint: '发布前对照原文写明许可' });
    if (/^CC BY/i.test(license ?? '') && !get('署名')) add('mat-credit', '该许可要求署名', { ...at, hint: '补上作者名' });
    items.push({ key, type: get('类型'), license, credit: get('署名'), output: get('文件'),
      output_line: fields.get('文件')?.line ?? line, file, line });
  }
  return { items, errors: sortFindings(errors) };
}

/** 短剧目录内的真实文件；拒绝绝对路径、上级目录和指向目录外的符号链接。 */
export function seriesFile(root, base, file) {
  if (!file || path.isAbsolute(file) || /[\\\0]/u.test(file) || /^[A-Za-z]:/.test(file)
    || file.split('/').includes('..')) return false;
  const dir = path.join(root, base);
  const target = path.join(dir, file);
  if (!statSync(target, { throwIfNoEntry: false })?.isFile()) return false;
  const relative = path.relative(realpathSync(dir), realpathSync(target));
  return relative !== '..' && !relative.startsWith(`..${path.sep}`) && !path.isAbsolute(relative);
}

/**
 * 逐镜定负责块并换算帧区间（左闭右开，从 0 计）。
 * 先累加时长再取整，所以误差不会逐镜累积；时长按十分之一秒的整数累加，避开浮点误差。
 */
export function buildTimeline(production, storyboard, exists = () => false) {
  const active = new Map();
  for (const block of production.blocks) {
    if (block.status !== 'void' && !active.has(block.key)) active.set(block.key, block);
  }
  let tenths = 0;
  const shots = storyboard.segments.flatMap(segment => {
    let offset = 0;
    return segment.shots.map(shot => {
      const from = Math.round(tenths * production.fps / 10);
      tenths += Math.round(shot.seconds * 10);
      const to = Math.round(tenths * production.fps / 10);
      const own = active.get(shot.key);
      const block = own ?? active.get(segment.key) ?? null;
      const item = { id: shot.key, segment: segment.key, from, to, frames: to - from,
        route: block?.route ?? null, layers: block?.layers ?? [], status: block?.status ?? null,
        file: block?.status === 'done' && exists(block.output) ? block.output : null,
        offset: block && !own ? offset : 0,
        picture: cell(shot.fields.get('画面')?.value),
        lines: shot.dialogue.map(({ role, text }) => ({ speaker: role, text })),
        sound: cell(shot.fields.get('声音')?.value) };
      if (block && !own) offset += item.frames;
      return item;
    });
  });
  return { fps: production.fps, width: production.width, height: production.height, frames: shots.at(-1)?.to ?? 0, shots };
}
