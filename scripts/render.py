# -*- coding: utf-8 -*-
"""纯 ffmpeg 画面渲染：封面快闪片头 + 缓推正片 + 双语字幕烧录。

不依赖 Chrome / Playwright（沙箱内无头渲染易失败），全部走 ffmpeg。
"""
import math
import os
import shutil

from bvlib import util


def _ff():
    return util.ffmpeg()


def _vf_scale_crop(w, h):
    return ("scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d,setsar=1"
            % (w, h, w, h))


def seg_cover(ff, img, out, w, h, fps, dur, zoom=0.05):
    """封面段：缓慢放大 + 淡入淡出。"""
    frames = max(2, int(round(dur * fps)))
    zstep = zoom / frames * 1.6
    vf = (
        "scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d,"
        "zoompan=z='min(1+%.6f*on,%.3f)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
        ":d=1:s=%dx%d:fps=%d,setsar=1,"
        "fade=t=in:st=0:d=0.5,fade=t=out:st=%.3f:d=0.4"
        % (w * 2, h * 2, w, h, zstep, 1 + zoom, w, h, fps, max(0.05, dur - 0.4))
    )
    cmd = [ff, "-y", "-framerate", str(fps), "-loop", "1", "-t", "%.3f" % dur,
           "-i", str(img), "-vf", vf, "-r", str(fps), "-c:v", "libx264",
           "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", str(out)]
    util.run(cmd, check=True)
    return out


def seg_flash(ff, img, out, w, h, fps, dur):
    """快闪封面卡：静态裁剪，硬切（制造预告片节奏）。"""
    vf = _vf_scale_crop(w, h)
    cmd = [ff, "-y", "-framerate", str(fps), "-loop", "1", "-t", "%.3f" % dur,
           "-i", str(img), "-vf", vf, "-r", str(fps), "-c:v", "libx264",
           "-preset", "ultrafast", "-crf", "22", "-pix_fmt", "yuv420p", str(out)]
    util.run(cmd, check=True)
    return out


def seg_black(ff, out, w, h, fps, dur):
    cmd = [ff, "-y", "-f", "lavfi",
           "-i", "color=c=black:s=%dx%d:r=%d:d=%.3f" % (w, h, fps, dur),
           "-c:v", "libx264", "-preset", "ultrafast", "-crf", "24",
           "-pix_fmt", "yuv420p", str(out)]
    util.run(cmd, check=True)
    return out


def seg_body(ff, img, out, w, h, fps, dur, zoom=0.09, pan=""):
    """正片：Ken Burns 缓推，可选左右摇移。"""
    frames = max(2, int(round(dur * fps)))
    zstep = zoom / frames * 1.6
    xexpr = "iw/2-(iw/zoom/2)"
    yexpr = "ih/2-(ih/zoom/2)"
    if pan == "left":
        xexpr = "min(iw-iw/zoom,max(0,(iw-iw/zoom)*(1-on/%d)))" % frames
    elif pan == "right":
        xexpr = "min(iw-iw/zoom,max(0,(iw-iw/zoom)*on/%d))" % frames
    vf = (
        "scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d,"
        "zoompan=z='min(1+%.6f*on,%.3f)':x='%s':y='%s'"
        ":d=1:s=%dx%d:fps=%d,setsar=1,"
        "fade=t=in:st=0:d=0.35,fade=t=out:st=%.3f:d=0.35"
        % (w * 2, h * 2, w, h, zstep, 1 + zoom, xexpr, yexpr, w, h, fps,
           max(0.05, dur - 0.35))
    )
    cmd = [ff, "-y", "-framerate", str(fps), "-loop", "1", "-t", "%.3f" % dur,
           "-i", str(img), "-vf", vf, "-r", str(fps), "-c:v", "libx264",
           "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", str(out)]
    util.run(cmd, check=True)
    return out


def concat_segments(ff, segs, out):
    """拼接所有片段（视频流），输出无音轨视频。"""
    listfile = out.parent / "_concat.txt"
    util.write_text(listfile, "\n".join("file '%s'" % str(p).replace("\\", "/") for p in segs))
    cmd = [ff, "-y", "-f", "concat", "-safe", "0", "-i", str(listfile),
           "-c", "copy", str(out)]
    util.run(cmd, check=True)
    return out


def mux_bilingual(ff, video, audio, ass_file, out, crf=20, abit="192k"):
    """烧录双语字幕 + 混入旁白 → 最终 MP4。"""
    cmd = [ff, "-y", "-i", str(video), "-i", str(audio)]
    if ass_file and util.Path(ass_file).exists():
        sub = str(ass_file).replace("\\", "/").replace(":", "\\:")
        cmd += ["-vf", "subtitles='%s'" % sub]
    cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", str(crf),
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", abit,
            "-shortest", "-movflags", "+faststart", str(out)]
    rc, so, se = util.run(cmd)
    if rc != 0:
        raise RuntimeError("合成失败：%s" % (se or "")[:800])
    return out


def probe(path):
    """读取视频规格，用于质检。"""
    ffprobe = shutil.which("ffprobe") or "ffprobe"
    import json as _json
    cmd = [ffprobe, "-v", "error",
           "-show_entries", "stream=index,codec_type,width,height,codec_name,r_frame_rate,nb_frames",
           "-show_entries", "format=duration,size,format_name",
           "-of", "json", str(path)]
    rc, so, se = util.run(cmd)
    try:
        info = _json.loads(so)
        # 兼容：把视频流提到 streams[0]，并给出 has_audio
        streams = info.get("streams") or []
        vids = [s for s in streams if s.get("codec_type") == "video"]
        auds = [s for s in streams if s.get("codec_type") == "audio"]
        info["video_stream"] = vids[0] if vids else {}
        info["has_audio"] = bool(auds)
        info["audio_codec"] = auds[0].get("codec_name") if auds else None
        return info
    except Exception:
        return {"raw": so, "stderr": se, "has_audio": False, "video_stream": {}}
