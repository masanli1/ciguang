#!/usr/bin/env python3
"""把不背单词的「沉浸刷词」右侧卡片录成单词视频（半自动补录）。

不替代用户做危险的点按，只接管：
  1. 激活不背单词
  2. 录右侧卡片区域（含系统音频，screencapture -A）
  3. 录制过程中可选自动左右切换例句（发横向滚动），把多条电影音频都带进来
  4. 裁切 → 转码 → 写进 data/media.json

用法：
  python3 scripts/bubei_capture.py record --word deprive --seconds 60
  python3 scripts/bubei_capture.py record --word arch --seconds 45 --mode window
  python3 scripts/bubei_capture.py import --word deprive --file ~/Desktop/x.mov
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(ROOT, "data")
VIDEOS = os.path.join(ROOT, "videos")
INBOX = os.path.join(ROOT, "inbox")
MEDIA = os.path.join(DATA, "media.json")
import util  # noqa: E402
FFMPEG = util.FFMPEG
UI = os.path.join(HERE, "ui", "ui")
BUNDLE = "cn.com.langeasy.LangEasyLexis"
PROC = "LangEasyLexis"

# 右侧卡片相对窗口的比例（窗口 1247x796 时实测 832,146,412,611）
PANEL = (0.623, 0.123, 0.330, 0.768)


def window_bounds():
    script = (f'tell application "System Events" to tell process "{PROC}" '
              f'to get {{position, size}} of window 1')
    p = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    nums = [int(s.strip()) for s in p.stdout.strip().split(",") if s.strip().isdigit()]
    if len(nums) < 4:
        raise RuntimeError("拿不到不背单词窗口位置，确认它已打开")
    return nums[0], nums[1], nums[2], nums[3]


def activate():
    subprocess.run(["open", "-b", BUNDLE], capture_output=True)
    time.sleep(1.5)


def region_for(mode):
    x, y, w, h = window_bounds()
    if mode == "panel":
        rx, ry, rw, rh = PANEL
        return (int(x + rx * w), int(y + ry * h), int(rw * w), int(rh * h))
    return (x, y + 28, w, h - 28)


def _auto_advance(stop, region, interval):
    """录制期间周期性左右切换例句，让多条电影音频都进画面。"""
    cx = region[0] + region[2] // 2
    cy = region[1] + region[3] // 2
    n = 0
    while not stop.wait(interval):
        dx = "-260" if n % 2 == 0 else "260"
        subprocess.run([UI, "hscroll", str(cx), str(cy), dx], capture_output=True)
        n += 1


def record(word, seconds, out, mode="panel", advance=6):
    subprocess.run(["pbcopy"], input=word.encode("utf-8"), check=False)
    activate()
    region = region_for(mode)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    rec = f"{region[0]},{region[1]},{region[2]},{region[3]}"
    p = subprocess.Popen(["screencapture", "-x", "-v", "-V", str(int(seconds)),
                          "-A", "-R", rec, out])

    stop = threading.Event()
    if advance and advance > 0 and os.path.exists(UI):
        threading.Thread(target=_auto_advance, args=(stop, region, advance),
                         daemon=True).start()
    try:
        p.wait(timeout=seconds + 40)
    finally:
        stop.set()
    if not os.path.exists(out) or os.path.getsize(out) < 1000:
        raise RuntimeError(f"录制失败 (code={p.returncode})")


def ingest(word, src):
    key = " ".join(word.lower().split())
    name = hashlib.md5(key.encode()).hexdigest()[:12] + ".mp4"
    out = os.path.join(VIDEOS, name)
    os.makedirs(VIDEOS, exist_ok=True)

    dur = 0.0
    p = subprocess.run([FFMPEG, "-hide_banner", "-i", src], capture_output=True, text=True)
    for line in p.stderr.splitlines():
        if "Duration:" in line:
            t = line.split("Duration:")[1].split(",")[0].strip()
            hh, mm, ss = t.split(":")
            dur = int(hh) * 3600 + int(mm) * 60 + float(ss)

    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-i", src,
           "-vf", "scale='min(800,iw)':-2,fps=6",
           "-c:v", "h264_videotoolbox", "-b:v", "200k", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "64k", "-ac", "1",
           "-movflags", "+faststart", out]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(out):
        raise RuntimeError("转码失败: " + r.stderr[-300:])

    try:
        cur = json.load(open(MEDIA, encoding="utf-8"))
    except Exception:
        cur = {}
    cur[key] = {"mp4": name, "dur": round(dur, 2), "src": "bubei"}
    tmp = MEDIA + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(cur, fh, ensure_ascii=False)
    os.replace(tmp, MEDIA)
    return name, dur


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("record")
    r.add_argument("--word", required=True)
    r.add_argument("--seconds", type=int, default=60)
    r.add_argument("--mode", default="panel", choices=["panel", "window"])
    r.add_argument("--advance", type=float, default=6.0,
                   help="自动切换例句的间隔秒数，0 表示不自动切")
    r.add_argument("--out", default="")

    i = sub.add_parser("import")
    i.add_argument("--word", required=True)
    i.add_argument("--file", required=True)

    a = ap.parse_args()
    os.makedirs(INBOX, exist_ok=True)

    if a.cmd == "record":
        out = a.out or os.path.join(INBOX, a.word.replace(" ", "_") + ".mov")
        record(a.word, a.seconds, out, a.mode, a.advance)
        name, dur = ingest(a.word, out)
        print(json.dumps({"ok": True, "word": a.word, "mp4": name, "dur": dur,
                          "raw": out}, ensure_ascii=False))
    else:
        name, dur = ingest(a.word, a.file)
        print(json.dumps({"ok": True, "word": a.word, "mp4": name, "dur": dur},
                         ensure_ascii=False))


if __name__ == "__main__":
    main()
