# 书单放映室（book-cinema）

输入一个书名，自动出一条电影感 3:4 竖屏书单视频（MP4）。

![成片预览](DEMO/final.mp4)

## 它做什么

```
书名 → 核对资料 → 犀利观点文案 → 原创书封+情绪配图 → edge-tts 配音
     → 中英双语字幕 → 快闪片头+缓推正片 → final.mp4 → 质检
```

## 安装

见 [INSTALL.md](INSTALL.md)（3 步搞定）。一句话：把本目录放到 `~/.workbuddy/skills/book-cinema/`，装好 `ffmpeg` + `pip install edge-tts requests` 即可。

依赖：ffmpeg / ffprobe / edge_tts / 随技能自带的 bvlib。生图走 WorkBuddy 内置 ImageGen（按张计费）。**不需要任何 API Key**。

## 用法

在 WorkBuddy 里直接说：

```
用书单放映室给《被讨厌的勇气》做一条视频
给《三国演义》做一个书单视频，男声
输入书名后全自动出片，别停下来问我
给刚做好的视频开头加一句"今天介绍的是《三国演义》"
```

## 可调项

| 项 | 怎么改 |
|---|---|
| 音色 | 说话时指定"男声/女声"，或 `init --voice zh-CN-YunxiNeural` |
| 快闪张数 | `init --flash 12`（省成本）或保持 32（严格复刻） |
| BGM | 提供本地音频文件路径，自动 ducking；没有就不加 |
| 语速 | `init --rate "+10%"` |
| 开局介绍 | `opening --project DIR --text "今天介绍的是《书名》"`，在最前面加一段封面+配音+双语字幕的介绍，原片自动备份 |
| 缓推幅度 | 改 `script.json` 的 `style.zoom` |

## 成片规格

1080×1440 / 3:4 竖屏 / 30fps / H.264+AAC，片头封面快闪+黑场，正片缓推，中英双语字幕（中文上英文下）。

## 目录

- `SKILL.md` — Agent 执行指令（核心）
- `INSTALL.md` — 安装说明
- `scripts/cinema.py` — 主程序（init/build/qc/opening/check）
- `scripts/render.py` — 纯 ffmpeg 渲染
- `scripts/bvlib/` — 自包含的配音/字幕模块
- `references/prompts.md` — 配图提示词模板
- `examples/script.example.json` — 文案工程示例
- `DEMO/final.mp4` — 《西游记》成片演示（约 67 秒）
- `SECURITY-AUDIT.md` — 安全审计

## 省钱提示

32 张快闪卡 + 16 张正片图 = 48 张 ImageGen 调用，成本较高。可让 Agent 少生成（如快闪 8–12 张），成片观感差别不大。

## License

MIT。可自由使用、修改、分享。
