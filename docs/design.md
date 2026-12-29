# 设计取舍

每次投喂独立形成一条证据链。一个工作区就是一个本地目录，不需要常驻服务或全局扫描。

```mermaid
flowchart LR
  S[原始材料] --> X[全部候选]
  X --> V[逐项核验和替代方法]
  V --> Q[冻结可见输入]
  Q --> D[排序与决定]
  D --> A[显式应用]
  A --> R[任务按需召回]
  R --> O[独立结果事件]
  O --> H[以后的工作区历史]
```

正文读取、核查、选择、状态变化和任务执行分别位于 reader、workflow、selection、journal、recall 与 Codex Skill 中。生成的做法没有自动执行权限。历史通过事件父子关系查找，不会用当前状态重建先前的判断。

## 参考依据

| 参考 | 在本项目中的取舍 |
| --- | --- |
| [LLM Wiki](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f) 和 [Resource2Skill](https://github.com/microsoft/Resource2Skill) | 让来源和可复用方法可以分别查询。首版只存数据，不从帖子生成可执行脚本 |
| [DEFAME](https://github.com/multimodal-ai-lab/DEFAME) 与 [RAFTS](https://aclanthology.org/2024.acl-long.556/) | 分开核验每个主张，找支持和反例，允许证据不足。搜索由获准的 Codex 工具完成 |
| [SkillEvo](https://github.com/ECNU-ICALK/AutoSkill/tree/main/SkillEvo) 与 [仓颉的评测流程](https://github.com/kangarooking/cangjie-skill/blob/main/methodology/06-stage4-pressure-test.md) | 分开冻结决策、试用和验证，单独记录原本会做却做错的案例 |
| [Codex 非交互接口](https://learn.chatgpt.com/docs/non-interactive-mode) 和 [Skill 发现机制](https://learn.chatgpt.com/docs/build-skills) | 独立选择器按需启动，当前任务模式由宿主处理。项目安装需要显式启用 |

上述链接供核对设计来源。实现未捆绑这些项目的源码、数据、权重或验证集。公开示例不代表有效性研究。

## 限制

应用层只保存输入快照和结果，不修改模型权重。不同架构的真实差异、方法效用和误采率需要独立测量。可重复的离线演示覆盖程序行为，不能替代模型效果评测。首版按事件顺序读取有效经验，较大历史库需要关注查询开销。没有多工作区自动路由、后台抓取或图形界面。
