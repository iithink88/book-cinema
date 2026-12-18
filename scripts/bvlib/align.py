# -*- coding: utf-8 -*-
"""字幕对齐：确认稿文字 × Whisper 时间轴 → SRT / ASS / timeline.json。

对齐思路（单调 DP）：
  把「ASR 文本」和「确认稿」都按有效字符累积归一化到 0~1，
  用动态规划找一条保序的最优匹配路径，使位置差之和最小。
  这样即使 Whisper 断句与确认稿不一致，也能稳定对齐到句子。
"""
import re

from . import util

PUNCT = re.compile(r"[\s，。！？；、：,.!?;:…—\-~\"'“”‘’()（）《》\[\]【】]")
MAX_LINE = 20          # 单行视觉宽度上限（中文约 10 字）
MIN_CUE = 0.9          # 单条字幕最短时长（秒）
MAX_CUE = 4.2          # 单条字幕最长时长（秒）


def _eff(s):
    return PUNCT.sub("", s or "")


def align(sentences, asr_segments):
    """sentences: [{text}]（确认稿句子）; asr_segments: [{start,end,text}]
    返回 [(sent_idx, [seg_idx...])]
    """
    A = [s for s in (asr_segments or []) if _eff(s.get("text"))]
    S = [s for s in sentences if _eff(s.get("text"))]
    if not A or not S:
        return []

    a_len = [len(_eff(s["text"])) for s in A]
    s_len = [len(_eff(s["text"])) for s in S]
    ta, ts = sum(a_len) or 1, sum(s_len) or 1
    pa, ps = [0.0], [0.0]
    for x in a_len:
        pa.append(pa[-1] + x / ta)
    for x in s_len:
        ps.append(ps[-1] + x / ts)

    m, n = len(A), len(S)
    INF = float("inf")
    dp = [[INF] * (n + 1) for _ in range(m + 1)]
    pre = [[None] * (n + 1) for _ in range(m + 1)]
    dp[0][0] = 0.0
    for i in range(m + 1):
        for j in range(n + 1):
            if i == 0 and j == 0:
                continue
            best, bp = INF, None
            if i > 0 and j > 0:
                c = abs(pa[i] - ps[j])
                if dp[i - 1][j - 1] + c < best:
                    best, bp = dp[i - 1][j - 1] + c, (i - 1, j - 1)
            if i > 0 and dp[i - 1][j] + 0.02 < best:
                best, bp = dp[i - 1][j] + 0.02, (i - 1, j)
            if j > 0 and dp[i][j - 1] + 0.02 < best:
                best, bp = dp[i][j - 1] + 0.02, (i, j - 1)
            dp[i][j], pre[i][j] = best, bp

    pairs = {}
    i, j = m, n
    while i > 0 or j > 0:
        bp = pre[i][j]
        if bp is None:
            break
        pi, pj = bp
        if pi < i and pj < j:
            pairs.setdefault(pj, []).append(pi)
        i, j = bp
    return sorted((j, v) for j, v in pairs.items())


def build_cues(sentences, timeline=None, asr=None, max_line=MAX_LINE,
               min_cue=MIN_CUE, max_cue=MAX_CUE):
    """输出 cues: [{start,end,text}]"""
    cues = []
    if asr and asr.get("segments"):
        mapping = align(sentences, asr["segments"])
        bounds = {}
        for j, seg_idxs in mapping:
            st = min(asr["segments"][k]["start"] for k in seg_idxs)
            en = max(asr["segments"][k]["end"] for k in seg_idxs)
            bounds[j] = (st, en)
        # 未命中的句子用邻居插值
        idxs = sorted(bounds)
        for j, s in enumerate(sentences):
            if j in bounds:
                st, en = bounds[j]
            else:
                prev = max([k for k in idxs if k < j], default=None)
                nxt = min([k for k in idxs if k > j], default=None)
                if prev is not None and nxt is not None:
                    st = bounds[prev][1]
                    en = bounds[nxt][0]
                elif prev is not None:
                    st = bounds[prev][1]
                    en = st + max(0.6, len(_eff(s["text"])) * 0.18)
                elif nxt is not None:
                    en = bounds[nxt][0]
                    st = max(0.0, en - max(0.6, len(_eff(s["text"])) * 0.18))
                else:
                    continue
            cues.append({"start": st, "end": max(st + 0.4, en), "text": s["text"]})
    elif timeline:
        for t in timeline:
            cues.append({"start": t["start"], "end": max(t["start"] + 0.4, t["end"]),
                         "text": t.get("text", "")})
    else:
        return []

    # 合并过短的相邻 cue
    merged = []
    for c in cues:
        if merged and (util.cjk_len(c["text"]) < 4 or c["end"] - c["start"] < min_cue) \
                and c["start"] - merged[-1]["start"] < max_cue:
            merged[-1]["end"] = c["end"]
            merged[-1]["text"] = merged[-1]["text"] + c["text"]
        else:
            merged.append(dict(c))

    # 长 cue 按视觉宽度切行（时长按字数比例分配）
    out = []
    for c in merged:
        text = c["text"].strip()
        if util.cjk_len(text) <= max_line or (c["end"] - c["start"]) <= min_cue:
            out.append(c)
            continue
        pieces, cur = [], ""
        for ch in text:
            cur += ch
            if util.cjk_len(cur) >= max_line * 0.75 and ch in "，,、；;。！？!? ":
                pieces.append(cur)
                cur = ""
        if cur:
            pieces.append(cur)
        if len(pieces) > 1 and sum(len(p) for p in pieces) < len(text) * 0.6:
            pieces = [text[i:i + max_line] for i in range(0, len(text), max_line)]
        weights = [max(1, util.cjk_len(p)) for p in pieces]
        total_w = sum(weights)
        span = c["end"] - c["start"]
        t0 = c["start"]
        for p, w in zip(pieces, weights):
            d = span * w / total_w
            out.append({"start": t0, "end": t0 + d, "text": p.strip()})
            t0 += d
    for c in out:
        c["start"] = round(max(0.0, c["start"] - 0.05), 3)
        c["end"] = round(c["end"] + 0.05, 3)
        c["text"] = c["text"].strip()
    out = [c for c in out if c["text"]]
    # 消除相邻重叠，保证任意时刻只显示一条
    for i in range(len(out) - 1):
        if out[i]["end"] > out[i + 1]["start"]:
            out[i]["end"] = max(out[i]["start"] + 0.15, out[i + 1]["start"] - 0.01)
    return out


def write_srt(cues, path):
    lines = []
    for i, c in enumerate(cues, 1):
        lines.append(str(i))
        lines.append("%s --> %s" % (util.srt_time(c["start"]), util.srt_time(c["end"])))
        lines.append(c["text"])
        lines.append("")
    return util.write_text(path, "\n".join(lines))


ASS_HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: BV,{font},{fs},&H00FFFFFF,&H000000FF,&H80000000,&H80000000,0,0,0,0,100,100,0,0,1,3,1,2,60,60,{mv},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def write_ass(cues, path, w=1920, h=1080, font="Microsoft YaHei", fs=58, margin_v=96):
    head = ASS_HEADER.format(w=w, h=h, font=font, fs=fs, mv=margin_v)
    lines = [head]
    for c in cues:
        txt = c["text"].replace("\n", "\\N").replace("{", "(").replace("}", ")")
        lines.append("Dialogue: 0,%s,%s,BV,,0,0,0,,%s" % (
            util.ass_time(c["start"]), util.ass_time(c["end"]), txt))
    return util.write_text(path, "\n".join(lines))
