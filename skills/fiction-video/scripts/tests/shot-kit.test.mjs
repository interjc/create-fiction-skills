// 模板工程（Python + FFmpeg）的回归测试。没有 python3.11+、ffmpeg 或 ffprobe 的机器上跳过。
// 只测不需要 Pillow、numpy 和 Blender 的部分：路径、文件归属、叠层、声音、色彩、质检、缓存。
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { cpSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, renameSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const template = fileURLToPath(new URL('../../assets/shot-kit/', import.meta.url));
const works = (cmd, ...args) => spawnSync(cmd, args, { stdio: 'ignore' }).status === 0;
const ready = works('python3', '-c', 'import sys; sys.exit(sys.version_info < (3, 11))') && works('ffmpeg', '-version') && works('ffprobe', '-version');
const options = { skip: ready ? false : '需要 python3.11+、ffmpeg、ffprobe' };

const SIZE = '108x192';
const LAYERS = [{ name: '背景', route: 'gen' }, { name: '前景', route: 'code' }];

function ffmpeg(...args) {
  const done = spawnSync('ffmpeg', ['-v', 'error', '-y', ...args.map(String)], { encoding: 'utf8' });
  assert.equal(done.status, 0, done.stderr);
}

/** 目录名故意带单引号和空格。镜头默认：SH001 混合，SH002 普通，各 24 帧。 */
function kit(t) {
  const root = mkdtempSync(path.join(tmpdir(), "Author's 小说 "));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const production = path.join(root, 'drama/demo/production');
  const dir = path.join(production, 'kit');
  const clips = path.join(production, 'clips/ep001');
  cpSync(template, dir, { recursive: true, filter: file => !/__pycache__|\.venv/.test(file) });
  mkdirSync(path.join(clips, 'layers/SH001'), { recursive: true });
  const timeline = (frames = [24, 24]) => {
    let at = 0;
    const shots = frames.map((n, i) => ({ id: `SH00${i + 1}`, segment: 'SEG01', from: at, to: at += n, frames: n,
      route: i ? 'gen' : 'hybrid', layers: i ? [] : LAYERS, status: 'draft', file: null, offset: 0, picture: '画面', lines: [], sound: null }));
    writeFileSync(path.join(dir, 'timeline.json'), JSON.stringify({ tool: 'production-check', spec_version: 1, series: 'demo', episode: 1,
      fps: 24, width: 108, height: 192, frames: at, shots }));
  };
  timeline();
  const clip = (name, { frames = 24, rate = 24, tone = 0, vf = 'null', codec = [] } = {}) => {
    const file = path.join(clips, name);
    ffmpeg('-f', 'lavfi', '-i', `testsrc2=s=${SIZE}:r=${rate}:d=4`, ...(tone ? ['-f', 'lavfi', '-i', `sine=${tone}:r=48000:d=4`, '-shortest', '-c:a', 'aac'] : []),
      '-vf', `${vf},format=yuv420p`, '-frames:v', frames, '-t', frames / rate, '-c:v', 'libx264', '-preset', 'ultrafast', ...codec, file);
    return file;
  };
  const front = () => {
    const file = path.join(clips, 'layers/SH001/前景.png');
    ffmpeg('-f', 'lavfi', '-i', `color=red:s=${SIZE}`, '-vf', "format=rgba,geq=r=255:g=0:b=0:a='if(gt(Y,96),255,0)'", '-frames:v', 1, file);
    return file;
  };
  const python = (...args) => {
    const done = spawnSync('python3', ['-B', ...args.map(String)], { cwd: dir, encoding: 'utf8' });
    return { status: done.status, text: done.stdout + done.stderr };
  };
  return { root, production, dir, clips, timeline, clip, front, python };
}

const probe = (file, entries, ...more) => spawnSync('ffprobe', ['-v', 'error', ...more, '-show_entries', entries, '-of', 'csv=p=0', file], { encoding: 'utf8' }).stdout.trim();
/** 某频率附近的平均音量（dB）。 */
const loud = (file, hz) => Number(/mean_volume: (-?[\d.]+)/.exec(
  spawnSync('ffmpeg', ['-hide_banner', '-i', file, '-af', `bandpass=f=${hz}:width_type=h:w=40,volumedetect`, '-vn', '-f', 'null', '-'], { encoding: 'utf8' }).stderr)?.[1]);

test('shot-kit: a hybrid is rebuilt from its layers every time and keeps the chosen voice', options, t => {
  const { clips, clip, front, python, dir } = kit(t);
  clip('layers/SH001/背景.mp4', { tone: 440, frames: 30 });
  front();
  clip('SH002.mp4');
  const saved = path.join(clips, 'SH001.mp4');
  let done = python('assemble.py', '--shot', 'SH001', '--save');
  assert.equal(done.status, 0, done.text);
  assert.equal(probe(saved, 'stream=codec_type').split('\n').length, 2, '画面和声音各一条');
  assert.ok(loud(saved, 440) > loud(saved, 1200) + 15);
  // 换背景以后，同一条命令要能再叠一次
  clip('layers/SH001/背景.mp4', { tone: 1200, frames: 30 });
  done = python('assemble.py');
  assert.equal(done.status, 0, done.text);
  assert.match(done.text, /SH001 的图层比成片段新/);
  assert.match(done.text, /1 段片段自带的声音（SH001）/);
  done = python('assemble.py', '--shot', 'SH001', '--save');
  assert.equal(done.status, 0, done.text);
  assert.ok(loud(saved, 1200) > loud(saved, 440) + 15, '声音换成了新背景的');
  assert.ok(loud(path.join(dir, 'out/ep001.mp4'), 440) > -45, '整集里也听得到');
  // 选层：前景是图片，没有声音；none 是明确不要
  done = python('assemble.py', '--shot', 'SH001', '--save', '--voice', '前景');
  assert.equal(done.status, 1);
  assert.match(done.text, /“前景”没有声音/);
  assert.equal(python('assemble.py', '--shot', 'SH001', '--save', '--voice', 'none').status, 0);
  assert.equal(probe(saved, 'stream=codec_type'), 'video');
  // 下半是前景的红，上半是背景
  const pixel = spawnSync('ffmpeg', ['-v', 'error', '-i', saved, '-vf', 'crop=2:2:50:180,format=rgb24', '-frames:v', '1', '-f', 'rawvideo', '-']).stdout;
  assert.ok(pixel[0] > 200 && pixel[1] < 60 && pixel[2] < 60, `前景没叠上：${[...pixel.subarray(0, 3)]}`);
});

test('shot-kit: a voice that starts late in the source layer still starts late after saving', options, t => {
  const { clips, clip, front, python } = kit(t);
  const plain = clip('layers/SH001/plain.mp4', { frames: 30 });
  ffmpeg('-i', plain, '-itsoffset', 0.5, '-f', 'lavfi', '-i', 'sine=440:r=48000:d=0.4', '-map', '0:v', '-map', '1:a', '-c:v', 'copy', '-c:a', 'aac',
    path.join(clips, 'layers/SH001/背景.mp4'));
  front();
  const done = python('assemble.py', '--shot', 'SH001', '--save');
  assert.equal(done.status, 0, done.text);
  const log = spawnSync('ffmpeg', ['-hide_banner', '-i', path.join(clips, 'SH001.mp4'), '-af', 'silencedetect=n=-45dB:d=0.1', '-vn', '-f', 'null', '-'], { encoding: 'utf8' }).stderr;
  const start = Number(/silence_end: ([\d.]+)/.exec(log)?.[1]);
  assert.ok(Math.abs(start - 0.5) < 0.05, `声音从 ${start} 秒开始，应为 0.5`);
});

test("shot-kit: files the kit did not write are never replaced without --overwrite", options, t => {
  const { clips, clip, front, python, dir } = kit(t);
  clip('layers/SH001/背景.mp4');
  front();
  clip('SH002.mp4');
  const mine = clip('SH001.mp4');
  const before = readFileSync(mine);
  let done = python('assemble.py', '--shot', 'SH001', '--save');
  assert.equal(done.status, 1);
  assert.match(done.text, /不是本工程生成的/);
  assert.deepEqual(readFileSync(mine), before);
  assert.equal(python('assemble.py', '--shot', 'SH001', '--save', '--overwrite').status, 0);
  assert.notDeepEqual(readFileSync(mine), before);
  assert.equal(python('assemble.py', '--shot', 'SH001', '--save').status, 0, '自己写的可以再写');
  clip('SH001.mp4');
  assert.equal(python('assemble.py', '--shot', 'SH001', '--save').status, 1, '作者换过内容，又变回作者的');
  // 整集输出同理：改过的字幕不能被重新合成冲掉
  assert.equal(python('assemble.py').status, 0);
  writeFileSync(path.join(dir, 'out/ep001.srt'), '1\n改过的字幕\n');
  done = python('assemble.py');
  assert.equal(done.status, 1);
  assert.match(done.text, /ep001\.srt/);
  assert.match(readFileSync(path.join(dir, 'out/ep001.srt'), 'utf8'), /改过的字幕/);
  assert.deepEqual(readdirSync(clips).filter(name => name.startsWith('writing-')), [], '不留临时文件');
});

test('shot-kit: links that leave the project are refused for reading and writing', options, t => {
  const { root, clips, clip, front, python } = kit(t);
  const outside = path.join(root, '..', `${path.basename(root)}-outside`);
  mkdirSync(outside);
  t.after(() => rmSync(outside, { recursive: true, force: true }));
  front();
  clip('SH002.mp4');
  renameSync(clip('layers/SH001/背景.mp4'), path.join(outside, 'bg.mp4'));
  symlinkSync(path.join(outside, 'bg.mp4'), path.join(clips, 'layers/SH001/背景.mp4'));
  let done = python('assemble.py', '--shot', 'SH001');
  assert.equal(done.status, 1);
  assert.match(done.text, /实际指向/);
  rmSync(path.join(clips, 'layers/SH001/背景.mp4'));
  clip('layers/SH001/背景.mp4');
  const target = path.join(outside, 'victim.mp4');
  writeFileSync(target, 'keep');
  symlinkSync(target, path.join(clips, 'SH001.mp4'));
  done = python('assemble.py', '--shot', 'SH001', '--save', '--overwrite');
  assert.equal(done.status, 1);
  assert.match(done.text, /实际指向/);
  assert.equal(readFileSync(target, 'utf8'), 'keep');
});

test('shot-kit: QC rejects a cut whose timeline or file changed, and a failed cut does not replace a good one', options, t => {
  const { dir, clips, clip, python, timeline } = kit(t);
  clip('SH001.mp4', { frames: 40 });
  clip('SH002.mp4', { frames: 40 });
  let done = python('assemble.py');
  assert.equal(done.status, 0, done.text);
  const out = path.join(dir, 'out/ep001.mp4');
  assert.equal(probe(out, 'stream=color_primaries,color_transfer,color_space', '-select_streams', 'v'), 'bt709,bt709,bt709');
  assert.equal(python('qc.py', 'episode').status, 0);
  timeline([20, 28]);
  done = python('qc.py', 'episode');
  assert.equal(done.status, 1, '镜号和总帧数都没变，也要查出来');
  assert.match(done.text, /时间表又变了/);
  timeline();
  assert.equal(python('qc.py', 'episode').status, 0);
  const good = readFileSync(out);
  rmSync(path.join(clips, 'SH002.mp4'));
  clip('SH002.mp4', { frames: 40, vf: "drawbox=t=fill:c=black:enable='between(n,5,12)'" });
  done = python('assemble.py');
  assert.equal(done.status, 1);
  assert.match(done.text, /SH002 有黑屏：全片第 29–37 帧/);
  assert.deepEqual(readFileSync(out), good);
  assert.ok(existsSync(path.join(dir, 'out/ep001-未通过.mp4')));
  writeFileSync(out, readFileSync(path.join(dir, 'out/ep001-未通过.mp4')));
  assert.match(python('qc.py', 'episode').text, /报告和这个成片对不上/);
});

test('shot-kit: HDR and wide-gamut clips stop with a conversion command; tagged SD and plain clips pass', options, t => {
  const { clip, python, clips } = kit(t);
  clip('SH002.mp4');
  const tag = (primaries, transfer, matrix) => ({ vf: `setparams=color_primaries=${primaries}:color_trc=${transfer}:colorspace=${matrix}` });
  for (const colors of [['bt2020', 'arib-std-b67', 'bt2020nc'], ['bt2020', 'smpte2084', 'bt2020nc'], ['smpte432', 'bt709', 'bt709']]) {
    clip('SH001.mp4', tag(...colors));
    const done = python('assemble.py', '--shot', 'SH001');
    assert.equal(done.status, 1, colors.join());
    assert.match(done.text, /本工程只收 SDR/);
    assert.match(done.text, /ffmpeg -i .*zscale=.*-sdr\.mp4/);
    assert.equal(python('qc.py', 'clip', path.join(clips, 'SH001.mp4')).status, 1);
  }
  for (const colors of [['smpte170m', 'smpte170m', 'smpte170m'], ['bt709', 'bt709', 'bt709']]) {
    clip('SH001.mp4', tag(...colors));
    assert.equal(python('assemble.py', '--shot', 'SH001').status, 0, colors.join());
  }
});

test('shot-kit: wrong length, frame rate or uneven frames stop unless conformed; --crf is part of the cache key', options, t => {
  const { clip, python } = kit(t);
  clip('SH002.mp4');
  const run = (...more) => python('assemble.py', '--shot', 'SH001', '--no-subs', ...more);
  clip('SH001.mp4', { frames: 20 });
  assert.match(run().text, /只有 20 帧/);
  clip('SH001.mp4', { rate: 30, frames: 60 });
  assert.match(run().text, /是 30 fps/);
  assert.equal(run('--conform').status, 0);
  // 平均仍是 24 fps，但前半慢、后半快，中间差出 4 帧
  clip('SH001.mp4', { frames: 48, vf: "settb=1/9600,setpts='(N+4*sin(PI*N/47))/24/TB'", codec: ['-fps_mode', 'passthrough', '-video_track_timescale', 9600] });
  assert.match(run().text, /可变帧率/);
  assert.equal(run('--conform').status, 0);
  clip('SH001.mp4');
  const name = crf => /SH001-[0-9a-f]+\.mp4/.exec(run('--crf', crf).text)[0];
  assert.notEqual(name(12), name(36));
  assert.equal(name(12), name(12));
});

test('shot-kit: captions keep every character, stay within two lines, and fill the shot in order', options, t => {
  const { python } = kit(t);
  const done = python('-c', `
import json, assemble
from types import SimpleNamespace as S
text = "蔡伯生前死守那台停摆的钟，谁来问他都不肯松口，只说一句：“留给懂行的人。”你要是真懂，就把它打开给我看看！"
shot = S(frames=120, lines=[{"speaker": "葛婶", "text": text}, {"speaker": "林砚", "text": "好。"}])
cues = assemble.cues(shot)
print(json.dumps({"text": text, "cues": cues, "lines": [assemble.caption_lines(c[2]) for c in cues]}))`);
  assert.equal(done.status, 0, done.text);
  const { text, cues, lines } = JSON.parse(done.text);
  assert.equal(cues.map(c => c[2]).join(''), `${text}好。`);
  assert.ok(cues.length > 2 && lines.every(rows => rows.length <= 2));
  assert.equal(cues[0][0], 0);
  assert.equal(cues.at(-1)[1], 120);
  assert.ok(cues.every((c, i) => c[1] > c[0] && (!i || c[0] === cues[i - 1][1])));
});

test("shot-kit: a passing cut leaves the author's file next to an old failed cut alone, even with --overwrite", options, t => {
  const { dir, clip, front, python } = kit(t);
  clip('layers/SH001/背景.mp4');
  front();
  clip('SH002.mp4');
  assert.equal(python('assemble.py').status, 0);
  const notes = path.join(dir, 'out/ep001-未通过.srt');
  writeFileSync(notes, '作者手工改的字幕');
  for (const more of [[], ['--overwrite']]) {
    const done = python('assemble.py', ...more);
    assert.equal(done.status, 0, done.text);
    assert.equal(readFileSync(notes, 'utf8'), '作者手工改的字幕');
  }
});

test('shot-kit: a stale layer voice setting only stops the cut when clip sound is used', options, t => {
  const { dir, production, clip, front, python } = kit(t);
  clip('layers/SH001/背景.mp4', { tone: 440 });
  front();
  clip('SH002.mp4');
  writeFileSync(path.join(dir, 'look.json'), JSON.stringify({ SH001: { voice: '前景' } }));
  let done = python('assemble.py');
  assert.notEqual(done.status, 0);
  assert.match(done.text, /“前景”没有声音可用/);
  done = python('assemble.py', '--mute-clips');
  assert.equal(done.status, 0, done.text);
  mkdirSync(path.join(production, 'audio'), { recursive: true });
  ffmpeg('-f', 'lavfi', '-i', 'sine=880:r=48000:d=2', path.join(production, 'audio/ep001.wav'));
  done = python('assemble.py');
  assert.equal(done.status, 0, done.text);
  assert.match(done.text, /混音 ep001\.wav/);
});
