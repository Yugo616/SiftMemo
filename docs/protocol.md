# 本地程序与回放协议 · v1

所有命令默认使用当前目录。也可在子命令前传 `--workspace 目录`。成功时标准输出为 JSON，导出为 JSONL。失败时标准错误说明原因，退出状态为 2。文本和 JSON 文件采用 UTF-8，路径 `-` 表示标准输入。用 `python3 -m siftmemo 子命令 --help` 查看参数。

## 按步骤运行一个完整例子

以下命令在源码仓库根目录执行。示例只读合成文件，所有状态写入新临时目录。无需联网。这里的 `--response` 是外部 Agent 的交接接口，示例用预设回答替代真实模型。对真实材料请使用 `learn` 或按实际情况提供回答。

```sh
work=$(mktemp -d)
siftmemo_demo() { python3 -m siftmemo --workspace "$work" "$@"; }
siftmemo_field() { python3 -c 'import json,sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1"; }

siftmemo_demo init --reference examples/reference.json --auto-recall
src=$(siftmemo_demo feed --file examples/post.txt | siftmemo_field source)
ext=$(siftmemo_demo extract "$src" --response examples/extract.json | siftmemo_field extract)
batch=$(siftmemo_demo verify "$ext" --response examples/verify.json | siftmemo_field verify)
req=$(siftmemo_demo prepare "$batch" --mode global --budget 1 | siftmemo_field request)
decision=$(siftmemo_demo decide "$req" --response examples/choices.json --apply | siftmemo_field decision)

siftmemo_demo recall --task '核对摘要数字与正文表格'
siftmemo_demo recall --task '起草图书馆闭馆通知'
siftmemo_demo outcome "$decision:aligned" --result win --note '合成模型建议，仍是试用'
siftmemo_demo compare "$decision:aligned" examples/submission.json
siftmemo_demo replay "$decision"
siftmemo_demo revoke "$decision:aligned" --note '演示撤回'
siftmemo_demo recall --task '核对摘要数字与正文表格'
siftmemo_demo export > "$work/.siftmemo/structural.jsonl"
```

第一个查询只会返回 `aligned`，第二个和撤回后的查询都返回空数组。要体验新对话，在第一条查询后暂停，将 `examples/draft.md` 单独复制到目标目录，在 Codex 中打开该目录并新建对话。让它核对稿件的摘要数字与正文表格。完成后再查看[独立答案](../examples/answer.md)。别把答案一并交给执行者。

## 从材料到决策

| 阶段 | 操作 | 输出与限制 |
| --- | --- | --- |
| 保存 | `feed --url URL`、`feed --file -` 或 `feed --text TEXT` | 返回 source ID。链接只读取公开静态正文。粘贴正文可附加 `--origin` 保存原出处 |
| 提取 | `extract SOURCE` | 返回 extract ID。原建议必须带原文逐字片段，允许零条。见 [extract.json](../examples/extract.json) |
| 核验 | `verify EXTRACT` | 返回 verify ID，即后续共用的批次号。每条建议单独核查，可附同一问题的替代方案。见 [verify.json](../examples/verify.json) |
| 冻结 | `prepare BATCH --mode MODE --budget N` | 返回 request ID 和完整提示词，不调用模型。task 模式另需 `--context` |
| 选择 | `decide REQUEST` | 返回 decision ID、排名、理由、预期变化和计量。全部候选都要有决策。见 [choices.json](../examples/choices.json) |
| 应用 | `apply DECISION` | 仅让 adopt 条目进入 trial。未应用的其他分支不会影响召回 |
| 召回 | `recall --task TEXT` | 返回匹配项，包含形如 `DECISION:KEY` 的记忆 ID。按组匹配，组间全部满足、组内任一别名命中，排除词优先，默认最多 3 条 |

`learn` 串联上述采集、核查、筛选和应用。输入是公开的网页链接时启用搜索，粘贴的文字只有明确加 `--public` 才自动联网。私有文本仍会送给配置的模型，默认只分析，核验标记为 unknown。未读到原文就停止。若某个阶段失败，`log` 可查最近已保存的 ID。从下一阶段继续，无需重复建库。重做核验会得到新的批次。

自动后端依赖支持相应标志的 Codex CLI。用 `--model` 显式指定受支持的模型名。可通过环境变量 `SIFTMEMO_TIMEOUT` 设置单次模型调用的秒数。网络、登录或模型返回格式出错会停止该步骤。工具不会自行提权。可用 `prompt SOURCE`、`prompt EXTRACT` 查看任务，交给获准的 Agent，再将对应 JSON 用 `--response FILE` 传回。脱敏导出前不要公开这些提示词。

## 三种上下文

`init --mode global --budget 1` 是最小信息默认值。预算是这次决策允许进入试用的最大条数，可以为零，不是搜索次数或美元上限。每次 `prepare`、`select`、`learn` 都可覆盖。用 `config` 查看当前默认值。

