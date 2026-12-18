# 安装说明（book-cinema 书单放映室）

适用：WorkBuddy（Windows / macOS / Linux 均可）。全程不需要任何 API Key。

## 第 1 步：安装技能

把整个 `book-cinema` 文件夹放到技能目录之一：

| 范围 | 路径 |
|---|---|
| 用户级（所有项目可用，推荐） | `~/.workbuddy/skills/book-cinema/` |
| 项目级（仅当前项目） | `<你的项目>/.workbuddy/skills/book-cinema/` |

Windows 的 `~` = `C:\Users\你的用户名`；macOS/Linux = `/home/你的用户名` 或 `/Users/你的用户名`。

放好后目录结构应是：

```
~/.workbuddy/skills/book-cinema/
├── SKILL.md
├── INSTALL.md
├── README.md
├── scripts/
│   ├── cinema.py
│   ├── render.py
│   └── bvlib/
└── references/
```

## 第 2 步：安装依赖

**① ffmpeg / ffprobe**（渲染必需）

- Windows：从 https://www.gyan.dev/ffmpeg/builds/ 下载 essentials 版，解压后把 `bin` 目录加入 PATH。
- macOS：`brew install ffmpeg`
- Linux：`sudo apt install ffmpeg`

验证：`ffmpeg -version` 和 `ffprobe -version` 能输出版本号。

**② Python 依赖**

```bash
pip install edge-tts requests
```

> WorkBuddy 用户如果有托管 Python 环境，也可用托管的 venv 解释器。

验证依赖：在技能目录运行

```bash
python scripts/cinema.py check
```

应显示 `ffmpeg OK / ffprobe OK / edge_tts OK / bvlib OK`。

**③ 生图能力**

配图由 WorkBuddy 内置的 ImageGen 工具生成（按张计费）。无需配置——Agent 会自动调用。如果所在环境的 WorkBuddy 没有 ImageGen，需要提前准备图片放到工程的 `assets/` 目录（见 SKILL.md 第 3 步的文件名约定）。

## 第 3 步：使用

重启 WorkBuddy（让技能索引刷新），然后直接对话：

```
用书单放映室给《被讨厌的勇气》做一条视频
```

Agent 会全自动完成：核对书籍 → 写文案 → 生成配图 → 配音 → 双语字幕 → 渲染 MP4 → 质检交付。

## 验证：看演示

`DEMO/final.mp4` 是《西游记》的成片示例（1080×1440 / 3:4 / 67 秒，含开头介绍段），可先播放了解效果。

## 常见问题

| 问题 | 解决 |
|---|---|
| `check` 显示 edge_tts MISSING | `pip install edge-tts` |
| ffmpeg 找不到 | 确认已加入 PATH，重开终端 |
| 出片没有图 | Agent 没调用 ImageGen，或图片没按 `assets/cover.png`、`assets/flash/01.png`、`assets/body/01.png` 命名 |
| 中文显示方块 | 装中文字体（Windows 自带微软雅黑；Linux 装 `fonts-noto-cjk`） |
| 想省钱 | 让 Agent 少生成快闪图（`init --flash 8`），成本降约 70% |

## 卸载

直接删除技能目录即可，无其他系统改动。
