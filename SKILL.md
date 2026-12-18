---
name: book-cinema
description: 书单放映室——输入一个书名，自动产出一条电影感 3:4 竖屏书单 MP4 视频（犀利观点文案 + 原创书封快闪片头 + 情绪配图缓推 + edge-tts 配音 + 中英双语字幕）。当用户要"书单视频""拆书视频""推荐一本书做成视频""给某本书做预告片"或输入书名要求出片时使用。全自动一次出片，中间不停顿。
version: 1.0.0
agent_created: true
---

# 书单放映室 · book-cinema

输入一个书名 → 自动出一条电影感书单视频（MP4）。参照公众号《书单放映室》方法论，配音/字幕链复用已验证的实现（随技能自带），渲染为纯 ffmpeg（稳定、无需 Chrome 无头）。

## 成片规格（固定）

| 项 | 值 |
|---|---|
| 画布 | 1080×1440，3:4 竖屏，30fps |
| 时长 | 文案决定，一般 60–110 秒，硬上限 120 秒 |
| 片头 | 原创书籍封面 1.2s → 快闪卡片（每张 0.14s）→ 黑场 0.45s，营造电影预告节奏 |
| 正片 | 文案逐句对应情绪配图，Ken Burns 缓推 + 轻微摇移 |
| 字幕 | 中文在上、英文在下，时间严格来自真实配音时长 |
| 配音 | edge-tts 中文音色（默认晓晓，可换），句间自然停顿 |
| 编码 | H.264 + AAC 192k，yuv420p，+faststart |

## 环境与安装

> 完整安装步骤见 `INSTALL.md`。简述：
> 1. 把本技能目录放到 `~/.workbuddy/skills/book-cinema/`（用户级）或项目 `.workbuddy/skills/`（项目级）。
> 2. 安装依赖：`pip install edge-tts requests`，并确保 `ffmpeg`/`ffprobe` 在 PATH。
> 3. 生图用 WorkBuddy 内置 ImageGen；文案由你（Agent）撰写。**零 API Key**。

变量约定（下文命令中的占位符）：

```bash
PY="python3"                       # Windows 用你的 Python 解释器路径，如 python 或托管 venv 的 python.exe
CINEMA="<技能目录>/scripts/cinema.py"   # 换成实际的绝对路径
```

自检：`"$PY" "$CINEMA" check`（显示 ffmpeg/ffprobe/edge_tts/bvlib 四项 OK 即可用）

## 触发后你必须做的事（全自动，别停下来问用户）

### 第 1 步：核对书籍 + 创作文案

1. 用 WebSearch 核对书名、作者、核心观点（避免张冠李戴）。有 `weread-skills` 且配置了 `WEREAD_API_KEY` 时可辅助，但**不要**因为无 key 停下来问用户。
2. 按文章方法写文案：**不是复述故事，而是挖一个让人意外、甚至有点刺痛的独特观点**。犀利但不刻薄、深刻但不说教；短句、有节奏、有画面感；**第二或第三人称，不用第一人称**；总字数 ≤ 780（约 110 秒）。
3. 拆成逐句 JSON（每行一句），每句给 4 个字段：
   - `cn`：中文口播句
   - `en`：简短准确英文（字幕下行，不要超长句）
   - `image_prompt`：**画面背后的情绪**，不是字面意思。用环境/光线/空间/象征场景表达；写"失去"用空旷冷清，写"困住"用迷宫围墙，写"重新出发"才出现光和路。要求：电影级构图、细腻光影、留白、无文字无水印、主体避开底部字幕区。
   - `pause`：句后停顿秒数（0.2–0.5）。
4. **情绪递进**：前半段偏冷/压抑/封闭，后半段逐渐温暖/开阔/有希望。

### 第 2 步：建工程 + 写 script.json

```bash
"$PY" "$CINEMA" init --book "书名" --author "作者" \
  --out "<你想要的工程目录>/work/<书名>" --flash 32
```

（`<你想要的工程目录>` 换成朋友本机任意可写目录，如 `~/Videos/bookvideo` 或 `D:\书单视频`。）

把第 1 步的文案写入 `<工程>/script.json` 的 `lines` 数组（覆盖空数组），字段结构：

```json
{"lines":[
  {"cn":"...","en":"...","image_prompt":"...","pause":0.35,"image":"assets/body/01.png"},
  ...
]}
```

### 第 3 步：生成配图（ImageGen，按张计费，务必先告知用户预计张数）

1. **封面 1 张**：原创书封视觉卡片，写进 `<工程>/assets/cover.png`。
   - 提示词：为《书名》设计一张电影海报质感的原创书封视觉卡片，主体是一个能象征本书核心观点的场景，无可读文字、无水印，9:16 竖版，留出上方标题区。
2. **快闪卡片 N 张**（默认 32）：`<工程>/assets/flash/01.png`…。
   - 复用 `references/prompts.md` 的"快闪卡片"批量提示词：经典文学/哲学/人生领悟主题，油画/胶片/摄影/东方书画/电影海报混合，光影与纸张质感，风格统一但构图不重复，9:16。
   - 允许少生成（如 8–12 张）以省成本，`--flash` 参数会按实际张数走。
