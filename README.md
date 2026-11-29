# 词光 · 视频单词记忆系统

用**遗忘曲线（FSRS-5）**驱动你自己的单词例句视频：每个词一段短视频，
系统按记忆强度安排复习，把"背单词"变成"每天按算法排好的视频课"。

![界面](docs/preview.png)

> **本仓库只包含代码。** 词表、视频等素材需要你自己准备（见「准备你自己的数据」）。
> 仓库自带的 20 个单词是演示数据，没有任何视频。

---

## 特性

- **FSRS-5 间隔重复**：每个词记录稳定度 S 与难度 D，按目标保持率计算下次复习时间
- **视频驱动**：一词一视频，学的时候看语境，不是干背词表
- **四档评分**：忘记 / 模糊 / 记得 / 简单，按钮上直接显示"下次复习"
- **连播模式**：不设每日上限，从第一个词自动播到最后一个
- **词库检索**：搜索、按状态筛选、点任意词单独看视频
- **学习数据**：热力图、连续打卡、30 天复习预测、记忆保持率
- **纯本地**：数据存在 SQLite，不联网、不上传

## 快速开始

需要 Python 3.8+（只用标准库，无需 pip 安装）。

```bash
git clone <this-repo> ciguang && cd ciguang
python3 scripts/server.py
# 打开 http://127.0.0.1:8791
```

macOS 也可以双击 `启动词光.command`。

首次运行会用 `data/kaoyan5500.json` 里的 20 个演示单词启动（纯文字卡片）。

### 可选参数

```bash
python3 scripts/server.py \
  --port 8791 \
  --data-dir  /path/to/data \
  --video-dir /path/to/videos
```

也可以用环境变量：`CIGUANG_DATA`、`CIGUANG_VIDEOS`、`CIGUANG_FFMPEG`。

`ffmpeg` 会自动查找（PATH、Homebrew、以及自带 ffmpeg 的 App）；找不到时
只影响"导入视频/按需转码"，纯文字卡片仍然可用。

---

## 准备你自己的数据

`data/` 下有两个文件（缺省时以空库启动）：

### 1. `kaoyan5500.json` — 词表

```json
[
  {"n": 1, "word": "abandon", "phonetic": "/əˈbændən/",
   "def": "vt. 抛弃，放弃", "star": true}
]
```

| 字段 | 说明 |
|---|---|
| `n` | 排序号（越小越先学） |
| `word` | 单词，可含空格（如 `according to`） |
| `phonetic` | 音标，可空 |
| `def` | 中文释义 |
| `star` | 是否核心词；开启「核心词优先」时先学这些 |

### 2. `videos.json` — 词到原始视频的映射

```json
{
  "abandon": {"file": "/path/to/abandon.mov", "name": "abandon", "dur": 168.5, "size": 43416841}
}
```

### 从一堆 `<单词>.mov` 自动生成

把视频放在一个目录里，文件名就是单词：

```bash
CIGUANG_SOURCE=/path/to/clips python3 scripts/build_index.py   # 生成 videos.json
python3 scripts/transcode.py 4                                  # 批量转码到 videos/
```

`build_index.py` 会做词形匹配（`Artists` ↔ `artist`、`café` ↔ `cafe`），
`transcode.py` 可随时中断，重跑会跳过已完成的。

转码后的索引写在 `data/media.json`，播放时按需读取。

### 如果你有 Kindle 词书（.azw3）

```bash
python3 -m pip install mobi
CIGUANG_AZW3=/path/to/词书.azw3 python3 scripts/build_wordlist.py
```

会解析出 `word / phonetic / def / star`，输出到 `data/kaoyan5500.json`。

---

## 遗忘算法

每个词维护两个状态量：

- **S** 稳定度：记忆能保持的天数
- **D** 难度：1–10

回忆概率按幂律衰减：

```
R(t) = (1 + F·t/S)^(-0.5)      F = 19/81
```

由构造可知 `R(t = S) = 0.9`。下次间隔取"回忆概率降到目标保持率"的那天：

```
I = S · (r^(1/DECAY) - 1) / F
```

评分后按 FSRS-5 公式更新 S 与 D（遗忘时走另一组公式，并进入 10 分钟重学步骤）。
默认目标保持率 90%，可在设置里调 80–95%。

实现在 [`scripts/fsrs.py`](scripts/fsrs.py)，约 200 行，无外部依赖。

---

## 快捷键

| 键 | 作用 |
|---|---|
| `空格` | 播放 / 暂停 |
| `1` `2` `3` `4` | 忘记 / 模糊 / 记得 / 简单 |
| `S` | 显示释义 |
| `R` | 重播 |
| `←` `→` | 上一句 / 下一句（连播模式下为上一个 / 下一个词） |

---

## 目录结构

```
ciguang/
├── 启动词光.command      一键启动（macOS）
├── scripts/
│   ├── server.py         本地服务：API + 静态资源 + 视频流
│   ├── fsrs.py           FSRS-5 调度算法
│   ├── util.py           路径与 ffmpeg 探测
│   ├── build_wordlist.py 从 azw3 解析词表
│   ├── build_index.py    扫描视频目录并匹配词表
│   ├── transcode.py      批量转码（可中断续跑）
│   └── bubei_capture.py  屏幕录制补录（macOS，可选）
├── web/                  前端（无构建步骤）
├── data/                 词表与索引（进度库 progress.db 不入库）
├── videos/               转码后的视频（不入库）
└── docs/
```

## 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/session` | 今日学习队列 |
| GET | `/api/card?key=` | 单个词卡 |
| GET | `/api/channel?scope=cores\|all` | 连播列表 |
| GET | `/api/browse` | 词库搜索 |
| GET | `/api/stats` | 学习数据 |
| POST | `/api/review` | 提交评分 |
| GET/POST | `/api/settings` | 读 / 写设置 |
| GET | `/media/<file>` | 视频流（支持 Range） |

---

## 许可

代码采用 [MIT License](LICENSE)。

**仓库不附带任何第三方素材。** 由你自行导入的单词书、影视片段、真题解析等，
其版权归各自权利人所有，请勿二次分发。本项目仅提供工具。
