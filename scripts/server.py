#!/usr/bin/env python3
"""Local study server for 考研英语二 单词视频记忆系统.

Owns the FSRS schedule (SQLite), serves the web app, and streams the
transcoded word clips with HTTP range support.

    python3 scripts/server.py [--port 8791]
"""
import argparse
import json
import threading
import math
import mimetypes
import os
import re
import sqlite3
import subprocess
import sys
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WEB = os.path.join(ROOT, "web")
sys.path.insert(0, HERE)
import fsrs  # noqa: E402

# 可以在命令行或环境变量里改，默认放在仓库内的 data/ 和 videos/
DATA = os.path.join(ROOT, "data")
VIDEOS = os.path.join(ROOT, "videos")
DB = os.path.join(DATA, "progress.db")

WORDS = []
VIDEO_INDEX = {}
BY_KEY = {}
FFMPEG = "ffmpeg"
PORT = 8791


def find_ffmpeg():
    """找可用的 ffmpeg：环境变量 → PATH → 常见位置 → 带自带 ffmpeg 的 App。"""
    import shutil
    cands = [os.environ.get("CIGUANG_FFMPEG"), shutil.which("ffmpeg"),
             "/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg",
             "/Applications/Downie 4.app/Contents/Resources/ffmpeg",
             "/Applications/Permute 4.app/Contents/MacOS/ffmpeg"]
    for c in cands:
        if c and os.path.exists(c):
            return c
    return "ffmpeg"


def configure(data_dir, video_dir):
    """加载词表与视频索引；缺文件时以空库启动，前端会显示引导页。"""
    global DATA, VIDEOS, DB, WORDS, VIDEO_INDEX, BY_KEY, FFMPEG
    DATA = os.path.abspath(data_dir)
    VIDEOS = os.path.abspath(video_dir)
    DB = os.path.join(DATA, "progress.db")
    FFMPEG = find_ffmpeg()
    os.makedirs(DATA, exist_ok=True)
    os.makedirs(VIDEOS, exist_ok=True)

    words_path = os.path.join(DATA, "kaoyan5500.json")
    WORDS = json.load(open(words_path, encoding="utf-8")) if os.path.exists(words_path) else []
    videos_path = os.path.join(DATA, "videos.json")
    VIDEO_INDEX = (json.load(open(videos_path, encoding="utf-8"))
                   if os.path.exists(videos_path) else {})
    BY_KEY = {" ".join(w["word"].lower().split()): w for w in WORDS}
    return len(WORDS), len(VIDEO_INDEX)


DEFAULTS = {
    "new_per_day": 20,
    "review_limit": 200,
    "desired_retention": 0.9,
    "autoplay": True,
    "speed": 1.0,
    "show_def": "after",
    "new_order": "star",
    "session_cap": 300,
    "text_first": True,
}