3. **正片配图 N 张**：`<工程>/assets/body/01.png`…，对应 `lines[i].image_prompt`，**逐张串行生成**（并行会按秒级时间戳互相覆盖）。
   - 尺寸档位：ImageGen 用 `1024x1536`（最接近 3:4 的竖版，渲染时自动裁到 1080×1440）。
   - 平台强制右下角"AI生成"水印时，用 `micro-diorama/scripts/trim_watermark.py --keep-ratio` 裁掉底部约 7%。

### 第 4 步：一键出片

```bash
"$PY" "$CINEMA" build --project "<工程目录>"
"$PY" "$CINEMA" qc --project "<工程目录>"
```

`build` 内部全自动：edge-tts 逐句配音（真实时长）→ 中英双语字幕 → 片头快闪+正片缓推 → 合成 `final.mp4`。

### 第 5 步：交付

- 用 `present_files` 打开 `<工程>/final.mp4`。
- 报告：成片路径、时长、快闪张数、QC 结果、字幕条数。
- 不要输出 API Key、临时文件路径。

## 命令行速查

| 命令 | 作用 |
|---|---|
| `check` | 依赖自检 |
| `init --book X --out DIR [--flash N] [--voice 音色]` | 建工程 |
| `build --project DIR [--voice 音色] [--bgm 文件] [--out 文件]` | 配音→字幕→渲染→MP4 |
| `qc --project DIR` | 质检（尺寸/时长/音轨/帧） |
| `opening --project DIR [--text 介绍词] [--en 英文]` | 成片开头前置一段介绍（封面缓推+配音+双语字幕） |

## 加开局介绍（用户说"开头加一句介绍"时用）

用户要在成片开头加"今天介绍的是《书名》"这类介绍口播时，**不要重跑整条 build**，直接用 `opening` 命令：

```bash
"$PY" "$CINEMA" opening --project "<工程目录>" --text "今天介绍的是《西游记》"
```

- 不传 `--text` 默认生成"今天介绍的是《书名》"；不传 `--en` 自动给英文（常见书名英译有对照表，新书名可 `--en` 手动指定）。
- 它生成一段"封面缓推 + 单句配音 + 双语字幕"的片段，拼到成片最前面；原片自动备份为 `final_noopening.mp4`，可重复执行（始终基于备份重新拼，不会叠加）。
- 完成后跑 `qc` 验证，并抽首帧目视确认字幕。

## 音色速查（edge-tts）

| voice | 特点 |
|---|---|
| `zh-CN-XiaoxiaoNeural` | 女声，温和自然（默认） |
| `zh-CN-YunxiNeural` | 男声，年轻 |
| `zh-CN-YunjianNeural` | 男声，深沉 |
| `zh-CN-YunyangNeural` | 男声，专业播音 |

## 可编辑项

- 片头张数/节奏：`init --flash/--flash-sec/--cover-sec/--black-sec`，或改 `script.json.style`。
- 缓推幅度：`script.json.style.zoom`（默认 0.075）。
- BGM：`init --bgm 本地音频文件` 或 `build --bgm`，自动 ducking 让人声清晰、结尾淡出。**没有授权 BGM 就不要擅自下载**。
- 语速：`init --rate "+10%"`。

## 常见坑（已内置处理）

1. **图不全**：cover/flash/body 任一缺失会自动用其他目录的图兜底；全空则报错停下（不会出黑片）。
2. **句子数 ≠ 图片数**：按索引取图，超出循环复用，`build` 会 warn。
3. **字幕对不上**：时间来自 edge-tts 真实音频时长，不是字数估算；不要用 ASR 覆盖。中英字幕已改为**逐句一一对应**（timeline[i] ↔ valid_lines[i]），不要再用 `align.build_cues` 拆分后按索引配英文——拆分会导致中英错位。中文长句用 `\N` 软换行（先转义文本再插入 `\N`，否则会显示字面量）。
4. **英文长句**：`en` 字段务必短，ASS 不自动断长英文。
4b. **ImageGen 文件名**：工具返回的文件名是自定义 name（如 `xyj_b1.png`），**必须重命名**为程序期望的 `cover.png` / `flash/01.png`… / `body/01.png`…，否则 build 读不到图会用兜底图。批量重命名：`mv xyj_b1.png body/01.png` 等。
4c. **图片尺寸**：ImageGen 出 1536×2688（9:16），渲染自动 scale+crop 到 1080×1440（3:4）；提示词要求主体集中上部、底部留白给字幕。
5. **中文方块字**：ASS 用系统微软雅黑；Linux 需装中文字体。
6. **超时**：文案 ≤ 780 字；超时先精简句子，不要靠加速语速硬压。
7. **ImageGen 水印/AI 味**：图片生成后自己检查一遍，AI 凑数就重出。

## 工程产物

```
work/<书名>/
├── script.json          # 文案/配置（可复用编辑）
├── assets/
│   ├── cover.png        # 书籍封面
│   ├── flash/           # 快闪卡片
│   └── body/            # 正片配图
├── build/
│   ├── voice.wav        # 纯旁白
│   ├── subs.ass / .srt  # 双语字幕
│   ├── result.json      # 渲染结果
│   └── qc.json          # 质检报告
└── final.mp4            # 成片
```

## 复用说明

配音/字幕链来自 `book-video/scripts/bvlib/`（util/tts/audio/align），已随技能复制一份，独立运行、不依赖原技能目录。渲染为本项目自研纯 ffmpeg 实现。
