#!/usr/bin/env python3
"""Extract the 考研英语大纲词汇5500 syllabus from the Kindle azw3 into JSON.

Source: /Volumes/T1000/kd/考研英语大纲词汇5500 - 新东方考试研究中心.azw3
Output: data/kaoyan5500.json  ->  [{n, word, phonetic, def, star}, ...]
"""
import json
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(HERE, "_lib"))

import mobi  # noqa: E402

AZW3 = os.environ.get("CIGUANG_AZW3", "/Volumes/T1000/kd/考研英语大纲词汇5500 - 新东方考试研究中心.azw3")
OUT = os.path.join(os.environ.get("CIGUANG_DATA", os.path.join(ROOT, "data")), "kaoyan5500.json")

TITLE_RE = re.compile(r'<p class="word-title">(.*?)</p>', re.S)
NUM_RE = re.compile(r'^\s*(\d+)\s*')
PINYIN_RE = re.compile(r'<span class="yinbiao">(.*?)</span>', re.S)
TAG_RE = re.compile(r"<[^>]+>")


def clean(s):
    s = TAG_RE.sub("", s)
    s = s.replace("\u00a0", " ").replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    return re.sub(r"\s+", " ", s).strip()


def main():
    tdir, _ = mobi.extract(AZW3)
    textdir = os.path.join(tdir, "mobi8", "OEBPS", "Text")
    parts = sorted(
        (f for f in os.listdir(textdir) if re.match(r"part\d+\.xhtml$", f)),
        key=lambda f: int(re.search(r"\d+", f).group()))

    entries, seen = [], set()
    for f in parts:
        html = open(os.path.join(textdir, f), encoding="utf-8").read()
        titles = list(TITLE_RE.finditer(html))
        for i, m in enumerate(titles):
            inner = m.group(1)
            num = NUM_RE.match(TAG_RE.sub("", inner))
            if not num:
                continue
            n = int(num.group(1))
            star = "★" in inner
            pm = PINYIN_RE.search(inner)
            phonetic = clean(pm.group(1)) if pm else ""
            head = inner[: pm.start()] if pm else inner
            head = TAG_RE.sub("", head)
            head = NUM_RE.sub("", head).replace("★", "")
            word = re.sub(r"\s+", " ", head).strip()
            word = re.sub(r"^\d+\s*", "", word)
            if not word:
                continue
            seg_end = titles[i + 1].start() if i + 1 < len(titles) else len(html)
            dm = re.search(r'<p class="bodytext">(.*?)</p>', html[m.end():seg_end], re.S)
            definition = clean(dm.group(1)) if dm else ""
            key = word.lower()
            if key in seen:
                continue
            seen.add(key)
            entries.append({"n": n, "word": word, "phonetic": phonetic,
                            "def": definition, "star": star})

    entries.sort(key=lambda e: e["n"])
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(entries, fh, ensure_ascii=False, indent=1)

    shutil.rmtree(tdir, ignore_errors=True)
    stars = sum(1 for e in entries if e["star"])
    print(f"wrote {len(entries)} words ({stars} starred) -> {OUT}")
    print("first:", entries[:3])
    print("last:", entries[-2:])


if __name__ == "__main__":
    main()
