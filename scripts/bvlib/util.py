# -*- coding: utf-8 -*-
"""book-video 通用工具：编码、命令执行、路径、依赖探测、时间格式。"""
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

SKILL_ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = SKILL_ROOT / "templates"
SCRIPTS = SKILL_ROOT / "scripts"


def log(msg):
    print("[bv] %s" % msg, flush=True)


def warn(msg):
    print("[bv][warn] %s" % msg, flush=True)


def die(msg, code=1):
    print("[bv][error] %s" % msg, flush=True)
    sys.exit(code)


def run(cmd, check=False, cwd=None, quiet=True):
    """执行命令；返回 (rc, stdout, stderr)。文本统一 utf-8，避免 GBK 崩溃。"""
    if isinstance(cmd, str):
        cmd = cmd
        shell = True
    else:
        shell = False
    p = subprocess.run(
        cmd, shell=shell, cwd=cwd,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    if check and p.returncode != 0:
        die("命令失败(%d): %s\n%s" % (p.returncode, cmd, (p.stderr or "")[:2000]))
    if not quiet:
        log("rc=%d %s" % (p.returncode, cmd))
    return p.returncode, (p.stdout or ""), (p.stderr or "")


def ffmpeg(exe=None):
    return exe or shutil.which("ffmpeg") or die("未找到 ffmpeg，请先安装并加入 PATH")


def ffprobe(exe=None):
    return exe or shutil.which("ffprobe") or die("未找到 ffprobe")


def duration(path, probe=None):
    probe = probe or ffprobe()
    cmd = [probe, "-v", "error", "-show_entries", "format=duration",
           "-of", "default=nw=1:nk=1", str(path)]
    rc, out, err = run(cmd)
    try:
        return float(out.strip().splitlines()[0])
    except Exception:
        return 0.0


def ensure_dir(p):
    p = Path(p)
    p.mkdir(parents=True, exist_ok=True)
    return p


def slugify(text, default="book"):
    s = unicodedata.normalize("NFKD", str(text or "")).strip()
    s = re.sub(r"[^\w\u4e00-\u9fff-]+", "-", s)
    s = re.sub(r"-+", "-", s).strip("-")
    return s or default


def read_json(p, default=None):
    p = Path(p)
    if not p.exists():
        return default
    return json.loads(p.read_text(encoding="utf-8"))


def write_json(p, data):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def read_text(p, default=""):
    p = Path(p)
    if not p.exists():
        return default
    return p.read_text(encoding="utf-8-sig")


def write_text(p, s):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(s, encoding="utf-8")
    return p


def srt_time(t):
    if t < 0:
        t = 0.0
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = int(t % 60)
    ms = int(round((t - int(t)) * 1000))
    if ms == 1000:
        s += 1
        ms = 0
    return "%02d:%02d:%02d,%03d" % (h, m, s, ms)


def ass_time(t):
    if t < 0:
        t = 0.0
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t % 60
    return "%d:%02d:%05.2f" % (h, m, s)


# ---------- 文本切句 ----------
SENT_END = "。！？!?；;\n"
PAUSE_BY_END = {
    "\n": 0.55,
    "。": 0.34, "！": 0.34, "！": 0.34, "？": 0.34, "？": 0.34,
    "!": 0.34, "?": 0.34,
    "；": 0.24, ";": 0.24,
}


def split_sentences(text, max_len=60):
    """按标点切句；超长句按逗号二次切分。返回 [{text, pause}]。"""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    raw, buf = [], ""
    for ch in text:
        buf += ch
        if ch in SENT_END:
            raw.append(buf)
            buf = ""
    if buf.strip():
        raw.append(buf)

    out = []
    for s in raw:
        end_ch = s.rstrip()[-1:] if s.strip() else "\n"
        # pause 取句尾标点；换行结尾（段落）用更大停顿
        if s.endswith("\n") or "\n" in s.rstrip()[-2:]:
            pause = PAUSE_BY_END["\n"]
        else:
            pause = PAUSE_BY_END.get(end_ch, 0.30)
        s2 = s.strip()
        if not s2:
            continue
        if len(s2) > max_len:
            parts, cur = [], ""
            for ch in s2:
                cur += ch
                if ch in "，,、":
                    if len(cur) >= max_len * 0.6:
                        parts.append(cur)
                        cur = ""
            if cur:
                parts.append(cur)
            for i, pp in enumerate(parts):
                out.append({"text": pp.strip(), "pause": 0.14 if i < len(parts) - 1 else pause})
        else:
            out.append({"text": s2, "pause": pause})
    return out


def cjk_len(s):
    """视觉长度：中文/全角算 2，其他算 1。"""
    n = 0
    for ch in s:
        n += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return n


# ---------- 依赖探测 ----------
def probe_deps():
    deps = {}

    def has(cmd):
        return shutil.which(cmd) is not None

    deps["ffmpeg"] = has("ffmpeg")
    deps["ffprobe"] = has("ffprobe")
    deps["yt-dlp"] = has("yt-dlp")

    def mod(name):
        try:
            __import__(name)
            return True
        except Exception:
            return False

    deps["edge_tts"] = mod("edge_tts")
    deps["faster_whisper"] = mod("faster_whisper")
    deps["playwright"] = mod("playwright")
    deps["voxcpm"] = mod("voxcpm")
    deps["torch"] = mod("torch")

    # 浏览器：Playwright chromium / 系统 Chrome / Edge
    browser = None
    if deps["playwright"]:
        try:
            from playwright.sync_api import sync_playwright  # noqa
            browser = "playwright"
        except Exception:
            browser = None
    chrome = Path(os.environ.get("PROGRAMFILES", "C:/Program Files")) / "Google/Chrome/Application/chrome.exe"
    edge = Path(os.environ.get("PROGRAMFILES(X86)", "C:/Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe"
    if chrome.exists():
        deps["chrome_path"] = str(chrome)
    if edge.exists():
        deps["edge_path"] = str(edge)
    deps["browser"] = bool(browser or chrome.exists() or edge.exists())
    deps["weread_key"] = bool(os.environ.get("WEREAD_API_KEY"))
    return deps
