# SiftMemo

[![CI](https://github.com/Yugo616/SiftMemo/actions/workflows/ci.yml/badge.svg)](https://github.com/Yugo616/SiftMemo/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)

**把一篇帖子交给 Codex，让它查证里面的方法。下次遇到合适的任务，再决定用不用。**

[English](docs/english.md) · [操作与回放协议](docs/protocol.md) · [脱敏样例](examples/replay.redacted.jsonl) · [隐私边界](SECURITY.md)

SiftMemo 是一个项目级 Codex Skill 和独立 Python 命令行工具。每个工作区有自己的 SQLite 记录。来源、反例、未采用的建议和后来的结果都能追溯。它允许一篇帖子没有任何值得学习的内容。

## 一个例子

有人说“摘要和正文表格的数字只要不同，就标成错误”。这条建议能发现抄错的数字，也可能把舍入差异报成错误。SiftMemo 可以保留原建议，再单独验证一个替代方法。先对齐人群、时间窗和分母，再按摘要精度复算。

| 换一篇稿件 | 摘要 | 表格 | 应当怎样处理 |
| --- | ---: | ---: | --- |
| 7 天内还书 | 68% | 78 / 120 | 复算为 65%，标出差异，请核对原始记录 |
| 14 天内还书 | 81.7% | 98 / 120 | 舍入后相同，保留原稿 |
| 起草闭馆通知 | — | — | 不调用这条方法 |

这是[合成稿件](examples/draft.md)。单次核对不能证明这个方法适合所有稿件。

## 先试一下

Python 3.11 以上，离线演示仅需标准库。以下命令在 macOS 或 Linux 终端运行。

```sh
git clone https://github.com/Yugo616/SiftMemo.git
cd SiftMemo
python3 -m examples.demo
```

演示使用预先写好的合成判断，实际运行存储、召回、计分、撤回和只读回放。无需账号或网络，不改变已有项目。

## 在 Codex 中使用

在仓库根目录运行一次以下命令，选择一个已有的目标文件夹。也可先用空文件夹体验。

```sh
mkdir -p ../siftmemo-playground
python3 -m siftmemo --workspace ../siftmemo-playground init --auto-recall
```

这会在目标目录中创建私有的 `.siftmemo/`、便携 Skill `.agents/skills/siftmemo/`，并在 `AGENTS.md` 末尾追加任务前查询和分享链接学习说明。已有的其他指令会保留。如只想安装技能而不改项目说明，换成 `--install-skill`。不传这两个选项就只建库。不会修改全局配置或其他项目。

在 Codex 中打开目标文件夹，**新建对话**，输入例如

> $siftmemo 学一下这段公开的投稿建议，查证后只试用具体有用的部分。投稿前要核对摘要里的样本量和正文表格是否一致。所有期刊都规定摘要必须有小标题。只要加上小标题就保证能录用。

启用 `--auto-recall` 后，直接粘贴一条小红书或 X 分享文案即可。明确要求翻译、总结或仅查看时不会触发学习。之后在同一工作区另开对话，提供一份新稿并说“核对摘要里的样本量和正文表格”。若宿主未自动触发，显式调用 `$siftmemo`。使用者不必给每条建议评分。

- 真实自动学习使用已登录的 Codex CLI，可能消耗模型和搜索额度。可先用 `codex exec --help` 检查本地是否支持隔离运行和网页检索。桌面应用可用而 CLI 不可用时，Skill 也提供分步交接方式。
- 小红书和 X 优先读取公开原帖。内容不足时 Skill 自动尝试宿主已授权的浏览器。登录、验证及授权由用户本人处理。普通网页仅支持公开静态正文。
- 文字默认不发起网页搜索。明确公开的文字可用 `--public`。**本地存储不等于本地推理**，模型仍会看到发送给它的材料。不要输入密钥。
- 试用是可选的。AI 的好评不会使试用升级。只有事先登记的独立参考答案与实际对照结果匹配，才有项目内升级路径。退步可立即停用。没有独立参考时，仍可一直低风险试用。
- 首版按指定目录运行，不会后台学习或扫描其他项目。任务匹配用短语组筛选，再由执行 Agent 核对语义。漏检、误判和上游资料不实仍然可能发生。

## 直接粘贴一条分享

在已初始化的目录中，使用已安装的命令行运行下列命令，粘贴分享文字后另起一行按 Ctrl+D。在源码目录运行时可以用 `python3 -m siftmemo --workspace ../siftmemo-playground` 替换 `siftmemo`。

```sh
siftmemo learn --url -
```

| 能力 | 独立命令行 | Codex 中的 Skill |
| --- | --- | --- |
| 公开内容 | 从分享文字提取单条链接。核对短链跳转、原帖与正文 | 先运行同一套读取程序 |
| 页面不全 | 可选 [agent-browser](https://github.com/vercel-labs/agent-browser)，默认临时公开会话。可指定已经运行的专用登录会话 | 调用宿主获准的浏览器，展开正文、核对图片和同作者串帖，提交结构化记录 |
| 图中文字 | macOS 用 Vision，其他系统可装带 chi_sim 和 eng 的 [Tesseract](https://github.com/tesseract-ocr/tesseract)。`learn` 可把不确定的公开图交给支持图片输入的 Codex CLI | 可用宿主视觉能力核对逐页文字、裁切和无字图 |
| 查证与保存 | 需要可运行的 Codex CLI。只采集可用 `feed`，不调用模型 | 可以分步交接，保留同样的原文和核验约束 |

命令行不会接管日常 Chrome。已主动为读取准备专用会话的用户可设置 `SIFTMEMO_BROWSER_SESSION`。登录会话截图只做本机 OCR。该会话或宿主交接的文本默认禁止自动网页搜索，确认公开才加 `--public`。联网检索和模型处理是两项不同操作。

`show SOURCE_ID` 在本地查看原始分享链接、跳转结果、每帖图数和转录页码。`gaps` 查看未读全的尝试。两者可能含私人参数。页数对不上、关键评论缺失、串帖有缺口、正文截断或仅有登录提示时停止学习。识别结果仍可能有错。详见[读取协议与局限](docs/protocol.md#分享链接与浏览器)。

已有标准安装可在新版命令行运行 `siftmemo install --upgrade`。旧版文件先备份到项目的 `.siftmemo/`。需要首次启用自动触发时加 `--auto-recall`。自定义过的模板或规则需要手动合并。

## 独立 CLI 与研究接口

从仓库根目录可直接用 `python3 -m siftmemo --help`。也可在虚拟环境内运行 `python -m pip install .`，获得 `siftmemo` 命令。详细输入格式、离线命令和故障恢复见[操作协议](docs/protocol.md)。

| 选择模式 | 谁判断 | 可用上下文 |
| --- | --- | --- |
| `global` | 独立进程 | 本批候选、核验材料和预算 |
| `workspace` | 独立进程 | 上述内容、项目事实、当时已有的历史表现 |
| `task` | 正在工作的 Agent | 上述内容及当前任务的实际可用上下文 |

三种模式使用相同的候选结构和采纳规则。默认 `global` 以减少初次使用时传入的项目信息，不代表性能排名。用 `--mode` 切换。独立筛选默认不应用，回放不启动模型。每条决策保存冻结输入，成绩作为后续事件单独记录。

## 参与开发

- [贡献说明与测试](CONTRIBUTING.md)
- [设计依据与参考项目](docs/design.md)
- [MIT 许可证](LICENSE)