- **global** 只把本批已核验的候选、模式与预算交给隔离的 Codex 进程。候选本身可能有敏感内容，global 不会自动向其他工作区共享。
- **workspace** 额外传入项目事实、历史方法的适用条件、状态和过去的结果。用 `init --facts facts.json` 在初始化时传入事实字符串数组，例如 `["报告使用百分比，保留一位小数"]`。不自动读取项目文件和聊天。历史只取本次请求冻结前的已应用记录，不传原稿、评估答案或自由文本反馈。
- **task** 使用正在执行任务的 Agent。通过 `--context context.json` 提供 `{"task":"可记录的任务输入、约束和可用上下文"}`。当前 Agent 在自己的对话中处理返回的 prompt，再用 `decide REQUEST --response -` 送回排序。若准备开始试用，附加 `--apply`。程序不会把当前任务伪装成独立进程。宿主未公开的内部状态与隐式上下文无法序列化，回放只覆盖明确记录的快照。

`select BATCH` 是 prepare 和 decide 的快捷方式。task 模式下它和 learn 都会在冻结后返回控制权。独立选择默认不应用，`select --apply` 才启动试用。要重复筛选同一批候选，使用同一 BATCH 分别 prepare。每份请求只能提交一个决策。若需要对比，保持候选与预算不变，在产生新结果之前冻结所有输入，也可以从外部用纯函数构造视图。产品不负责分配实验组或判断哪个模式更好。

## 可独立调用的筛选器

下例中的 `verified` 来自 `log.get(batch_id, "verify")["data"]`。数据源必须通过 `selection.extract` 和 `selection.verify` 的结构检查。只有显式调用日志接口才会写入记录。

```python
from siftmemo.selection import selection_input, decide
from siftmemo.workflow import choice_prompt


def choose(verified, mode, budget, judge, **context):
    packet = selection_input(verified, mode, budget, **context)
    reply, usage = judge(choice_prompt(packet))
    return decide(packet, reply), usage
```

上下文参数为 `facts`、`history`、`task`、`version`。调用者可以注入隔离的选择器，也可以将 prompt 传回正在运行的任务 Agent。只交换显式输入和短理由，无需提供隐藏推理。外部调用者负责保证上下文范围与声明的模式一致。

## 生命周期与证据

- 每个原始 key 在提取批次内唯一。替代方法有自己的 key、空 quote、指向原 key 的 `alternative_to` 和单独的核查记录。核验分 supported、refuted、mixed、unknown。每条证据提供 URL、原始出处、立场和简短发现。链接格式和立场检查无法保证网页内容真实。
- `adopt`、`defer`、`reject` 分别代表选择试用、暂缓和拒绝。后两种永远留在原记录，可通过新决策重新评估。adopt 必须有低风险标识、适用条件、具体动作、触发组和预期行为变化。风险由审读者提出，工具不执行对应动作。
- `outcome MEMORY --result win|loss|tie|unknown --note TEXT` 记录任务观察。即使多次 win 也不会仅凭自评从 trial 升为 active。无独立对照可记录 unknown。loss 立即停止调用。若发现证据过期、做法错误或不再适用，使用 `revoke MEMORY --note TEXT`。旧记录保留，重新采纳需要新决策。
- 只有存在真正独立、事先确定且适用于该方法的客观答案时，才用 `init --reference FILE` 绑定[参考答案](../examples/reference.json)。可信外部评估器提供[同一组案例的两份输出](../examples/submission.json)。`compare MEMORY FILE` 检查完整 ID 集合并按 JSON 值精确比较。出现新增错误就停用，有改善且无新增错误才升级，其他情况保持原状。该功能适用于机器可判定的离散结果。它不检验提交者身份，也不能证明一组测试能代表所有情况。主观写作任务不应使用虚构分数或模型偏好作为答案。

## 记录与恢复

`show ID` 读取单个原始事件。`log` 只列索引。`replay DECISION` 用只读连接返回已冻结的候选、允许的上下文、预算、提示版本、提示内容及当时的选择与用量，不重新运行模型。后续成绩为独立事件，按 parent 关联，不会被拼回旧输入。使用 Python 也可打开 `Journal(root, readonly=True)`。

外部回答可在顶层附上 `usage` 对象，支持 `model`、`input_tokens`、`cached_tokens`、`output_tokens`、`cost_usd`、`seconds`、`searches`。自动后端读取成功调用的 JSONL 事件。计时是本地墙钟时间，searches 是观察到的完成事件数。没有报告的价格、用量记为 null，未知模型标为 unknown。不要把缺失值当成零，失败请求和宿主对话的未报告消耗不计入可观测用量。

`export` 输出按 seq 排列的[脱敏事件](../examples/replay.redacted.jsonl)。id、parent 和候选别名仅在同次导出中有意义。模型、提示和上下文版本映射成别名。自由文本、任务输入、URL、原始时间和答案全部剔除，保留结构、数量、排序、决策、结果和可见成本。脱敏文件用于结构分析，无法还原正文。需要逐字查看历史时只能在有权限的本地库中回放。
