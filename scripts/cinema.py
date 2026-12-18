# -*- coding: utf-8 -*-
"""书单放映室 CLI：书名 → 电影感 3:4 竖屏书单视频（全自动出片）。

阶段：
  init → (Agent 写 script.json：文案/英文/配图提示词 + 生图) → build → qc

build 内部串跑（纯确定性）：
  文案 → edge-tts 逐句配音+精确时间轴 → 双语字幕 → ffmpeg 片头快闪+正片缓推 → 合成 MP4
"""
import argparse
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from bvlib import util, tts, audio, align  # noqa: E402
import render  # noqa: E402

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

DEFAULT_W, DEFAULT_H, DEFAULT_FPS = 1080, 1440, 30
SRC_LOGO = "AI 书单放映室"


# ---------------- 工程 ----------------
def pfile(p):
    return util.Path(p) / "script.json"


def load(p):
    data = util.read_json(pfile(p))
    if not data:
        util.die("工程不存在：%s（先运行 init）" % p)
    data["_dir"] = str(util.Path(p).resolve())
    return data


def save(p, data):
    d = dict(data)
    d.pop("_dir", None)
    return util.write_json(pfile(p), d)


def cmd_init(a):
    d = util.ensure_dir(a.out)
    (d / "assets").mkdir(exist_ok=True)
    (d / "assets" / "flash").mkdir(exist_ok=True)
    (d / "assets" / "body").mkdir(exist_ok=True)
    (d / "build").mkdir(exist_ok=True)
    pf = pfile(d)
    if pf.exists() and not a.force:
        util.die("script.json 已存在，加 --force 覆盖")
    style = {
        "width": a.width or DEFAULT_W, "height": a.height or DEFAULT_H,
        "fps": a.fps, "flash_count": a.flash, "flash_sec": a.flash_sec,
        "cover_sec": a.cover_sec, "black_sec": a.black_sec,
        "zoom": 0.075, "transition": 0.35,
    }
    data = {
        "book": {"title": a.book, "author": a.author or "", "meta": a.meta or ""},
        "style": style,
        "voice": {"engine": "edge", "voice": a.voice, "rate": a.rate,
                  "pitch": "+0Hz", "volume": "+0%"},
        "audio": {"bgm": a.bgm or "", "bgm_gain_db": -22.0, "duck": True},
        "cover_image": "assets/cover.png",
        "flash_images": [],
        "lines": [],
        # 文案创作提示（文章方法）：犀利观点 + 2分钟以内 + 第二/三人称
        "_brief": {
            "max_chars": 780,
            "style": "犀利但不刻薄、深刻不说教、短句有节奏有画面感，挖一个让人意外的独特观点",
            "person": "第二或第三人称，不用第一人称",
            "line_fields": "每行一句：{cn, en, image_prompt, pause}",
        },
    }
    save(d, data)
    print(json.dumps({"project": str(d), "script": str(pf), "next":
                      "Agent 写 script.json（lines: cn/en/image_prompt），用 ImageGen 生成 cover/flash/body 图片后运行 build"},
                     ensure_ascii=False))
    return data


