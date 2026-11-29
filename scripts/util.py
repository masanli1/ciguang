"""共享的路径与 ffmpeg 探测。"""
import os
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

DATA = os.environ.get("CIGUANG_DATA", os.path.join(ROOT, "data"))
VIDEOS = os.environ.get("CIGUANG_VIDEOS", os.path.join(ROOT, "videos"))


def find_ffmpeg():
    cands = [os.environ.get("CIGUANG_FFMPEG"), shutil.which("ffmpeg"),
             "/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg",
             "/Applications/Downie 4.app/Contents/Resources/ffmpeg",
             "/Applications/Permute 4.app/Contents/MacOS/ffmpeg"]
    for c in cands:
        if c and os.path.exists(c):
            return c
    return "ffmpeg"


FFMPEG = find_ffmpeg()
