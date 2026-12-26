import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { cpSync, mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const lib = new URL('../lib/production-check.mjs', import.meta.url);
const { checkProduction, episodeTimeline } = await import(lib);
const root = fileURLToPath(new URL('./fixtures-shared/watch-shop/', import.meta.url));
const sheet = 'production/ep003.md';
const board = 'storyboards/ep003.md';
const cli = (dir, ...args) => spawnSync(process.execPath, [fileURLToPath(lib), ...args, '--root', dir], { encoding: 'utf8' });
const keys = (obj, names) => assert.deepEqual(Object.keys(obj).sort(), names.split(' ').sort());
const rules = report => [...new Set(report.findings.map(f => f.rule))].sort();
const by = (report, rule) => report.findings.filter(f => f.rule === rule);

function workspace(t) {
  const dir = mkdtempSync(path.join(tmpdir(), 'fiction-production-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  cpSync(root, dir, { recursive: true });
  const file = name => path.join(dir, 'drama/paper-lantern', name);
  const edit = (name, from, to) => {
    const text = readFileSync(file(name), 'utf8');
    assert.ok(text.includes(from), `fixture 里没有：${from}`);
    writeFileSync(file(name), text.replace(from, to));
  };
  const check = opts => checkProduction(dir, 'paper-lantern', opts);
  const timeline = () => episodeTimeline(dir, 'paper-lantern', 3);
  return { dir, file, edit, check, timeline };
}

test('§14 the valid sheet triggers no rule; JSON shape, summary, skipped episodes and usage errors', () => {
  const proc = cli(root, 'paper-lantern', '--json');
  assert.equal(proc.status, 0, proc.stderr);
  const data = JSON.parse(proc.stdout);
  keys(data, 'tool spec_version root ok series episodes skipped materials findings summary');
  keys(data.episodes[0], 'episode file status fps width height shots seconds frames routes done');
  assert.deepEqual(data.findings, []);
  assert.deepEqual(data.summary, { episodes: 1, block: 0, suggest: 0 });
  assert.deepEqual(data.episodes[0].routes, { code: 0, gen: 3, still: 1, live: 0, stock: 0, hybrid: 1, none: 0 });
  assert.match(cli(root, 'paper-lantern').stdout, /第3集：5 镜，14 秒 \/ 336 帧（24 fps，1080x1920）；生成 3，静帧 1，混合 1；已出 5\/5 镜/);
  const none = cli(root, 'bad-cut', '--ep', '4');
  assert.match(none.stdout, /没有制作单，跳过：第 4 集/);
  assert.match(none.stdout, /mat-heading/, '台账与 --ep 无关，始终检查');
  assert.equal(cli(root, 'stopped-clock').status, 0);
  assert.equal(cli(root, 'unknown').status, 2);
  assert.equal(cli(root, 'paper-lantern', '--ep', '1,3').status, 2);
  assert.equal(cli(root, '--help').status, 0);
});

test('§14 the malformed sheet and ledger trigger every parse-level rule', () => {
  const bad = checkProduction(root, 'bad-cut');
  assert.deepEqual(rules(bad), ['mat-credit', 'mat-field', 'mat-file', 'mat-heading', 'mat-license', 'pd-done', 'pd-file',
    'pd-heading', 'pd-id', 'pd-layers', 'pd-material', 'pd-meta', 'pd-route', 'pd-status', 'pd-storyboard', 'pd-title']);
  assert.deepEqual(by(bad, 'pd-meta').map(f => f.excerpt), ['完工', '23.976', '1081x1920']);
  assert.deepEqual(by(bad, 'pd-storyboard').map(f => path.posix.basename(f.file)), ['ep003.md', 'ep005.md']);
  assert.deepEqual(by(bad, 'mat-heading').map(f => f.line), [3, 12, 16]);
  assert.equal(cli(root, 'bad-cut').status, 1);
});

test('§14 cover rules escalate with 定稿; id, idle, prompt and size rules need the storyboard', t => {
  const { check, edit, file } = workspace(t);
  edit(sheet, '## SEG02', '## SEG09');
  let report = check();
  assert.deepEqual(rules(report), ['pd-cover', 'pd-id']);
  assert.deepEqual(by(report, 'pd-cover').map(f => [f.level, f.excerpt]), [['block', 'SH005']]);
  edit(sheet, '- 状态：定稿', '- 状态：初稿');
  assert.equal(by(check(), 'pd-cover')[0].level, 'suggest');

  edit(sheet, '## SEG09', '## SEG02');
  edit(sheet, '- 状态：done', '- 状态：已确认');
  report = check();
  assert.deepEqual(report.findings.map(f => [f.rule, f.level, f.excerpt]), [['pd-done', 'suggest', 'SH003']]);
  edit(sheet, '- 状态：初稿', '- 状态：定稿');
  assert.equal(by(check(), 'pd-done')[0].level, 'block');
  edit(sheet, '- 状态：已确认', '- 状态：done');

  writeFileSync(file(sheet), `${readFileSync(file(sheet), 'utf8')}\n## SH005\n- 做法：混合\n- 图层：河岸=生成、灯=代码\n- 状态：已出\n- 文件：production/clips/ep003/SEG02.mp4\n`);
  edit(sheet, '1080x1920', '1920x1080');
  report = check();
  assert.deepEqual(rules(report), ['pd-idle', 'pd-prompt', 'pd-size']);
  assert.ok(report.findings.every(f => f.level === 'suggest'));
  assert.equal(by(report, 'pd-prompt')[0].excerpt, 'SH005', 'SEG02 没有提示词块，SEG01 有');
  assert.equal(by(report, 'pd-size')[0].excerpt, '1920x1080');
  edit(sheet, '1920x1080', '720x1280');
  assert.equal(by(check(), 'pd-size').length, 0, '按化简后的比例比较');
});

test('§14 layers: names, count, nesting and vocabulary', t => {
  const { check, edit } = workspace(t);
  let current = '手部=生成、灯罩=code';
  for (const value of ['手部=生成', '手部=生成、灯罩', '手部=生成、手部=代码', '手部=生成、灯罩=混合', '手部=生成、灯罩=抠像', '无',
    '手部=生成、../../灯罩=代码', '手部=生成、/tmp/灯罩=代码', '手部=生成、灯\\罩=代码', '手部=生成、灯.罩=代码', '手部=生成、-灯罩=代码',
    `手部=生成、${'灯'.repeat(25)}=代码`, '手部=生成、灯 罩=代码', 'Lamp=生成、lamp=代码']) {
    edit(sheet, `图层：${current}`, `图层：${value}`);
    current = value;
    assert.equal(by(check(), 'pd-layers').length, 1, value);
  }
  edit(sheet, `图层：${current}`, `图层：背景_1=stock，手部-近=live，${'灯'.repeat(24)}=still`);
  assert.equal(by(check(), 'pd-layers').length, 0);
});

test('§14 pd-file and mat-file reject paths that leave the series directory', t => {
  const { dir, check, edit, file } = workspace(t);
  let current = 'production/clips/ep003/SH003.mp4';
  symlinkSync(path.join(dir, 'drama/bad-cut/series.md'), file('production/clips/ep003/link.mp4'));
  for (const value of ['../paper-lantern/series.md', path.join(dir, 'drama/paper-lantern/series.md'), 'production/clips/ep003/link.mp4',
    'production/clips/ep003', 'production/clips/none.mp4', '无']) {
    edit(sheet, `文件：${current}\n\n## SH004`, `文件：${value}\n\n## SH004`);
    current = value;
    assert.equal(by(check(), 'pd-file').length, 1, value);
  }
  edit('production/sources.md', 'production/audio/paper.wav', '../../bible/canon.md');
  assert.deepEqual(by(check(), 'mat-file').map(f => f.level), ['suggest']);
});

test('§14 --timeline prints bare JSON; a segment file is indexed by the shots it is responsible for', () => {
  const proc = cli(root, 'paper-lantern', '--ep', '3', '--timeline');
  assert.equal(proc.status, 0, proc.stderr);
  const data = JSON.parse(proc.stdout);
  keys(data, 'tool spec_version series episode fps width height frames shots');
  keys(data.shots[0], 'id segment from to frames route layers status file offset picture lines sound');
  assert.deepEqual([data.fps, data.width, data.height, data.frames], [24, 1080, 1920, 336]);
  assert.deepEqual(data.shots.map(s => [s.id, s.from, s.to, s.route, s.offset]), [
    ['SH001', 0, 72, 'gen', 0], ['SH002', 72, 144, 'gen', 72], ['SH003', 144, 216, 'hybrid', 0],
    // SH003 有自己的文件，所以 SH004 在 SEG01.mp4 里紧跟 SH002。
    ['SH004', 216, 264, 'gen', 144], ['SH005', 264, 336, 'still', 0]]);
  assert.deepEqual(data.shots[2].layers, [{ name: '手部', route: 'gen' }, { name: '灯罩', route: 'code' }]);
  assert.deepEqual(data.shots[1].lines, [{ speaker: '唐七', text: '你别松手。' }]);
  assert.equal(data.shots[1].sound, '纸面轻响');
  assert.equal(data.shots[0].sound, null);
});

test('§14 frame ranges accumulate before rounding, so errors do not pile up shot by shot', t => {
  const { edit, timeline } = workspace(t);
  for (const [id, seconds] of [['SH001 | ', 3], ['SH002｜', 3], ['SH003｜', 3], ['SH004｜', 2], ['SH005｜', 3]]) {
    edit(board, `### ${id}${seconds}s`, `### ${id}2.1s`);
  }
  const { frames, shots } = timeline();
  // 2.1 秒 × 24 = 50.4 帧：逐镜取整会得到 250，累计取整是 252。
  assert.equal(frames, 252);
  assert.deepEqual(shots.map(s => s.from), [0, 50, 101, 151, 202]);
  assert.deepEqual(shots.map(s => s.frames), [50, 51, 50, 51, 50]);
  assert.equal(shots[3].offset, 101, '偏移按帧数相加，不按秒数重算');
  edit(sheet, '- 帧率：24', '- 帧率：30');
  assert.equal(timeline().frames, 315);
});

test('§14 --timeline is blocked only by structural rules', t => {
  const { dir, edit, file, timeline } = workspace(t);
  const run = () => cli(dir, 'paper-lantern', '--ep', '3', '--timeline');
  edit(sheet, '## SEG02', '## SEG01');
  let proc = run();
  assert.equal(proc.status, 1);
  assert.match(proc.stdout, /^# 制作单检查[\s\S]*pd-id/);
  edit(sheet, '## SEG01\n- 做法：静帧', '## SEG02\n- 做法：静帧');
  for (const [rule, from, to] of [['pd-title', '# 第3集制作单', '# 第3集'], ['pd-meta', '帧率：24', '帧率：0'],
    ['pd-heading', '- 工具：', '工具：'], ['pd-route', '做法：生成', '做法：随便'], ['pd-layers', '灯罩=code', '灯罩'],
    ['pd-status', '状态：done', '状态：好了']]) {
    edit(sheet, from, to);
    proc = run();
    assert.equal(proc.status, 1, rule);
    assert.match(proc.stdout, new RegExp(`BLOCK .* ${rule}「`), rule);
    edit(sheet, to, from);
  }
  // 覆盖、文件、未出都不拦：第一天就要能导出整集的时间表。
  writeFileSync(file(sheet), '# 第3集制作单\n\n- 状态：定稿\n\n## SH002\n- 做法：代码\n- 状态：已出\n- 文件：production/clips/none.mp4\n');
  assert.equal(cli(dir, 'paper-lantern', '--ep', '3').status, 1);
  assert.equal(run().status, 0);
  const { shots } = timeline();
  assert.deepEqual([shots[0].route, shots[0].status, shots[0].file, shots[0].layers], [null, null, null, []]);
  assert.deepEqual([shots[1].route, shots[1].status, shots[1].file], ['code', 'done', null]);
  // 分镜里写坏一个镜头标题，后面每一镜都会前移，所以整张表不给。
  edit(board, '### SH003｜3s', '### SH003｜三秒');
  proc = run();
  assert.equal(proc.status, 1);
  assert.match(proc.stdout, /pd-storyboard/);
});

test('§14 pd-frames: a shot that rounds to zero frames blocks the timeline and is named', t => {
  const { dir, edit, check } = workspace(t);
  edit(board, '### SH004｜2s', '### SH004｜0.1s');
  assert.equal(by(check(), 'pd-frames').length, 0, '24 fps 下 0.1 秒还有 2 帧');
  edit(sheet, '- 帧率：24', '- 帧率：1');
  assert.deepEqual(by(check(), 'pd-frames').map(f => [f.level, f.excerpt]), [['block', 'SH004']]);
  let proc = cli(dir, 'paper-lantern', '--ep', '3', '--timeline');
  assert.equal(proc.status, 1);
  assert.match(proc.stdout, /pd-frames「SH004」/);
  // 帧率来自 config 时同样要拦
  edit(sheet, '- 帧率：1\n', '');
  const file = path.join(dir, '.fiction/config.json');
  writeFileSync(file, JSON.stringify({ ...JSON.parse(readFileSync(file, 'utf8')), production: { fps: 1 } }));
  proc = cli(dir, 'paper-lantern', '--ep', '3', '--timeline');
  assert.equal(proc.status, 1);
  assert.match(proc.stdout, /pd-frames「SH004」/);
});

test('§14 --timeline usage: one episode, no other output mode, and an existing sheet', () => {
  assert.equal(cli(root, 'paper-lantern', '--timeline').status, 2);
  assert.equal(cli(root, 'paper-lantern', '--timeline', '--ep', '3-4').status, 2);
  assert.equal(cli(root, 'paper-lantern', '--timeline', '--ep', '3', '--json').status, 2);
  const missing = cli(root, 'bad-cut', '--timeline', '--ep', '4');
  assert.equal(missing.status, 2);
  assert.equal(missing.stdout, '');
  assert.match(missing.stderr, /没有制作单/);
});

test('§14 fps and size fall back to config, and the sheet overrides them', t => {
  const { dir, edit, timeline } = workspace(t);
  edit(sheet, '- 帧率：24\n- 尺寸：1080x1920\n', '');
  const file = path.join(dir, '.fiction/config.json');
  const config = JSON.parse(readFileSync(file, 'utf8'));
  writeFileSync(file, JSON.stringify({ ...config, production: { fps: 30, size: '720x1280' } }));
  assert.deepEqual([timeline().fps, timeline().width, timeline().height], [30, 720, 1280]);
  edit(sheet, '- 状态：定稿', '- 状态：定稿\n- 帧率：25');
  assert.equal(timeline().fps, 25);
});
