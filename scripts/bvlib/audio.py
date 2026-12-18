# -*- coding: utf-8 -*-
"""音频后期：拼接（句间停顿）→ 压缩/响度 → 可选 BGM 与 ducking。"""
import math
import os
import shutil

from . import util


def _pad(src, dst, tail):
    """给音频尾部补静音（句间停顿）。"""
    ff = util.ffmpeg()
    cmd = [ff, "-y", "-i", str(src), "-af", "apad=pad_dur=%.3f" % max(0.0, float(tail)),
           "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(dst)]
    rc, so, se = util.run(cmd)
    if rc != 0:
        raise RuntimeError("补静音失败：%s" % se[:400])
    return dst


def build_narration(segments, out_wav, pad_dir=None, lead_in=0.35, tail_out=0.6):
    """segments: [{file,duration,pause,text}] → 拼接出 narration_raw.wav，并返回句级时间轴。

    句级时间轴来自真实音频时长，因此天然与声音对齐；asr.py 只做校准/细化。
    """
    d = util.ensure_dir(util.Path(out_wav).parent)
    pad_dir = util.ensure_dir(pad_dir or (d / "_pad"))
    ff = util.ffmpeg()

    padded, timeline = [], []
    t = float(lead_in or 0.0)
    for i, s in enumerate(segments):
        dur = s.get("duration") or util.duration(s["file"])
        pause = float(s.get("pause", 0.3))
        dst = pad_dir / ("p%03d.wav" % i)
        _pad(s["file"], dst, pause)
        padded.append(dst)
        timeline.append({"index": i, "text": s.get("text", ""),
                         "start": round(t, 3), "end": round(t + dur, 3),
                         "duration": round(dur, 3)})
        t += dur + pause
    total = t + float(tail_out or 0.0)

    # 开头静音
    pieces = []
    if lead_in > 0.01:
        lead = pad_dir / "lead.wav"
        util.run([ff, "-y", "-f", "lavfi", "-i",
                  "anullsrc=r=44100:cl=stereo", "-t", "%.3f" % lead_in,
                  "-c:a", "pcm_s16le", str(lead)], check=True)
        pieces.append(lead)
    pieces += padded
    if tail_out > 0.01:
        tl = pad_dir / "tail.wav"
        util.run([ff, "-y", "-f", "lavfi", "-i",
                  "anullsrc=r=44100:cl=stereo", "-t", "%.3f" % tail_out,
                  "-c:a", "pcm_s16le", str(tl)], check=True)
        pieces.append(tl)

    listfile = pad_dir / "concat.txt"
    lines = []
    for p in pieces:
        lines.append("file '%s'" % str(p).replace("'", "'\\''").replace("\\", "/"))
    util.write_text(listfile, "\n".join(lines))
    util.run([ff, "-y", "-f", "concat", "-safe", "0", "-i", str(listfile),
              "-af", "apad", "-t", "%.3f" % total,
              "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(out_wav)], check=True)
    return timeline, util.duration(out_wav)


def post_process(src, dst, denoise=False, loudnorm=True, hp=80,
                 comp_threshold=0.15, comp_ratio=2.5):
    ff = util.ffmpeg()
    parts = []
    if hp and hp > 0:
        parts.append("highpass=f=%d" % hp)
    if denoise:
        parts.append("afftdn=nf=-25")
    parts.append("acompressor=threshold=%.3f:ratio=%.2f:attack=20:release=250:makeup=1"
                 % (comp_threshold, comp_ratio))
    if loudnorm:
        parts.append("loudnorm=I=-16:TP=-1.5:LRA=11")
    cmd = [ff, "-y", "-i", str(src), "-af", ",".join(parts),
           "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(dst)]
    util.run(cmd, check=True)
    return dst, util.duration(dst)


def fetch_bgm(url, out_path):
    """用 yt-dlp 抓公开音频（注意版权：只用可商用/自有素材）。"""
    exe = shutil.which("yt-dlp")
    if not exe:
        raise RuntimeError("未找到 yt-dlp")
    out_tpl = str(out_path).replace("%", "%%")
    cmd = [exe, "-x", "--audio-format", "mp3", "--audio-quality", "0",
           "-o", out_tpl, "--no-playlist", url]
    rc, so, se = util.run(cmd)
    if rc != 0:
        raise RuntimeError("yt-dlp 下载失败：%s" % (se or "")[:500])
    return out_path if util.Path(out_path).exists() else None


def mix_bgm(voice, bgm, out, bgm_gain_db=-20, duck=True, threshold=0.05, ratio=6,
            attack=20, release=400, fade_out=2.0, total=None):
    """旁白为主、BGM 让位（ducking）。"""
    ff = util.ffmpeg()
    if not bgm or not util.Path(bgm).exists():
        shutil.copyfile(voice, out)
        return out
    vdur = util.duration(voice)
    total = total or vdur
    gain = float(bgm_gain_db)
    if duck:
        fc = (
            "[1:a]volume=%.1fdB,afade=t=out:st=%.2f:d=%.2f[b];"
            "[0:a]asplit=2[sc][mix];"
            "[sc][b]sidechaincompress=threshold=%.3f:ratio=%.2f:attack=%d:release=%d:makeup=1[bduck];"
            "[mix][bduck]amix=inputs=2:duration=first:dropout_transition=0,alimiter=limit=0.95[out]"
            % (gain, max(0.0, vdur - fade_out), fade_out, threshold, ratio, attack, release)
        )
    else:
        fc = ("[1:a]volume=%.1fdB,afade=t=out:st=%.2f:d=%.2f[b];"
              "[0:a][b]amix=inputs=2:duration=first:dropout_transition=0,"
              "alimiter=limit=0.95[out]"
              % (gain, max(0.0, vdur - fade_out), fade_out))
    cmd = [ff, "-y", "-i", str(voice), "-stream_loop", "-1", "-i", str(bgm),
           "-filter_complex", fc, "-map", "[out]",
           "-t", "%.3f" % total, "-ar", "44100", "-ac", "2",
           "-c:a", "pcm_s16le", str(out)]
    rc, so, se = util.run(cmd)
    if rc != 0:
        util.warn("BGM 混音失败，回退为纯旁白：%s" % se[:300])
        shutil.copyfile(voice, out)
    return out


def to_aac(src, out, bitrate="192k"):
    ff = util.ffmpeg()
    util.run([ff, "-y", "-i", str(src), "-c:a", "aac", "-b:a", bitrate, str(out)], check=True)
    return out
