#!/usr/bin/env python3
"""Index the per-word clips on /Volumes/T1000 and match them to the 5500 syllabus.

Video dir : /Volumes/T1000/已经上传单词   (one clip per word, named "<Word>.mov")
Word list : data/kaoyan5500.json
Outputs   : data/videos.json  {wordkey: {file, name, dur, size}}
            data/coverage.json
"""
import json
import re
import os
import struct
import unicodedata
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
import util  # noqa: E402
VIDEO_DIR = os.environ.get("CIGUANG_SOURCE", "/Volumes/T1000/已经上传单词")
WORDS = os.path.join(util.DATA, "kaoyan5500.json")
OUT = os.path.join(util.DATA, "videos.json")
COV = os.path.join(util.DATA, "coverage.json")


def mov_duration(path):
    """Read duration from the mvhd atom of an ISOBMFF/QuickTime file."""
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            end = fh.tell()
            fh.seek(0)
            pos = 0
            while pos < end:
                fh.seek(pos)
                hdr = fh.read(8)
                if len(hdr) < 8:
                    break
                size, kind = struct.unpack(">I4s", hdr)
                if size == 1:
                    size = struct.unpack(">Q", fh.read(8))[0]
                elif size == 0:
                    size = end - pos
                if kind in (b"moov", b"trak"):
                    pos += 8 if size != 1 else 16
                    continue
                if kind == b"mvhd":
                    fh.seek(pos + (8 if size != 1 else 16))
                    body = fh.read(32)
                    ver = body[0]
                    if ver == 1:
                        timescale = struct.unpack(">I", body[20:24])[0]
                        duration = struct.unpack(">Q", body[24:32])[0]
                    else:
                        timescale = struct.unpack(">I", body[12:16])[0]
                        duration = struct.unpack(">I", body[16:20])[0]
                    return duration / timescale if timescale else 0.0
                pos += size
    except Exception:
        pass
    return 0.0


def norm(s):
    s = unicodedata.normalize("NFKD", s.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.replace("\u2019", "'").replace("-", " ")
    s = re.sub(r"[^a-z0-9' ]", " ", s)      # drop CJK/symbol noise from clip names
    return " ".join(s.split())


def variants(key):
    """All plausible surface forms for a syllabus headword.

    Handles optional-letter spellings ('accommodation(s)', 'alumin(i)um'),
    alias pairs ('anyone=anybody', 'analyse/analyze') and inflections in
    both directions, since clips are often named in an inflected form
    ('Artists.mov', 'Acknowledging.mov', 'adored.mov').
    """
    forms = {key}
    for sep in ("=", "/"):
        if sep in key:
            forms.update(p.strip() for p in key.split(sep) if p.strip())

    expanded = set()
    for f in forms:
        expanded.add(f)
        if "(" in f and ")" in f:
            no_paren = re.sub(r"\([^)]*\)", "", f).strip()
            with_paren = re.sub(r"\(([^)]*)\)", r"\1", f).strip()
            if no_paren:
                expanded.add(no_paren)
            if with_paren:
                expanded.add(with_paren)

    VOWELS = "aeiou"
    out = set()
    for b in expanded:
        out.add(b)

        # --- strip inflections ---
        if b.endswith("ies") and len(b) > 4:
            out.add(b[:-3] + "y")
        if b.endswith("es") and len(b) > 3:
            out.add(b[:-2])
        if b.endswith("s") and len(b) > 3:
            out.add(b[:-1])
        if b.endswith("ing") and len(b) > 5:
            out.add(b[:-3])
            out.add(b[:-3] + "e")
        if b.endswith("ed") and len(b) > 4:
            out.add(b[:-2])
            out.add(b[:-1])
        if b.endswith("ly") and len(b) > 4:
            out.add(b[:-2])

        # --- add inflections ---
        out.add(b + "s")
        out.add(b + "es")
        if b.endswith("y") and len(b) > 2 and b[-2] not in VOWELS:
            out.add(b[:-1] + "ies")
            out.add(b[:-1] + "ied")
        if b.endswith("e"):
            out.add(b + "d")
            out.add(b[:-1] + "ing")
            out.add(b + "s")
        elif len(b) > 2 and b[-1] not in VOWELS and b[-2] in VOWELS and b[-3] not in VOWELS:
            out.add(b + b[-1] + "ing")
            out.add(b + b[-1] + "ed")
            out.add(b + "ing")
            out.add(b + "ed")
        else:
            out.add(b + "ing")
            out.add(b + "ed")

    return {o for o in out if o}


def main():
    words = json.load(open(WORDS, encoding="utf-8"))
    clips = {}
    for f in os.listdir(VIDEO_DIR):
        if f.startswith("._") or f.startswith("."):
            continue
        if not f.lower().endswith((".mov", ".mp4")):
            continue
        stem = os.path.splitext(f)[0].strip()
        clips[norm(stem)] = f

    matched, missing = {}, []
    for w in words:
        key = " ".join(w["word"].lower().split())
        hit = None
        for cand in variants(key):
            if norm(cand) in clips:
                hit = clips[norm(cand)]
                break
        if hit:
            matched[key] = hit
        else:
            missing.append(key)

    out = {}
    for key, fname in matched.items():
        p = os.path.join(VIDEO_DIR, fname)
        st = os.stat(p)
        out[key] = {"file": p, "name": os.path.splitext(fname)[0],
                    "dur": round(mov_duration(p), 2), "size": st.st_size}

    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    cov = {"syllabus": len(words), "matched": len(out), "missing": len(missing),
           "clips_on_disk": len(clips), "missing_sample": missing[:40]}
    json.dump(cov, open(COV, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    durs = [v["dur"] for v in out.values() if v["dur"]]
    print(json.dumps({k: cov[k] for k in ("syllabus", "matched", "missing", "clips_on_disk")},
                     ensure_ascii=False))
    if durs:
        print(f"duration: mean {sum(durs)/len(durs):.1f}s  median {sorted(durs)[len(durs)//2]:.1f}s")
    print("missing sample:", missing[:25])


if __name__ == "__main__":
    main()
