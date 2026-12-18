# -*- coding: utf-8 -*-
"""旁白合成。

引擎：
  edge   — edge-tts（默认，零配置、速度快，需要联网；Windows/Linux/macOS 通用）
  voxcpm — 本地 VoxCPM2 声音克隆（无需 API，需 torch + voxcpm + 20~30s 参考干声）
  auto   — 有 voxcpm 就用 voxcpm，否则 edge

约定：
  * 按「句」合成，句与句之间由 audio.py 插入停顿，天然得到句级时间轴；
  * 长段模式（--chunk）用于 VoxCPM，按 25~50s 语义段生成，时间轴交给 asr.py 校准。
"""
import asyncio
import os
import subprocess
import sys
import wave

from . import util

DEFAULT_VOICE = os.environ.get("BV_VOICE", "zh-CN-XiaoxiaoNeural")


# ---------------- edge-tts ----------------
def _edge_one(text, out_mp3, voice, rate, pitch, volume):
    import edge_tts

    async def _run():
        c = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch, volume=volume)
        await c.save(str(out_mp3))

    asyncio.run(_run())


# ---------------- voxcpm ----------------
def _voxcpm_one(text, out_wav, ref_wav, ref_text, cfg, timesteps, seed, model_name, device):
    """本地 VoxCPM 推理。

    两种接入方式（按顺序尝试）：
      1) 环境变量 VOXCPM_CMD 命令模板，占位符 {text} {out} {ref} {ref_text} {cfg} {steps} {seed}
      2) 直接 import voxcpm（需 pip install voxcpm + torch）
    """
    cmd_tpl = os.environ.get("VOXCPM_CMD", "").strip()
    if cmd_tpl:
        cmd = cmd_tpl.format(text=text, out=str(out_wav), ref=ref_wav or "",
                             ref_text=ref_text or "", cfg=cfg, steps=timesteps,
                             seed=seed, model=model_name or "")
        rc, so, se = util.run(cmd, quiet=True)
        if rc != 0 or not util.Path(out_wav).exists():
            raise RuntimeError("VOXCPM_CMD 执行失败：%s" % (se or so)[:500])
        return

    try:
        import numpy as np
        import soundfile as sf
        from voxcpm import VoxCPM  # type: ignore
    except Exception as e:
        raise RuntimeError(
            "未检测到可用的 VoxCPM：%s。请 pip install voxcpm torch，或设置环境变量 "
            "VOXCPM_CMD 指向你的推理命令模板。" % e)

    kwargs = dict(cfg_value=2.0, inference_timesteps=10)
    try:
        model = VoxCPM.from_pretrained(model_name or "openbmb/VoxCPM2", device=device)
    except TypeError:
        model = VoxCPM.from_pretrained(model_name or "openbmb/VoxCPM2")
    gen = getattr(model, "generate", None) or getattr(model, "tts", None)
    if gen is None:
        raise RuntimeError("VoxCPM 模型对象缺少 generate/tts 方法，请用 VOXCPM_CMD 指定命令。")

    # 不同版本签名不同，逐个尝试
    last_err = None
    for call in (
        lambda: gen(text=text, prompt_wav_path=ref_wav, prompt_text=ref_text,
                    cfg_value=cfg, inference_timesteps=timesteps),
        lambda: gen(text=text, ref_wav=ref_wav, ref_text=ref_text,
                    cfg_value=cfg, inference_timesteps=timesteps),
        lambda: gen(text, ref_wav, ref_text),
    ):
        try:
            wav = call()
            break
        except TypeError as e:
            last_err = e
            wav = None
    if wav is None:
        raise RuntimeError("VoxCPM 调用签名不匹配：%s；建议改用 VOXCPM_CMD。" % last_err)

    arr = wav[0] if isinstance(wav, tuple) else wav
    arr = __import__("numpy").asarray(arr, dtype="float32")
    sf.write(str(out_wav), arr, 16000)
    return


def _to_wav(src, dst, sr=44100, ch=2):
    ff = util.ffmpeg()
    cmd = [ff, "-y", "-i", str(src), "-ar", str(sr), "-ac", str(ch),
           "-c:a", "pcm_s16le", str(dst)]
    rc, so, se = util.run(cmd)
    if rc != 0:
        raise RuntimeError("转 wav 失败：%s" % se[:400])
    return dst


def synth_sentences(sentences, out_dir, engine="edge", voice=None, rate="+0%",
                    pitch="+0Hz", volume="+0%", ref_wav=None, ref_text=None,
                    cfg=2.0, timesteps=10, seed=1234, model_name=None, device="cpu",
                    prefix="s"):
    """sentences: [{text,pause}] → 返回 [{index,text,pause,file,duration}]"""
    d = util.ensure_dir(out_dir)
    voice = voice or DEFAULT_VOICE
    engine = (engine or "edge").lower()
    if engine == "auto":
        engine = "voxcpm" if os.environ.get("VOXCPM_CMD") or _has_voxcpm() else "edge"
    results = []
    for i, s in enumerate(sentences, 1):
        text = s["text"].strip()
        if not text:
            continue
        stem = "%s%03d" % (prefix, i)
        if engine == "voxcpm":
            wav = d / (stem + ".wav")
            _voxcpm_one(text, wav, ref_wav, ref_text, cfg, timesteps, seed, model_name, device)
        else:
            mp3 = d / (stem + ".mp3")
            wav = d / (stem + ".wav")
            _edge_one(text, mp3, voice, rate, pitch, volume)
            _to_wav(mp3, wav)
            try:
                util.Path(mp3).unlink()
            except Exception:
                pass
        results.append({"index": i, "text": text, "pause": s.get("pause", 0.3),
                        "file": str(wav), "duration": util.duration(wav)})
        util.log("TTS %d/%d %.1fs  %s" % (i, len(sentences), results[-1]["duration"], text[:24]))
    return results


def _has_voxcpm():
    try:
        import voxcpm  # noqa
        return True
    except Exception:
        return False
