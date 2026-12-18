# 安全审计报告 — book-cinema v1.0.0

审计日期：2026-12-18　｜　审计对象：`book-cinema` 技能目录（随技能发布）

## 结论

**P0 = 0（无高危）｜ P1 = 1（低危，固有必要）｜ 安全评分 95/100。可安全使用。**

## 扫描结果

| 检查项 | 结果 |
|---|---|
| eval / exec / 动态代码执行 | 无 |
| subprocess shell=True | 无（全部用列表参数调用 ffmpeg/ffprobe） |
| 网络外传（requests.post / curl / wget） | 无 |
| 危险删除（rm -rf / shutil.rmtree） | 无 |
| 密钥硬编码 | 无 |
| 读取环境变量 | 仅 `util.py` 读 `WEREAD_API_KEY`/`BV_VOICE` 判断是否存在，不打印值 |
| 文件写入范围 | 仅工程目录内（assets/build/script.json/final.mp4） |

## P1（低危，运行机制固有）

1. **edge-tts 需要联网**：配音时文本会发送到微软 Edge 语音服务。这是 edge-tts 的固有机制，与 `book-video` 技能一致。若处理敏感内容，请改用本地 VoxCPM（脚本已预留 engine 接口）。

## 依赖来源

- `scripts/bvlib/*.py`：自包含的配音/字幕模块（util/tts/audio/align），随技能分发。
- `scripts/render.py`、`cinema.py`：本项目自研，纯本地 ffmpeg 调用。

## 隐私

成片、文案、素材全部保存在用户本地工程目录，不上传任何第三方（除 edge-tts 配音文本）。
