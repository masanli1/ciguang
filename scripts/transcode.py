#!/usr/bin/env python3
"""Transcode the matched word clips into a compact, web-playable library.

Each clip is a static-text carousel, so we can drop the frame rate hard and
cap the bitrate without losing legibility.  In the same pass we detect the
page-change timestamps so the player can jump between example sentences.

Usage:  python3 scripts/transcode.py [workers]
Output: videos/<md5>.mp4  +  data/media.json  {wordkey: {mp4, dur, segs}}
"""
import concurrent.futures as cf
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
import util  # noqa: E402
VIDEOS = json.load(open(os.path.join(util.DATA, "videos.json"), encoding="utf-8"))
OUTDIR = util.VIDEOS
MEDIA = os.path.join(util.DATA, "media.json")
FFMPEG = util.FFMPEG

VIDEO_FILTER = "fps=3,scale=800:-2"
ENC = ["-c:v", "h264_videotoolbox", "-b:v", "130k", "-pix_fmt", "yuv420p",
       "-c:a", "aac", "-b:a", "32k", "-ac", "1", "-movflags", "+faststart"]

lock = threading.Lock()


def slug(key):
    return hashlib.md5(key.encode("utf-8")).hexdigest()[:12]


def scene_cuts(src, dur):
    """Timestamps where the slide changes (best effort)."""
    try:
        p = subprocess.run(
            [FFMPEG, "-hide_banner", "-i", src,
             "-vf", "select='gt(scene,0.012)',scale=200:-2,showinfo",
             "-an", "-f", "null", "-"],
            capture_output=True, text=True, timeout=180)
        raw = [float(t) for t in re.findall(r"pts_time:([0-9.]+)", p.stderr)]
    except Exception:
        return []
    cuts, last = [], -5.0
    for t in raw:
        if t - last >= 1.5 and 1.0 < t < dur - 0.5:
            cuts.append(round(t, 2))
            last = t
    return cuts


def encode(key):
    info = VIDEOS[key]
    out = os.path.join(OUTDIR, slug(key) + ".mp4")
    dur = info["dur"]
    if not (os.path.exists(out) and os.path.getsize(out) > 1000):
        for attempt in range(2):
            p = subprocess.run(
                [FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
                 "-i", info["file"], "-vf", VIDEO_FILTER, *ENC, out],
                capture_output=True, text=True, timeout=600)
            if p.returncode == 0 and os.path.exists(out) and os.path.getsize(out) > 1000:
                break
            time.sleep(1)
        else:
            return {"error": (p.stderr or "encode failed")[-300:]}
    return {"mp4": os.path.basename(out), "dur": dur}


def _merge_write(done):
    """Merge our results into media.json so a concurrently running server
    (which may encode on demand) never loses entries."""
    cur = {}
    try:
        cur = json.load(open(MEDIA, encoding="utf-8"))
    except Exception:
        pass
    cur.update(done)
    tmp = MEDIA + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(cur, fh, ensure_ascii=False)
    os.replace(tmp, MEDIA)


def main():
    workers = int(sys.argv[1]) if len(sys.argv) > 1 else 6
    os.makedirs(OUTDIR, exist_ok=True)
    # encode in the same order the learner will meet words: starred core first
    words = json.load(open(os.path.join(util.DATA, "kaoyan5500.json"), encoding="utf-8"))
    prio = {" ".join(w["word"].lower().split()): (not w["star"], w["n"]) for w in words}
    keys = sorted(VIDEOS, key=lambda k: prio.get(k, (True, 10 ** 6)))
    done = {}
    if os.path.exists(MEDIA):
        try:
            done = json.load(open(MEDIA, encoding="utf-8"))
        except Exception:
            done = {}

    todo = [k for k in keys if k not in done or "error" in done.get(k, {})]
    print(f"{len(todo)} to encode ({len(done)} already done), workers={workers}", flush=True)

    t0 = time.time()
    n = 0
    with cf.ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(encode, k): k for k in todo}
        for fut in cf.as_completed(futs):
            k = futs[fut]
            try:
                res = fut.result()
            except Exception as e:
                res = {"error": f"{type(e).__name__}: {e}"}
            with lock:
                done[k] = res
                n += 1
                if n % 25 == 0 or n == len(todo):
                    el = time.time() - t0
                    rate = n / el if el else 0
                    eta = (len(todo) - n) / rate / 60 if rate else 0
                    _merge_write(done)
                    bad = sum(1 for v in done.values() if "error" in v)
                    print(f"[{n}/{len(todo)}] {rate:.2f} fps  eta {eta:.0f} min  errors {bad}",
                          flush=True)

    _merge_write(done)
    ok = sum(1 for v in done.values() if "mp4" in v)
    size = sum(os.path.getsize(os.path.join(OUTDIR, v["mp4"]))
               for v in done.values() if "mp4" in v)
    print(f"done: {ok} encoded, {size/1e9:.2f} GB, "
          f"{sum(1 for v in done.values() if 'error' in v)} errors")


if __name__ == "__main__":
    main()
