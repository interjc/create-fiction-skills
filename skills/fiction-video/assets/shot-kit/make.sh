#!/usr/bin/env bash
# 常用步骤的入口。每一步都能单独重跑：做过的帧不重画，没变的镜不重压。
set -euo pipefail
cd "$(dirname "$0")"
BLENDER="${BLENDER:-/Applications/Blender.app/Contents/MacOS/Blender}"
PY=.venv/bin/python

usage() {
  cat <<'TXT'
./make.sh setup                    建 .venv 并装 requirements.txt（会联网下载）
./make.sh timeline [检查脚本]      从分镜和制作单导出 timeline.json；第一次要给 production-check.mjs 的路径
./make.sh animatic                 合成整集，没做的镜用占位卡片
./make.sh still  SH010 [渲染参数]  抽几帧，拼接触表
./make.sh motion SH010 [渲染参数]  低清动检，按真实速度播放
./make.sh cost   SH010 [渲染参数]  按正片画质试渲 3 帧，算出整镜要多久
./make.sh final  SH010 [渲染参数]  正式渲染 → 查坏帧 → 调色出片（混合镜出到 layers/）
./make.sh comp   SH010 [--voice 层名]  叠混合镜，存成带声音的成片段
./make.sh episode [合成参数]       合成整集并质检
换一集：EP=2 ./make.sh timeline
TXT
}

need() { [ -n "${1:-}" ] || { usage; exit 2; }; }

render() {
  local code=0
  "$BLENDER" -b --factory-startup --python-exit-code 1 -P render.py -- "$@" 2>&1 |
    grep --line-buffered -E '^\[kit\]|Error|Traceback|^  File|另一个渲染|时间表|没有|不存在|实际指向' || code=${PIPESTATUS[0]}
  if [ "$code" = 75 ]; then echo "[kit] 已让路。删掉 renders/HOLD 后重跑同一条命令，会接着画。"; fi
  return "$code"
}

step="${1:-}"; [ $# -gt 0 ] && shift
case "$step" in
  setup)
    python3 -c 'import sys; sys.exit(sys.version_info < (3, 12))' ||
      { echo "需要 Python 3.12 以上，现在的 python3 是 $(python3 --version 2>&1)"; exit 1; }
    python3 -m venv .venv
    "$PY" -m pip install -q -r requirements.txt
    ;;
  timeline)
    # 记住检查脚本在哪，之后改了分镜直接重跑
    if [ -n "${1:-}" ]; then echo "$1" > .check-path; fi
    [ -f .check-path ] || { echo "第一次要写：./make.sh timeline <fiction-video 的目录>/scripts/production-check.mjs"; exit 2; }
    series="$(basename "$(cd ../.. && pwd)")"; root="$(cd ../../../.. && pwd)"
    # 先写独占的临时文件：检查不通过时，不能让报错盖掉还能用的时间表
    draft="$(mktemp ./timeline.XXXXXX)"; trap 'rm -f "$draft"' EXIT
    if node "$(cat .check-path)" "$series" --ep "${EP:-1}" --timeline --root "$root" > "$draft"; then
      chmod 644 "$draft"; mv "$draft" timeline.json; echo "[kit] timeline.json 已更新"
    else
      cat "$draft"; exit 1
    fi
    ;;
  animatic|episode) "$PY" assemble.py "$@" ;;
  still|motion)
    need "${1:-}"; shot="$1"; shift
    render "$shot" --quality "$step" "$@"
    "$PY" grade.py "$shot" --quality "$step"
    ;;
  cost)
    need "${1:-}"; shot="$1"; shift
    render "$shot" --quality final --frames @3 "$@"
    ;;
  final)
    need "${1:-}"; shot="$1"; shift
    render "$shot" --quality final "$@"
    # 有坏帧就补渲一次再查；还不行说明不是偶然，停下来看
    "$PY" qc.py frames "$shot" || { render "$shot" --quality final "$@"; "$PY" qc.py frames "$shot"; }
    "$PY" grade.py "$shot" --quality final
    ;;
  comp)
    need "${1:-}"; shot="$1"; shift
    "$PY" assemble.py --shot "$shot" --save "$@"
    ;;
  *) usage; exit 2 ;;
esac