# ---------------------------------------------------------------- storage
def db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = db()
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS cards(
        key TEXT PRIMARY KEY, state INT NOT NULL, due REAL NOT NULL,
        stability REAL, difficulty REAL, reps INT DEFAULT 0, lapses INT DEFAULT 0,
        last_review REAL, created REAL, suspended INT DEFAULT 0);
    CREATE TABLE IF NOT EXISTS revlog(
        id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT, ts REAL, grade INT,
        elapsed REAL, state_before INT, s_before REAL, s_after REAL,
        d_after REAL, interval REAL);
    CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
    CREATE TABLE IF NOT EXISTS segments(key TEXT PRIMARY KEY, ts TEXT);
    CREATE INDEX IF NOT EXISTS idx_cards_due ON cards(state, due);
    CREATE INDEX IF NOT EXISTS idx_revlog_ts ON revlog(ts);
    """)
    conn.commit()
    conn.close()


def get_settings():
    s = dict(DEFAULTS)
    conn = db()
    for row in conn.execute("SELECT k, v FROM settings"):
        try:
            s[row["k"]] = json.loads(row["v"])
        except Exception:
            s[row["k"]] = row["v"]
    conn.close()
    return s


def put_settings(patch):
    conn = db()
    for k, v in patch.items():
        if k in DEFAULTS:
            conn.execute("INSERT INTO settings(k,v) VALUES(?,?) "
                         "ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                         (k, json.dumps(v)))
    conn.commit()
    conn.close()
    return get_settings()


def day_start(ts=None):
    lt = time.localtime(ts if ts is not None else time.time())
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))


def all_cards():
    conn = db()
    rows = {r["key"]: dict(r) for r in conn.execute("SELECT * FROM cards")}
    conn.close()
    return rows


_MEDIA_CACHE = {"mtime": 0, "data": {}}
_TEXT_CACHE = {"mtime": 0, "data": {}}
_CAP = {"running": False, "word": None, "end": 0, "seconds": 0,
        "error": None, "mp4": None, "done": 0}
_CAP_LOCK = threading.Lock()
_MEDIA_LOCK = threading.Lock()    # guards media.json writes
_ENCODE_LOCK = threading.Lock()   # serialises on-demand ffmpeg runs


def media_map():
    path = os.path.join(DATA, "media.json")
    try:
        mt = os.path.getmtime(path)
        if mt != _MEDIA_CACHE["mtime"]:
            _MEDIA_CACHE["data"] = json.load(open(path, encoding="utf-8"))
            _MEDIA_CACHE["mtime"] = mt
    except Exception:
        pass
    return _MEDIA_CACHE["data"]


def text_map():
    """OCR 出来的文字卡片 {word: [{en, zh}]}。"""
    path = os.path.join(DATA, "text_cards.json")
    try:
        mt = os.path.getmtime(path)
        if mt != _TEXT_CACHE["mtime"]:
            _TEXT_CACHE["data"] = json.load(open(path, encoding="utf-8"))
            _TEXT_CACHE["mtime"] = mt
    except Exception:
        pass
    return _TEXT_CACHE["data"]


def median_duration():
    ds = sorted(v["dur"] for v in VIDEO_INDEX.values() if v.get("dur"))
    return ds[len(ds) // 2] if ds else 60.0


# ---------------------------------------------------------------- queue
def new_word_keys(order):
    keys = [k for k in BY_KEY]
    if order == "alpha":
        keys.sort(key=lambda k: BY_KEY[k]["word"].lower())
    elif order == "random":
        import random
        random.shuffle(keys)
    else:  # star first, then syllabus order
        keys.sort(key=lambda k: (not BY_KEY[k]["star"], BY_KEY[k]["n"]))
    return keys


def build_session():
    st = get_settings()
    now = time.time()
    cards = all_cards()
    ds = day_start(now)

    due = [c for c in cards.values()
           if c["state"] > 0 and c["due"] <= now and not c["suspended"]]
    due.sort(key=lambda c: c["due"])

    introduced_today = sum(1 for c in cards.values() if (c["created"] or 0) >= ds)
    new_quota = max(0, int(st["new_per_day"]) - introduced_today)

    fresh = []
    if new_quota:
        for k in new_word_keys(st["new_order"]):
            if k in cards:
                continue
            fresh.append(k)
            if len(fresh) >= new_quota:
                break

    review_limit = int(st["review_limit"])
    due = due[:review_limit]

    queue = [c["key"] for c in due] + fresh
    queue = queue[:int(st["session_cap"])]

    return {
        "queue": queue,
        "due_total": sum(1 for c in cards.values()
                         if c["state"] > 0 and c["due"] <= now and not c["suspended"]),
        "new_available": len(BY_KEY) - len([k for k in cards if k in BY_KEY]),
        "new_quota": new_quota,
        "introduced_today": introduced_today,
        "reviews_today": conn_count_today(ds),
        "cards": {k: card_payload(k, cards.get(k), st, now) for k in queue},
    }


def conn_count_today(ds):
    conn = db()
    n = conn.execute("SELECT COUNT(*) FROM revlog WHERE ts>=?", (ds,)).fetchone()[0]
    conn.close()
    return n


def card_payload(key, card, st, now):
    w = BY_KEY[key]
    med = media_map().get(key) or {}
    mp4 = med.get("mp4")
    path = os.path.join(VIDEOS, mp4) if mp4 else None
    has_media = bool(path and os.path.exists(path))
    state = card["state"] if card else fsrs.NEW
    c0 = card or {}
    base = {"state": state, "stability": c0.get("stability") or 0,
            "difficulty": c0.get("difficulty") or 0,
            "reps": c0.get("reps") or 0,
            "lapses": c0.get("lapses") or 0,
            "due": c0.get("due") or 0}
    ivl = fsrs.predict_intervals(
        {"state": state,
         "stability": base["stability"] or 0,
         "difficulty": base["difficulty"] or 0,
         "last_review": card["last_review"] if card else 0},
        now, float(st["desired_retention"]))
    return {
        "key": key, "word": w["word"], "phonetic": w["phonetic"],
        "def": w["def"], "star": w["star"], "n": w["n"],
        "media": f"media/{mp4}" if has_media else None,
        "text": text_map().get(key) or [],
        "dur": med.get("dur") or 0,
        "has_video": key in VIDEO_INDEX,
        "state": state,
        "stability": round(base["stability"] or 0, 2),
        "difficulty": round(base["difficulty"] or 0, 2),
        "reps": base["reps"], "lapses": base["lapses"],
        "intervals": {str(g): round(ivl[g]) for g in ivl},
        "suspended": bool(c0.get("suspended")),
    }


# ---------------------------------------------------------------- actions
def review(key, grade):
    if key not in BY_KEY:
        raise ValueError("unknown word")
    now = time.time()
    st = get_settings()
    conn = db()
    row = conn.execute("SELECT * FROM cards WHERE key=?", (key,)).fetchone()
    card = dict(row) if row else {"state": fsrs.NEW, "stability": 0,
                                  "difficulty": 0, "due": 0, "last_review": 0,
                                  "reps": 0, "lapses": 0, "suspended": 0,
                                  "created": 0}
    before = {"state": card["state"], "s": card["stability"] or 0}
    elapsed = (now - card["last_review"]) / 86400.0 if card.get("last_review") else 0.0
    upd = fsrs.grade_card(card, grade, now, float(st["desired_retention"]))

    conn.execute("""INSERT INTO cards(key,state,due,stability,difficulty,reps,lapses,
                    last_review,created,suspended) VALUES(?,?,?,?,?,?,?,?,?,0)
                    ON CONFLICT(key) DO UPDATE SET
                    state=excluded.state, due=excluded.due,
                    stability=excluded.stability, difficulty=excluded.difficulty,
                    reps=excluded.reps, lapses=excluded.lapses,
                    last_review=excluded.last_review""",
                 (key, upd["state"], upd["due"], upd["stability"], upd["difficulty"],
                  upd["reps"], upd.get("lapses", 0), now,
                  card.get("created") or now))
    conn.execute("""INSERT INTO revlog(key,ts,grade,elapsed,state_before,s_before,
                    s_after,d_after,interval) VALUES(?,?,?,?,?,?,?,?,?)""",
                 (key, now, grade, elapsed, before["state"], before["s"],
                  upd["stability"], upd["difficulty"],
                  (upd["due"] - now) / 86400.0))
    conn.commit()
    conn.close()

    payload = card_payload(key, {**card, **upd, "created": card.get("created") or now},
                           st, now)
    payload["state"] = upd["state"]
    return payload


def ensure_media(key):
    """Transcode this word on demand if the bulk job has not reached it yet."""
    if key not in VIDEO_INDEX:
        return None
    import hashlib
    name = hashlib.md5(key.encode()).hexdigest()[:12] + ".mp4"
    out = os.path.join(VIDEOS, name)
    if os.path.exists(out) and os.path.getsize(out) > 1000:
        if not (media_map().get(key) or {}).get("mp4"):
            _record_media(key, name)
        return name
    with _ENCODE_LOCK:
        if os.path.exists(out) and os.path.getsize(out) > 1000:
            _record_media(key, name)
            return name
        os.makedirs(VIDEOS, exist_ok=True)
        p = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
                            "-i", VIDEO_INDEX[key]["file"], "-vf", "fps=3,scale=800:-2",
                            "-c:v", "h264_videotoolbox", "-b:v", "130k",
                            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "32k",
                            "-ac", "1", "-movflags", "+faststart", out],
                           capture_output=True, timeout=600)
        if p.returncode != 0 or not os.path.exists(out):
            return None
        _record_media(key, name)
    return name


def _record_media(key, name):
    """Merge one entry into media.json without clobbering the bulk job."""
    with _MEDIA_LOCK:
        path = os.path.join(DATA, "media.json")
        try:
            cur = json.load(open(path, encoding="utf-8"))
        except Exception:
            cur = {}
        cur[key] = {"mp4": name, "dur": VIDEO_INDEX[key]["dur"]}
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(cur, fh, ensure_ascii=False)
        os.replace(tmp, path)
        _MEDIA_CACHE["data"] = cur
        _MEDIA_CACHE["mtime"] = os.path.getmtime(path)


def missing_words():
    """大纲里没有对应视频的词（排除已补录的）。"""
    med = media_map()
    out = []
    for k, w in BY_KEY.items():
        if k in VIDEO_INDEX:
            continue
        if (med.get(k) or {}).get("mp4"):
            if os.path.exists(os.path.join(VIDEOS, med[k]["mp4"])):
                continue
        out.append({"key": k, "word": w["word"], "def": w["def"],
                    "star": w["star"], "n": w["n"]})
    out.sort(key=lambda x: (not x["star"], x["n"]))
    return out


def _capture_worker(word, seconds, mode="panel", advance=6):
    try:
        p = subprocess.run([sys.executable, os.path.join(HERE, "bubei_capture.py"),
                            "record", "--word", word, "--seconds", str(seconds),
                            "--mode", mode, "--advance", str(advance)],
                           capture_output=True, text=True, timeout=seconds + 180)
        lines = [l for l in p.stdout.strip().splitlines() if l.startswith("{")]
        if not lines:
            raise RuntimeError((p.stderr or "录制没有返回结果")[-300:])
        res = json.loads(lines[-1])
        _CAP["mp4"] = res.get("mp4")
        _CAP["done"] = 1
    except Exception as e:
        _CAP["error"] = f"{type(e).__name__}: {e}"
    finally:
        _CAP["running"] = False


def get_segments(key):
    conn = db()
    row = conn.execute("SELECT ts FROM segments WHERE key=?", (key,)).fetchone()
    if row:
        conn.close()
        return json.loads(row["ts"])
    conn.close()
    if key not in VIDEO_INDEX:
        return []
    src = VIDEO_INDEX[key]["file"]
    dur = VIDEO_INDEX[key]["dur"]
    try:
        p = subprocess.run([FFMPEG, "-hide_banner", "-i", src,
                            "-vf", "select='gt(scene,0.012)',scale=200:-2,showinfo",
                            "-an", "-f", "null", "-"],
                           capture_output=True, text=True, timeout=300)
        raw = [float(t) for t in re.findall(r"pts_time:([0-9.]+)", p.stderr)]
    except Exception:
        raw = []
    segs, last = [], -5.0
    for t in raw:
        if t - last >= 1.5 and 1.0 < t < dur - 0.5:
            segs.append(round(t, 2))
            last = t
    conn = db()
    conn.execute("INSERT OR REPLACE INTO segments(key,ts) VALUES(?,?)",
                 (key, json.dumps(segs)))
    conn.commit()
    conn.close()
    return segs


def stats():
    now = time.time()
    ds = day_start(now)
    conn = db()
    cards = all_cards()
    total_seen = len([k for k in cards if k in BY_KEY])
    due_now = sum(1 for c in cards.values() if c["state"] > 0 and c["due"] <= now)
    learning = sum(1 for c in cards.values() if c["state"] in (fsrs.LEARNING, fsrs.RELEARNING))
    young = sum(1 for c in cards.values() if c["state"] == fsrs.REVIEW and (c["stability"] or 0) < 21)
    mature = sum(1 for c in cards.values() if c["state"] == fsrs.REVIEW and (c["stability"] or 0) >= 21)

    today_reviews = conn.execute("SELECT COUNT(*) FROM revlog WHERE ts>=?", (ds,)).fetchone()[0]
    total_reviews = conn.execute("SELECT COUNT(*) FROM revlog").fetchone()[0]
    good = conn.execute("SELECT COUNT(*) FROM revlog WHERE grade>=3 AND ts>=?",
                        (now - 30 * 86400,)).fetchone()[0]
    all30 = conn.execute("SELECT COUNT(*) FROM revlog WHERE ts>=?",
                         (now - 30 * 86400,)).fetchone()[0]

    # daily activity, last 365 days
    days = {}
    for r in conn.execute("SELECT ts, grade FROM revlog WHERE ts>=?", (now - 366 * 86400,)):
        d = time.strftime("%Y-%m-%d", time.localtime(r["ts"]))
        e = days.setdefault(d, {"n": 0, "good": 0})
        e["n"] += 1
        e["good"] += 1 if r["grade"] >= 3 else 0

    # forecast: due counts for the next 30 days
    forecast = [0] * 31
    for c in cards.values():
        if c["state"] > 0 and c["due"] > now:
            dd = int((c["due"] - now) // 86400)
            if dd < 31:
                forecast[dd] += 1

    # streak
    streak, cur = 0, ds
    while True:
        k = time.strftime("%Y-%m-%d", time.localtime(cur))
        if days.get(k, {}).get("n", 0) > 0:
            streak += 1
            cur -= 86400
        else:
            break

    conn.close()
    return {
        "seen": total_seen, "total_words": len(BY_KEY),
        "due_now": due_now, "learning": learning, "young": young, "mature": mature,
        "new_left": len(BY_KEY) - total_seen,
        "today_reviews": today_reviews, "total_reviews": total_reviews,
        "retention_30d": round(good / all30, 3) if all30 else None,
        "days": days, "forecast": forecast, "streak": streak,
    }


def browse(q="", filt="all", offset=0, limit=60):
    cards = all_cards()
    q = (q or "").strip().lower()
    items = []
    for k, w in BY_KEY.items():
        c = cards.get(k)
        state = c["state"] if c else fsrs.NEW
        if filt == "new" and state != fsrs.NEW:
            continue
        if filt == "learning" and state not in (fsrs.LEARNING, fsrs.RELEARNING):
            continue
        if filt == "review" and state != fsrs.REVIEW:
            continue
        if filt == "star" and not w["star"]:
            continue
        if q and q not in k and q not in w["def"].lower():
            continue
        items.append({"key": k, "word": w["word"], "def": w["def"],
                      "phonetic": w["phonetic"], "star": w["star"],
                      "state": state, "n": w["n"],
                      "due": c["due"] if c else 0,
                      "has_video": k in VIDEO_INDEX})
    items.sort(key=lambda x: x["n"])
    return {"total": len(items), "items": items[offset:offset + limit]}


# ---------------------------------------------------------------- http
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False)
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(data)
        except BrokenPipeError:
            pass

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        path, qs = u.path, urllib.parse.parse_qs(u.query)

        if path == "/api/session":
            return self._send(200, build_session())
        if path == "/api/card":
            key = (qs.get("key") or [""])[0]
            cards = all_cards()
            if key not in BY_KEY:
                return self._send(404, {"error": "not found"})
            return self._send(200, card_payload(key, cards.get(key), get_settings(), time.time()))
        if path == "/api/segments":
            return self._send(200, {"segs": get_segments((qs.get("key") or [""])[0])})
        if path == "/api/ensure":
            name = ensure_media((qs.get("key") or [""])[0])
            return self._send(200, {"media": f"media/{name}" if name else None})
        if path == "/api/channel":
            scope = (qs.get("scope") or ["cores"])[0]
            med = media_map()
            items = []
            for k, w in BY_KEY.items():
                if scope == "cores" and not w["star"]:
                    continue
                m = med.get(k) or {}
                if not m.get("mp4"):
                    continue
                if not os.path.exists(os.path.join(VIDEOS, m["mp4"])):
                    continue
                items.append({"key": k, "word": w["word"], "def": w["def"],
                              "phonetic": w["phonetic"], "star": w["star"],
                              "n": w["n"], "media": f"media/{m['mp4']}",
                              "dur": m.get("dur") or 0})
            items.sort(key=lambda x: x["n"])
            return self._send(200, {"scope": scope, "total": len(items),
                                    "items": items})
        if path == "/api/missing":
            return self._send(200, {"words": missing_words()})
        if path == "/api/capture/status":
            now = time.time()
            return self._send(200, {
                "running": _CAP["running"], "word": _CAP["word"],
                "remaining": max(0, round(_CAP["end"] - now)) if _CAP["running"] else 0,
                "seconds": _CAP["seconds"], "error": _CAP["error"],
                "mp4": _CAP["mp4"], "done": _CAP["done"]})
        if path == "/api/stats":
            return self._send(200, stats())
        if path == "/api/browse":
            return self._send(200, browse((qs.get("q") or [""])[0],
                                          (qs.get("filter") or ["all"])[0],
                                          int((qs.get("offset") or ["0"])[0]),
                                          int((qs.get("limit") or ["60"])[0])))
        if path == "/api/settings":
            return self._send(200, get_settings())
        if path.startswith("/media/"):
            return self.serve_media(os.path.basename(path))

        # static
        if path == "/":
            path = "/index.html"
        fp = os.path.join(WEB, path.lstrip("/"))
        if os.path.isfile(fp):
            ctype = mimetypes.guess_type(fp)[0] or "application/octet-stream"
            with open(fp, "rb") as fh:
                return self._send(200, fh.read(), ctype)
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            body = {}
        if u.path == "/api/review":
            try:
                card = review(body.get("key"), int(body.get("grade")))
            except Exception as e:
                return self._send(400, {"error": str(e)})
            return self._send(200, {"card": card, "counts": build_session_counts()})
        if u.path == "/api/settings":
            return self._send(200, put_settings(body))
        if u.path == "/api/capture":
            word = body.get("word")
            seconds = int(body.get("seconds") or 60)
            if word not in BY_KEY:
                return self._send(400, {"error": "未知单词"})
            with _CAP_LOCK:
                if _CAP["running"]:
                    return self._send(409, {"error": "正在录制中"})
                _CAP.update({"running": True, "word": word, "error": None,
                             "mp4": None, "done": 0, "seconds": seconds,
                             "end": time.time() + seconds})
            mode = body.get("mode") or "panel"
            advance = float(body.get("advance") or 0)
            threading.Thread(target=_capture_worker,
                             args=(word, seconds, mode, advance), daemon=True).start()
            return self._send(200, {"ok": True, "seconds": seconds})
        if u.path == "/api/reset":
            conn = db()
            conn.execute("DELETE FROM cards")
            conn.execute("DELETE FROM revlog")
            conn.commit()
            conn.close()
            return self._send(200, {"ok": True})
        if u.path == "/api/suspend":
            conn = db()
            key, val = body.get("key"), 1 if body.get("suspended") else 0
            conn.execute("UPDATE cards SET suspended=? WHERE key=?", (val, key))
            conn.commit()
            conn.close()
            return self._send(200, {"ok": True})
        return self._send(404, {"error": "not found"})

    def serve_media(self, name):
        fp = os.path.join(VIDEOS, name)
        if not os.path.isfile(fp):
            return self._send(404, {"error": "no media"})
        size = os.path.getsize(fp)
        rng = self.headers.get("Range")
        start, end = 0, size - 1
        code = 200
        if rng:
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m:
                if m.group(1):
                    start = int(m.group(1))
                if m.group(2):
                    end = int(m.group(2))
                code = 206
        length = end - start + 1
        self.send_response(code)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if code == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        with open(fp, "rb") as fh:
            fh.seek(start)
            left = length
            while left > 0:
                chunk = fh.read(min(262144, left))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except BrokenPipeError:
                    return
                left -= len(chunk)


def build_session_counts():
    now = time.time()
    ds = day_start(now)
    cards = all_cards()
    st = get_settings()
    introduced = sum(1 for c in cards.values() if (c["created"] or 0) >= ds)
    return {
        "due_total": sum(1 for c in cards.values() if c["state"] > 0 and c["due"] <= now
                         and not c["suspended"]),
        "introduced_today": introduced,
        "new_quota": max(0, int(st["new_per_day"]) - introduced),
        "new_available": len(BY_KEY) - len([k for k in cards if k in BY_KEY]),
        "reviews_today": conn_count_today(ds),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--data-dir", default=os.environ.get("CIGUANG_DATA", os.path.join(ROOT, "data")))
    ap.add_argument("--video-dir", default=os.environ.get("CIGUANG_VIDEOS", os.path.join(ROOT, "videos")))
    a = ap.parse_args()
    nwords, nclips = configure(a.data_dir, a.video_dir)
    init_db()
    print(f"词表 {nwords} 个 · 视频索引 {nclips} 个 · ffmpeg={FFMPEG}", flush=True)
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    print(f"考研英语单词视频记忆系统 running at http://127.0.0.1:{a.port}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