# ---------------- 字幕 ----------------
ASS_TPL = """[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: CN,Microsoft YaHei,{cn_fs},&H00FFFFFF,&H000000FF,&H80000000,&H90000000,1,0,0,0,100,100,0,0,1,2,1,2,64,64,{cn_mv},1
Style: EN,Arial,{en_fs},&H00E8E8E8,&H000000FF,&H80000000,&H90000000,0,0,0,0,100,100,0,0,1,1,0,2,64,64,{en_mv},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _esc(t):
    return (t or "").replace("\\", "\\\\").replace("{", "(").replace("}", ")")\
            .replace("\n", "\\N")


def _wrap_cn(text, width=16):
    """中文按视觉宽度软换行（ASS 用 \\N），在标点处优先生效。"""
    text = (text or "").strip()
    if util.cjk_len(text) <= width:
        return text
    parts, cur = [], ""
    for ch in text:
        cur += ch
        if util.cjk_len(cur) >= width and ch in "，。！？；、：,.!?;: ":
            parts.append(cur.strip())
            cur = ""
    if cur:
        parts.append(cur.strip())
    # 兜底：整段硬切
    if len(parts) == 1 and util.cjk_len(parts[0]) > width + 6:
        parts = [text[i:i + width] for i in range(0, len(text), width)]
    return "\\N".join(p for p in parts if p)


def build_bilingual_ass(timeline, valid_lines, w, h, out):
    """中文字幕在上、英文在下；一句一条，时间来自真实配音，中英严格一一对应。

    timeline[i] 与 valid_lines[i] 一一对应（都是逐句 TTS 的有效句）。
    """
    cn_fs = int(h * 0.036)
    en_fs = int(h * 0.022)
    cn_mv = int(h * 0.115)
    en_mv = int(h * 0.062)
    head = ASS_TPL.format(w=w, h=h, cn_fs=cn_fs, en_fs=en_fs, cn_mv=cn_mv, en_mv=en_mv)
    rows = [head]
    n = len(valid_lines)
    for i, t in enumerate(timeline):
        # 先转义再插入 \N（否则 \N 会被当成字面反斜杠转义掉）
        cn_raw = _esc(t.get("text", "").strip())
        cn = _wrap_cn(cn_raw)
        en = _esc(valid_lines[i].get("en", "")) if i < n else ""
        st = util.ass_time(t["start"])
        en_t = util.ass_time(t["end"])
        if cn:
            rows.append("Dialogue: 0,%s,%s,CN,,0,0,0,,%s" % (st, en_t, cn))
        if en:
            rows.append("Dialogue: 0,%s,%s,EN,,0,0,0,,%s" % (st, en_t, en))
    util.write_text(out, "\n".join(rows))
    return out


# ---------------- build 主流程 ----------------
def cmd_build(a):
    proj = load(a.project)
    d = util.Path(proj["_dir"])
    st = proj["style"]
    w, h, fps = int(st.get("width", DEFAULT_W)), int(st.get("height", DEFAULT_H)), int(st.get("fps", DEFAULT_FPS))
    lines = proj.get("lines") or []
    if not lines:
        util.die("script.json 的 lines 为空，先写文案")

    # 1. 文案 → 逐句 TTS（edge-tts，精确时长）
    sents = [{"text": l["cn"], "pause": float(l.get("pause", 0.32))} for l in lines if l.get("cn")]
    v = proj.get("voice", {})
    util.log("配音 %d 句（voice=%s）" % (len(sents), v.get("voice")))
    segs = tts.synth_sentences(
        sents, d / "build" / "_tts", engine=v.get("engine", "edge"),
        voice=a.voice or v.get("voice"), rate=v.get("rate", "+0%"),
        pitch=v.get("pitch", "+0Hz"), volume=v.get("volume", "+0%"),
    )
    if len(segs) != len(lines):
        util.warn("有效句子 %d / 行 %d，按有效句子对齐图片" % (len(segs), len(lines)))

    # 2. 计算片头总长，让旁白从片头结束后才进入（音画不错位）
    intro_sec = (float(st.get("cover_sec", 1.2)) if cover_exists(d) else 0.0)
    intro_sec += len(_ordered_images(d / "assets" / "flash") or _ordered_images(d / "assets" / "body")) * float(st.get("flash_sec", 0.14))
    intro_sec += float(st.get("black_sec", 0.45))
    intro_sec = round(intro_sec, 3)
    util.log("片头 %.2fs，旁白从片头后进入" % intro_sec)

    # 拼接旁白（句间停顿）+ 片头静音 lead_in + 后期 → 精确句级时间轴
    raw = d / "build" / "narration_raw.wav"
    timeline, dur = audio.build_narration(segs, raw, pad_dir=d / "build" / "_pad",
                                          lead_in=intro_sec)
    voice_wav = d / "build" / "voice.wav"
    audio.post_process(raw, voice_wav, denoise=False)
    dur = util.duration(voice_wav)
    util.log("含片头总时长 %.2fs" % dur)

    # 3. 双语字幕（时间来自真实配音，逐句一一对应，中英不错位）
    valid_lines = [l for l in lines if l.get("cn")]     # 与 segs/timeline 一一对应
    ass = d / "build" / "subs.ass"
    build_bilingual_ass(timeline, valid_lines, w, h, ass)
    # SRT 也按 timeline 逐句生成（中文）
    cues = [{"start": t["start"], "end": t["end"], "text": t["text"]} for t in timeline]
    align.write_srt(cues, d / "build" / "subs.srt")
    util.log("双语字幕 %d 条（逐句对齐）" % len(timeline))

    # 4. BGM（可选，ducking）
    mix = voice_wav
    bgm = a.bgm or proj.get("audio", {}).get("bgm", "")
    if bgm and util.Path(bgm).exists():
        mix = d / "build" / "mix.wav"
        audio.mix_bgm(voice_wav, bgm, mix,
                      bgm_gain_db=float(proj["audio"].get("bgm_gain_db", -22)),
                      duck=bool(proj["audio"].get("duck", True)), total=dur)

    # 5. 画面：片头封面 + 快闪 + 黑场 + 正片缓推
    ff = render._ff()
    seg_dir = d / "build" / "_segs"
    seg_dir.mkdir(parents=True, exist_ok=True)
    segments = []

    # 5a. 封面段
    cover_img = d / proj.get("cover_image", "assets/cover.png")
    if not cover_img.exists():
        cover_img = d / "assets" / "cover.png"
    cover_fallback = _any_image(d / "assets" / "flash") or _any_image(d / "assets" / "body")
    if not cover_img.exists() and cover_fallback:
        cover_img = cover_fallback
    cover_sec = float(st.get("cover_sec", 1.2))
    if cover_img.exists():
        p = seg_dir / "000_cover.mp4"
        render.seg_cover(ff, cover_img, p, w, h, fps, cover_sec)
        segments.append(p)
        util.log("封面段 %.1fs" % cover_sec)

    # 5b. 快闪片头（32 张原创书封视觉卡片，每张 0.1-0.2s）
    flash_sec = float(st.get("flash_sec", 0.14))
    flash_imgs = _ordered_images(d / "assets" / "flash")
    if not flash_imgs:
        flash_imgs = _ordered_images(d / "assets" / "body")
    for i, img in enumerate(flash_imgs):
        p = seg_dir / ("f%03d.mp4" % i)
        render.seg_flash(ff, img, p, w, h, fps, flash_sec)
        segments.append(p)
    if flash_imgs:
        util.log("快闪 %d 张 × %.2fs" % (len(flash_imgs), flash_sec))

    # 5c. 黑场
    black_sec = float(st.get("black_sec", 0.45))
    if black_sec > 0:
        p = seg_dir / "zz_black.mp4"
        render.seg_black(ff, p, w, h, fps, black_sec)
        segments.append(p)

    # 5d. 正片：句子对应配图，缓推；时长严格按时间轴
    body_imgs = _ordered_images(d / "assets" / "body")
    pans = ["", "", "left", "", "right", ""]
    for i, seg in enumerate(segs):
        img = None
        if i < len(lines):
            rel = lines[i].get("image", "")
            cand = d / rel if rel else None
            if cand and util.Path(cand).exists():
                img = cand
        if img is None and body_imgs:
            img = body_imgs[i % len(body_imgs)]
        if img is None and cover_img.exists():
            img = cover_img
        # 正片画面段严格按时间轴切分：从本句 start 到下句 start，末句到音频尾
        t0 = float(timeline[i]["start"])
        t1 = float(timeline[i + 1]["start"]) if i + 1 < len(timeline) else dur
        sdur = max(1.0, t1 - t0)
        p = seg_dir / ("b%03d.mp4" % i)
        render.seg_body(ff, img, p, w, h, fps, sdur,
                        zoom=float(st.get("zoom", 0.075)),
                        pan=pans[i % len(pans)])
        segments.append(p)
    if not segments:
        util.die("没有任何可用图片素材（cover/flash/body 均为空）")

    # 6. 拼接画面 + 烧字幕 + 混音
    video = d / "build" / "video_nosub.mp4"
    render.concat_segments(ff, segments, video)
    # 画面总长可能与音频不同，以音频为准做首尾对齐
    final = util.Path(a.out) if a.out else (d / "final.mp4")
    render.mux_bilingual(ff, video, mix, ass, final,
                         crf=int(a.crf), abit="192k")
    info = render.probe(final)
    result = {"final": str(final), "duration": round(util.duration(final), 2),
              "project": str(d), "lines": len(segs), "flash": len(flash_imgs),
              "probe": info}
    util.write_json(d / "build" / "result.json", result)
    print(json.dumps(result, ensure_ascii=False))
    return result


def cmd_qc(a):
    proj = load(a.project)
    d = util.Path(proj["_dir"])
    final = util.Path(a.video) if a.video else (d / "final.mp4")
    if not final.exists():
        util.die("成片不存在：%s" % final)
    info = render.probe(final)
    w, h = a.width or DEFAULT_W, a.height or DEFAULT_H
    checks = []
    v = info.get("video_stream") or {}
    checks.append(("尺寸", "%sx%s" % (v.get("width"), v.get("height")),
                   v.get("width") == w and v.get("height") == h))
    dur = float((info.get("format") or {}).get("duration", 0))
    checks.append(("时长<=120s", "%.1fs" % dur, 0 < dur <= 120))
    checks.append(("有音轨", info.get("audio_codec") or "none", bool(info.get("has_audio"))))
    checks.append(("可播放/有帧", v.get("nb_frames") or v.get("r_frame_rate"),
                   bool(v.get("nb_frames") or v.get("r_frame_rate"))))
    rows = [{"项目": n, "值": str(val), "通过": bool(ok)} for n, val, ok in checks]
    report = {"video": str(final), "checks": rows, "all_pass": all(r["通过"] for r in rows)}
    util.write_json(d / "build" / "qc.json", report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return report


def cmd_check(a):
    deps = {"ffmpeg": bool(shutil.which("ffmpeg")), "ffprobe": bool(shutil.which("ffprobe"))}
    try:
        import edge_tts  # noqa
        deps["edge_tts"] = True
    except Exception:
        deps["edge_tts"] = False
    try:
        from bvlib import util as _u, tts as _t, audio as _au, align as _al  # noqa
        deps["bvlib"] = True
    except Exception:
        deps["bvlib"] = False
    for k, val in deps.items():
        print("%-12s %s" % (k, "OK" if val else "MISSING"))


# ---------------- opening 片头介绍 ----------------
BOOK_EN = {
    "西游记": "Journey to the West", "三国演义": "Romance of the Three Kingdoms",
    "水浒传": "Water Margin", "红楼梦": "Dream of the Red Chamber",
    "被讨厌的勇气": "The Courage to Be Disliked", "原子习惯": "Atomic Habits",
}


def cmd_opening(a):
    """在成片最前面前置一段介绍（封面缓推 + 配音 + 双语字幕），原片自动备份。"""
    proj = load(a.project)
    d = util.Path(proj["_dir"])
    st = proj["style"]
    w, h, fps = int(st.get("width", DEFAULT_W)), int(st.get("height", DEFAULT_H)), int(st.get("fps", DEFAULT_FPS))
    final = util.Path(a.video) if a.video else (d / "final.mp4")
    if not final.exists():
        util.die("成片不存在：%s（先 run build / --video 指定）" % final)

    book = proj.get("book", {}).get("title", "这本书")
    cn = a.text or ("今天介绍的是《%s》" % book)
    en = a.en or ("Today, let's talk about %s." % BOOK_EN.get(book, book))
    v = proj.get("voice", {})
    voice_id = a.voice or v.get("voice") or "zh-CN-YunyangNeural"

    # 1. 单句配音
    util.log("介绍文案：%s / %s" % (cn, en))
    segs = tts.synth_sentences(
        [{"text": cn, "pause": 0.25}], d / "build" / "_open_tts",
        engine="edge", voice=voice_id, rate=v.get("rate", "+0%"),
        pitch=v.get("pitch", "+0Hz"), volume=v.get("volume", "+0%"))
    raw = d / "build" / "open_raw.wav"
    timeline, _ = audio.build_narration(segs, raw,
                                        pad_dir=d / "build" / "_open_pad",
                                        lead_in=0.3, tail_out=0.55)
    voice = d / "build" / "open_voice.wav"
    audio.post_process(raw, voice)
    dur = util.duration(voice)

    # 2. 双语字幕（逐句对齐，复用到 build 的同一函数）
    ass = d / "build" / "open.ass"
    build_bilingual_ass(timeline, [{"en": en}], w, h, ass)

    # 3. 封面缓推画面（时长 = 配音时长）
    ff = render._ff()
    cover = d / "assets" / "cover.png"
    if not cover.exists():
        cover = _any_image(d / "assets" / "flash") or _any_image(d / "assets" / "body")
    if not cover:
        util.die("找不到封面图，无法生成介绍画面")
    vseg = d / "build" / "open_video.mp4"
    render.seg_cover(ff, cover, vseg, w, h, fps, max(2.0, dur), zoom=0.06)

    # 4. 合成带音频的介绍片段
    open_mp4 = d / "build" / "opening.mp4"
    render.mux_bilingual(ff, vseg, voice, ass, open_mp4)

    # 5. 拼接到成片前面；原片备份一次
    backup = d / "final_noopening.mp4"
    if not backup.exists():
        shutil.copyfile(final, backup)
        util.log("已备份原片：%s" % backup)
    newfinal = d / "build" / "final_with_opening.mp4"
    render.concat_segments(ff, [open_mp4, backup], newfinal)
    shutil.copyfile(newfinal, final)

    info = render.probe(final)
    result = {"final": str(final), "duration": round(util.duration(final), 2),
              "intro_text": cn, "intro_en": en, "intro_sec": round(dur, 2),
              "backup": str(backup), "has_audio": info.get("has_audio"),
              "width": (info.get("video_stream") or {}).get("width"),
              "height": (info.get("video_stream") or {}).get("height")}
    util.write_json(d / "build" / "opening_result.json", result)
    print(json.dumps(result, ensure_ascii=False))
    return result


# ---------------- tools ----------------
def _ordered_images(folder):
    if not folder.exists():
        return []
    exts = (".png", ".jpg", ".jpeg", ".webp")
    return sorted([p for p in folder.iterdir() if p.suffix.lower() in exts],
                  key=lambda p: p.name)


def _any_image(folder):
    imgs = _ordered_images(folder)
    return imgs[0] if imgs else None


def cover_exists(d):
    p = d / "assets" / "cover.png"
    return p.exists() or bool(_any_image(d / "assets" / "flash"))


# ---------------- CLI ----------------
def main():
    ap = argparse.ArgumentParser(prog="cinema.py", description="书名 → 电影感书单视频")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init", help="新建工程")
    p.add_argument("--book", required=True)
    p.add_argument("--author", default="")
    p.add_argument("--meta", default="")
    p.add_argument("--out", required=True)
    p.add_argument("--width", type=int, default=DEFAULT_W)
    p.add_argument("--height", type=int, default=DEFAULT_H)
    p.add_argument("--fps", type=int, default=DEFAULT_FPS)
    p.add_argument("--voice", default="zh-CN-XiaoxiaoNeural")
    p.add_argument("--rate", default="+0%")
    p.add_argument("--flash", type=int, default=32, help="片头快闪卡片数")
    p.add_argument("--flash-sec", type=float, default=0.14)
    p.add_argument("--cover-sec", type=float, default=1.2)
    p.add_argument("--black-sec", type=float, default=0.45)
    p.add_argument("--bgm", default="")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("build", help="配音→字幕→渲染→合成 MP4")
    p.add_argument("--project", required=True)
    p.add_argument("--voice", default=None)
    p.add_argument("--bgm", default=None)
    p.add_argument("--out", default=None)
    p.add_argument("--crf", type=int, default=20)
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("qc", help="成片质检")
    p.add_argument("--project", required=True)
    p.add_argument("--video", default=None)
    p.add_argument("--width", type=int, default=DEFAULT_W)
    p.add_argument("--height", type=int, default=DEFAULT_H)
    p.set_defaults(func=cmd_qc)

    p = sub.add_parser("opening", help="前置一段介绍到成片开头（原片自动备份）")
    p.add_argument("--project", required=True)
    p.add_argument("--text", default=None, help="中文介绍词，默认'今天介绍的是《书名》'")
    p.add_argument("--en", default=None, help="英文介绍词")
    p.add_argument("--voice", default=None)
    p.add_argument("--video", default=None, help="指定成片，默认工程内 final.mp4")
    p.set_defaults(func=cmd_opening)

    p = sub.add_parser("check", help="依赖自检")
    p.set_defaults(func=cmd_check)

    a = ap.parse_args()
    a.func(a)


if __name__ == "__main__":
    main()
