#!/usr/bin/env python3
"""从单词视频里抽帧 OCR，生成纯文字卡片（替代 6.6 GB 的视频）。

流程：
  1. ffmpeg 场景检测得到换页时间点（每个视频约 10-30 页）
  2. 每页取一帧，缩到固定宽度
  3. RapidOCR 识别，按行的中英文比例拆成「英文例句 + 中文翻译」
  4. 汇总成 data/text_cards.json

用法：
  python3 scripts/ocr_extract.py --limit 20          # 先跑 20 个看看
  python3 scripts/ocr_extract.py --workers 6         # 全量
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.environ.get("CIGUANG_DATA", os.path.join(ROOT, "data"))
VIDEOS = os.environ.get("CIGUANG_VIDEOS", os.path.join(ROOT, "videos"))

CJK = re.compile(r"[\u4e00-\u9fff]")
LATIN = re.compile(r"[A-Za-z]")
WORD = re.compile(r"[A-Za-z][A-Za-z'\-]*")


def find_ffmpeg():
    for c in (os.environ.get("CIGUANG_FFMPEG"), "/opt/homebrew/bin/ffmpeg",
              "/usr/local/bin/ffmpeg",
              "/Applications/Downie 4.app/Contents/Resources/ffmpeg",
              "/Applications/Permute 4.app/Contents/MacOS/ffmpeg"):
        if c and os.path.exists(c):
            return c
    return "ffmpeg"


FFMPEG = find_ffmpeg()


def page_times(src, dur):
    """画面切换的时间点（近似换页）。"""
    try:
        p = subprocess.run(
            [FFMPEG, "-hide_banner", "-i", src,
             "-vf", "select='gt(scene,0.012)',scale=200:-2,showinfo",
             "-an", "-f", "null", "-"],
            capture_output=True, text=True, timeout=180)
        raw = [float(t) for t in re.findall(r"pts_time:([0-9.]+)", p.stderr)]
    except Exception:
        return [1.0]
    cuts, last = [], -5.0
    for t in raw:
        if t - last >= 1.5 and 1.0 < t < dur - 0.3:
            cuts.append(t)
            last = t
    if not cuts:
        cuts = [1.0]
    # 每页中点取帧，避开切换动画
    nxt = cuts[1:] + [dur]
    return [(a + b) / 2 for a, b in zip(cuts, nxt)]


def grab(src, ts, out, width=1000):
    """取一帧，并裁掉上半部分的配图，只留文字区。"""
    vf = (f"crop=iw:ih*0.50:0:ih*0.45,scale={width}:-2")
    p = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
                        "-ss", f"{ts:.2f}", "-i", src, "-frames:v", "1",
                        "-vf", vf, out],
                       capture_output=True, timeout=60)
    return p.returncode == 0 and os.path.exists(out)


def respace(text):
    """OCR 出来的英文没有空格，用词频分词补回来，保留标点与数字。"""
    import wordninja

    def fix(m):
        w = m.group(0)
        if len(w) <= 2:
            return w
        return " ".join(wordninja.split(w))

    out = WORD.sub(fix, text)
    out = re.sub(r"(?<=[A-Za-z0-9])(?=[0-9])", " ", out)
    out = re.sub(r"(?<=[0-9])(?=[A-Za-z])", " ", out)
    out = re.sub(r"\s*([,.;:!?])\s*", r"\1 ", out)
    return re.sub(r"\s{2,}", " ", out).strip()


def is_cjk(line):
    c = len(CJK.findall(line))
    l = len(LATIN.findall(line))
    return c > l


def ocr_frame(engine, path):
    try:
        res, _ = engine(path)
    except Exception:
        return []
    if not res:
        return []
    rows = []
    for box, text, score in res:
        ys = [p[1] for p in box]
        xs = [p[0] for p in box]
        rows.append({"y": sum(ys) / 4, "x": min(xs), "text": text.strip(),
                     "score": float(score)})
    rows.sort(key=lambda r: r["y"])
    return rows


def split_pair(rows):
    """把一页的行拆成 (英文, 中文)。"""
    if not rows:
        return None, None
    en, zh = [], []
    for r in rows:
        t = r["text"]
        if not t:
            continue
        if is_cjk(t):
            zh.append(t)
        else:
            en.append(t)
    en_s = respace(" ".join(en))
    zh_s = " ".join(zh).strip()
    if len(en_s) < 4:
        return None, None
    return en_s, zh_s


def process(args):
    key, path, dur, max_pages, tmpdir = args
    out = []
    seen = set()
    for i, ts in enumerate(page_times(path, dur or 120)):
        if i >= max_pages:
            break
        fp = os.path.join(tmpdir, f"{os.getpid()}_{i}.png")
        if not grab(path, ts, fp):
            continue
        rows = ocr_frame(_engine, fp)
        en, zh = split_pair(rows)
        try:
            os.remove(fp)
        except OSError:
            pass
        if en and en not in seen:
            seen.add(en)
            out.append({"en": en, "zh": zh or ""})
    return key, out


_engine = None
args_dur = {}


def _init_engine():
    """每个子进程各自加载一次模型，并限制线程数避免互相抢核。"""
    global _engine
    os.environ.setdefault("OMP_NUM_THREADS", "2")
    from rapidocr_onnxruntime import RapidOCR
    try:
        _engine = RapidOCR(intra_op_num_threads=2)
    except TypeError:
        _engine = RapidOCR()


def main():
    global _engine, args_dur
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--out", default=os.path.join(DATA, "text_cards.json"))
    ap.add_argument("--max-pages", type=int, default=12)
    a = ap.parse_args()

    from rapidocr_onnxruntime import RapidOCR  # noqa

    words = json.load(open(os.path.join(DATA, "kaoyan5500.json"), encoding="utf-8"))
    by_key = {" ".join(w["word"].lower().split()): w for w in words}
    media = json.load(open(os.path.join(DATA, "media.json"), encoding="utf-8"))
    videos_idx = json.load(open(os.path.join(DATA, "videos.json"), encoding="utf-8"))

    tasks = []
    for k, m in media.items():
        if not m.get("mp4"):
            continue
        p = os.path.join(VIDEOS, m["mp4"])
        if not os.path.exists(p):
            continue
        args_dur[k] = (videos_idx.get(k) or {}).get("dur") or m.get("dur") or 0
        tasks.append((k, p))
    # 核心词优先，和背词顺序一致
    tasks.sort(key=lambda t: (not by_key.get(t[0], {}).get("star"),
                              by_key.get(t[0], {}).get("n", 1 << 30)))
    if a.limit:
        tasks = tasks[:a.limit]
    print(f"待处理 {len(tasks)} 个视频", flush=True)

    _engine = RapidOCR()
    tmpdir = tempfile.mkdtemp()
    result = {}
    if os.path.exists(a.out):
        try:
            result = json.load(open(a.out, encoding="utf-8"))
        except Exception:
            result = {}

    tasks = [(k, p) for k, p in tasks if not (result.get(k) or [])]
    print(f"跳过已完成，剩 {len(tasks)} 个", flush=True)
    payload = [(k, p, args_dur.get(k) or 120, a.max_pages, tmpdir) for k, p in tasks]
    if a.workers > 1:
        from concurrent.futures import ProcessPoolExecutor
        with ProcessPoolExecutor(max_workers=a.workers,
                                 initializer=_init_engine) as ex:
            for i, (k, pages) in enumerate(ex.map(process, payload)):
                result[k] = pages
                if (i + 1) % 10 == 0:
                    json.dump(result, open(a.out, "w", encoding="utf-8"), ensure_ascii=False)
                    print(f"[{i+1}/{len(payload)}] {k}: {len(pages)} 页", flush=True)
    else:
        for i, item in enumerate(payload):
            k, pages = process(item)
            result[k] = pages
            if (i + 1) % 10 == 0:
                json.dump(result, open(a.out, "w", encoding="utf-8"), ensure_ascii=False)
                print(f"[{i+1}/{len(payload)}] {k}: {len(pages)} 页", flush=True)

    json.dump(result, open(a.out, "w", encoding="utf-8"), ensure_ascii=False)
    pages = sum(len(v) for v in result.values())
    print(f"完成：{len(result)} 个词，{pages} 页 → {a.out}")


if __name__ == "__main__":
    main()
