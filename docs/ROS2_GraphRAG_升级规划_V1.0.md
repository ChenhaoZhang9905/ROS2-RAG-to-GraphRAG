# ROS 2 智能问答系统知识图谱升级规划（GraphRAG）

| 项 | 内容 |
| --- | --- |
| 文档名称 | ROS 2 智能问答系统知识图谱升级规划 |
| 文档版本 | V1.0（规划稿） |
| 编制日期 | 2026-12-23 |
| 文档状态 | 初期规划，待评审；**本稿不修改任何现有代码、数据与配置** |
| 适用系统 | ROS 2 技术文档智能问答系统（`ROS2_data` 数据管线 + `models/` 模型 + Milvus；原 `edu_rag` 框架代码保留在原工作区） |
| 升级目标 | 由 Milvus 向量 RAG 升级为「知识图谱 + 向量」双通道的 GraphRAG，并形成可申请软件著作权的企业级交付物 |
| 读者 | 项目负责人、后端/算法工程师、测试、知识产权对接人 |

> 阅读约定：文中「实测」指仓库已有记录或技术报告中的实测值；「估算」「目标」均明确标注，需在对应阶段校准。文中的 Cypher、接口 JSON、目录结构均为设计示意，不是本期提交的代码变更。
>
> 迁移备注：本系统已迁移至 `C:\ChuShun_Proj`（`ROS2_data/`、`models/`、`docs/`）；仅 `bge-m3` 与 `bge-reranker-large` 以副本形式随迁，原 `edu_rag` 工程未被移动。

---

## 0. 结论摘要

**一句话结论：现有系统具备升级为知识图谱的良好数据基础，但不建议用图谱替换 Milvus；正确路线是新增「版本感知的知识图谱层」承担结构化事实与多跳推理，保留 Milvus 作为原文证据与长尾语义召回通道，二者通过统一证据契约融合。**

| 关键问题 | 结论 |
| --- | --- |
| 现在能不能升级 | 能。语料已有稳定 ID、来源、发行版、章节、版本号、PR 号等元数据，是天然的图谱锚点，不需要重做数据管线 |
| 应该怎么升级 | 图谱 + 向量双通道。图谱负责「谁在哪个版本被移除」「报错→issue→PR→修复版本」这类关系型问题；向量负责原文、教程、代码示例与长尾语义 |
| 最大的风险 | LLM 抽取污染图谱、包版本与发行版语义错配、缺少评测基线。分别用「规则优先 + 证据必填 + 人工审核」「版本分层建模」「先建基线再改造」控制 |
| 需要多久 | 约 40–62 人日，单人约 8–12 周；分 P0–P6 七个阶段，每阶段有量化准出条件 |
| 软著怎么准备 | 新增约 5,300–6,800 行核心代码，总量约 7,900–9,300 行，满足 60 页源程序要求；提交前必须清理硬编码密钥、统一软件名称与版本号 |

**五条核心判断：**

1. **向量 RAG 已跑通单跳语义检索，但继续堆向量的边际收益在下降。** 版本变更、报错因果链、依赖影响面三类问题天然是图问题，不是相似度问题。
2. **「用图谱替代 Milvus」是 demo 级思路。** 图谱只存被抽取出来的结构，覆盖不了全部原文；LLM 抽取有召回上限与幻觉风险。企业级做法是双通道互补、可降级、可评测。
3. **数据基础比多数同类项目好。** 14,268 条去重片段、36 个包变更日志、6,149 个 PR 引用、263 条 issue、417 条评论，且字段齐全，足以支撑第一版领域图谱。
4. **企业级的关键不在「抽多少实体」，而在六个硬约束：** 证据可溯、版本正确、可审核、可重建、可降级、可评测。本规划把这六点作为架构约束，而不是可选项。
5. **软著是工程收尾的自然产物，不是最后补材料。** 模块划分、代码量、命名版本、说明书截图都应在 P1–P5 同步准备，P6 只做整理与提交。

---

## 1. 现状评估

### 1.1 系统定位与边界

**系统做什么：** 面向 ROS 2 开发者与机器人工程师的技术文档问答与报错诊断。输入中文/英文自然语言问题或报错串（如 `TF_OLD_DATA error in controller_server`），输出带来源、版本号与章节定位的回答。

**当前覆盖：**

- ROS 2 官方文档 rolling / jazzy / humble 三个发行版（962 个 `.rst`）
- Nav2 文档 rolling（272 个 `.md`）
- 36 个 ROS 2 / ros2_control 包的 `CHANGELOG.rst`（6,149 个 PR 引用）
- `ros-navigation/navigation2` 的 263 条 issue 与 417 条评论（评论覆盖 30 个 issue）

**当前不覆盖：**

- MoveIt2 及其他框架；运行时错误码（`TF_OLD_DATA` 在文档语料中命中 0 次）；真实机器人运行时状态；导航执行链路。
- RAI 工具接入与 ROSbot 导航属于另一条工作线（见 `RAI_RAG_TODO.md`），不在本规划范围；但本规划保持 `/retrieve` 接口兼容，后续 RAI 可直接调用。

### 1.2 现有架构（As-Is）

```
数据源（ROS 2 文档 / Nav2 文档 / CHANGELOG / GitHub issue）
   │  fetch_docs.py / fetch_nav2.py / fetch_changelogs.py / fetch_issues.py
   ▼
ROS2_data 原始文件
   │  build_corpus.py（RST 清洗、章节切分）→ slim_corpus.py（跨版本去重）→ build_small.py（主题切片）
   ▼
corpus.jsonl（27,214 条）→ corpus_slim.jsonl（14,268 条）→ corpus_small.jsonl（412 条）
   │  ingest_ros2.py（BGE-M3 编码，断点续传）
   ▼
Milvus 2.5（db=itcast09；集合 ros2_small_v1 / ros2_diag_v1）
   ▲
   │  retrieve_ros2.py：符号抽取 → 版本/类型过滤 → dense+sparse 混合检索 → 符号加权 → 可选精排
用户 / FastAPI / CLI
```

> 说明：`ros2_small_v1`（412 条）已用于检索实测；`ros2_diag_v1` 为 `ingest_ros2.py` 默认的全量集合名，是否已全量灌入需在 P0 核对。

**核心模块现状：**

| 模块 | 位置 | 现状 | 评价 |
| --- | --- | --- | --- |
| 数据拉取 | `ROS2_data/fetch_*.py` | 四条通道（codeload tarball、raw 单文件、REST API、changelog） | 可复现，License 干净 |
| 语料构建 | `build_corpus.py` / `slim_corpus.py` / `build_small.py` | RST 清洗残留率 0.000%；跨版本去重后 14,268 条；稳定 ID `<类型>:<发行版>:<哈希>` | 质量较高，是图谱的天然证据层 |
| 向量入库 | `ingest_ros2.py` | BGE-M3 dense 1024 + sparse；`IVF_FLAT` + `SPARSE_INVERTED_INDEX`；断点续传 | 可用；字段 `distros` 在小库中为空待修 |
| 检索 | `retrieve_ros2.py` | 版本过滤、类型过滤、符号加权（`TF_OLD_DATA` 等 5 类模式）、可选 rerank | 独立于旧 `VectorStore`，返回契约完整；实测 315–427 ms |
| 原框架 | `edu_rag/` | 五类 Loader、父子分块、BGE-M3、Reranker、BERT 分类、策略路由、Redis/BM25/MySQL 三级漏斗、FastAPI/WebSocket | 可复用，但 ROS 2 在线链路建议保持轻量，不引入多余 LLM 调用 |
| 评估 | `eval/recall_eval.py` | recall@k / MRR，面向通用 `edurag` 集合 | **ROS 2 专用评测集尚未建立** |

### 1.3 数据资产盘点

| 资产 | 规模 | 关键字段 | 对图谱的价值 |
| --- | --- | --- | --- |
| ROS 2 文档 | 962 文件（rolling 340 / jazzy 311 / humble 311） | `source`、`distro`、`section`、`chunk_index` | 提供 `DocSection`、`Concept`、`Parameter`、`Interface` 的文档锚点 |
| Nav2 文档 | 272 文件 | `source`、`section`（当前多为 `(root)`） | 提供 `Node`、`Plugin`、`BehaviorTree` 相关实体 |
| 包变更日志 | 36 包，6,149 个 PR 引用 | `version`、`pr_number`、`is_changelog`、日期 | **最高价值**：直接产出 `ReleaseVersion`、`PullRequest` 与版本变更边 |
| Issue / 评论 | 263 / 417 | `issue_state`、`labels`、`url`、评论关联 | 提供「症状 → 原因 → 修复」的因果链证据 |
| 统一语料 | 27,214 条原始 / 14,268 条去重 | 稳定 ID、`doc_type`、`distro`、`section` | 图谱 `Chunk` 节点直接复用其 ID，与 Milvus 一一对应 |
| 验证小库 | 412 条（docs 235 / changelog 149 / issue 24 / comment 4） | `theme` 主题切片 | P1 试点图谱的低成本试验田 |

### 1.4 能力与实测指标

| 指标 | 实测值 | 说明 |
| --- | --- | --- |
| BGE-M3 模型加载 | 11.9 s | CPU，FP32 |
| 单条 query 编码（dense + sparse） | 1.41 s | CPU |
| 混合检索（含过滤与符号加权） | 315–427 ms | 小库实测 |
| 精排（BGE-Reranker-Large，3 候选） | 2.11 s | CPU，默认关闭 |
| 入库速度 | 0.8–1.6 条/秒 | 小库 412 条编码 8.9 分钟 |
| 模型磁盘占用 | 6.4 GB | bge-m3 + reranker + bert-base + 分类器 + 分割模型 |
| 常驻内存 | 6–8 GB | 16 GB 物理内存下余量很小 |
| 冷启动 | 15–20 s | 旧 `app.py` 模块导入即初始化全栈 |
| 多跳能力 | 已验证 | changelog 可返回 `controller_interface 2.15.0 (#757)` 这类带版本号与 PR 号的依据 |

### 1.5 成熟度评估与问题清单

| 维度 | 现状 | 评级 | 对图谱升级的影响 |
| --- | --- | --- | --- |
| 数据资产 | 四类来源、许可证干净、可重复拉取 | A- | 高。图谱的实体与关系有真实语料支撑 |
| 元数据与可追溯 | 稳定 ID、发行版、章节、版本号、PR 号、URL 齐全 | A- | 高。可直接作为证据锚点；小库 `distros` 为空需修 |
| 检索能力 | 混合检索 + 版本过滤 + 符号加权 | B+ | 中。单跳强，多跳/因果/版本变更弱 |
| 工程化 | 独立 ingest / retrieve 脚本；服务化未定型 | B | 中。需补契约、鉴权、可观测性 |
| 评测 | 通用脚本存在，ROS 2 gold set 与基线缺失 | C+ | **高**。没有基线就无法证明升级收益 |
| 安全合规 | 配置中存在硬编码 API Key，无鉴权 | C | **高**。软著提交与交付前必须清理 |
| 图谱就绪度 | 尚无实体层/关系层，但元数据丰富 | B | 高。升级不需要推倒重来 |

**必须优先处理的 6 个问题（P0/P1）：**

| 编号 | 问题 | 证据 | 影响 | 处理阶段 |
| --- | --- | --- | --- | --- |
| P0-1 | 硬编码真实 API Key | `edu_rag/base/config.py`、`config.ini`、`docker-compose.yml` 三处 | 软著材料与代码交付阻塞，存在泄露风险 | P0：改环境变量并轮换密钥 |
| P0-2 | 无 ROS 2 专用评测集与基线 | 仅有通用 `eval/recall_eval.py` 与示例问题 | 无法量化图谱收益，无法做 A/B | P0：建 40 题 v0，P5 扩到 80 题 |
| P0-3 | 运行时错误码缺失 | `TF_OLD_DATA` 在文档语料命中 0 次 | 报错诊断图谱缺少锚点实体 | P0：补 `tf2` / `geometry2` 源码或人工错误码目录 |
| P0-4 | 小库 `distros` 为空；Nav2 章节全为 `(root)`；mkdocs 残留 10.5% | 构建脚本读 `corpus.jsonl` 而非 `corpus_slim.jsonl`；`.md` 无标题解析 | 版本边与章节边不可靠，图谱质量受影响 | P0：修解析与字段来源 |
| P1-5 | issue/评论覆盖小 | 263 issue / 417 评论，评论仅覆盖 30 个 issue | 因果链样本偏少，图谱召回受限 | P1：可选扩量（需 GitHub token），或先接受覆盖边界 |
| P1-6 | 16 GB 内存余量小 | 模型常驻 6–8 GB + Milvus + IDE | 新增 Neo4j 后可能内存不足 | P1：限制 Neo4j 堆内存；建议升级 32 GB |

> 另有历史缺陷（`_doc_from_hit` 丢元数据、`set` 去重丢顺序、稀疏向量固定取第 0 行等）已在 `ROS2_data` 独立检索器中规避；旧 `edu_rag` 代码如继续复用，需按技术报告 §8 逐项确认，不在本规划重复展开。

### 1.6 升级就绪度结论

- **数据就绪度：高。** 语料、稳定 ID、版本/章节/PR 字段已经具备，图谱构建是「在现有语料上增加一层派生索引」，不是重做数据工程。
- **架构就绪度：中。** `retrieve_ros2.py` 与旧框架解耦，容易改造为 `VectorRetriever` 组件；但服务化、鉴权、可观测性需要补齐。
- **评测就绪度：低。** 必须先建 ROS 2 gold set 与向量基线，否则 P4 的「混合检索提升」无法被证明。
- **总体判断：可行，建议先完成 P0 的数据与评测修补，再进入图谱试点。**

---

## 2. 升级目标与原则

### 2.1 问题判断：向量 RAG 的收益边界

当前向量检索擅长「语义相近的段落」，但以下三类问题不是相似度问题：

| 问题类型 | 例子 | 向量 RAG 的困难 | 图谱的优势 |
| --- | --- | --- | --- |
| 版本精确变更 | 「`use_sim_time` 在哪个版本被移除？」 | 文档里只写「已弃用」，版本号散落在 changelog；相似段落分数接近 | `Parameter -[REMOVED_IN {version}]-> ReleaseVersion` 直接给出精确答案与证据 |
| 报错因果链 | 「`TF_OLD_DATA` 为什么出现，哪个 PR 修了？」 | 错误码在文档中 0 命中，只在 issue/源码出现 | `ErrorSymbol → Symptom → Issue → PullRequest → ReleaseVersion` 路径 |
| 依赖与影响面 | 「改 `hardware_interface` 会影响哪些包？」 | 向量只能召回提到该包的段落，无法枚举依赖闭包 | `Package -[DEPENDS_ON*1..2]-> Package` 可枚举 |

但向量同样不可替代：

- **原文证据**：图谱只存结构，回答仍需引用原文段落；
- **长尾语义**：教程、代码示例、概念解释、同义改写，向量召回更稳；
- **拒答依据**：没有任何证据时，向量相似度低是「未知」的重要信号；
- **成本**：全量 LLM 抽取成本高、召回有上限，不可能把 14,268 条片段全部变成高质量三元组。

### 2.2 目标定位：版本感知、证据可溯的 GraphRAG

**目标系统定义：** 以 ROS 2 领域本体为骨架，以语料片段为证据，以版本为约束，以图谱与向量双通道召回为手段，输出「带路径、带版本、带来源」的可信回答。

**三层分工：**

| 层 | 负责 | 不负责 |
| --- | --- | --- |
| 知识图谱 | 实体、关系、版本约束、路径、精确符号、依赖闭包 | 大段原文、长尾语义、模糊表述 |
| 向量库（Milvus） | 语义召回、原文段落、教程/示例、同义改写 | 精确关系、多跳、版本比较 |
| LLM | 理解问题、组织答案、解释路径 | 记忆事实、编造版本号或修复方案 |

### 2.3 设计原则（七条硬约束）

1. **证据可溯（provenance-first）**：每个知识节点/边必须挂至少一个 `evidence` 片段 ID；无证据的断言不入图，进入审核队列。
2. **版本优先（version-scoped）**：所有变更类断言必须带 `distro` 或 `version`；查询默认发行版显式配置，禁止「跨版本混答」。
3. **规则先行、LLM 受控**：结构化来源（changelog、issue、章节、代码字面量）用规则抽取；非结构化正文才用 LLM，且必须 schema 约束、引文校验、置信度与人工审核。
4. **渐进式与可回退**：图谱可全量幂等重建；在线可降级到纯向量；新链路用开关灰度，出问题一键回退。
5. **评测驱动**：先建向量基线，再改图谱；每个阶段有量化准出条件，不靠主观判断「感觉更准了」。
6. **单一事实源**：原始文档与统一语料是事实源，Milvus 与 Neo4j 都是派生索引；图谱不单独手改而不回写语料。
7. **企业级非功能**：鉴权、审计、可观测、可运维、许可合规、灾备，与功能同优先级。

### 2.4 范围与非目标

**本期范围（v1.0）：**

- 数据源：ROS 2 core 文档（3 发行版）+ Nav2 文档 + 36 包 changelog + navigation2 issues/comments + 人工错误码目录。
- 六类意图：版本变更、报错诊断、配置/用法、依赖影响、概念解释、文档定位；以及未知/歧义拒答。
- 能力：本体、抽取流水线、图谱存储、图谱检索、混合融合、证据契约、审核工作台、评测、部署与软著材料。

**明确不做（v1.0）：**

- 不用图谱替换 Milvus；不删除现有集合与检索链路。
- 不接入真实机器人状态、不执行导航、不做 MoveIt2（留 v1.1）。
- 不做多租户 SaaS、不做通用领域图谱平台、不做自动修改文档。
- 不在线生成 Cypher 自由查询（v1 仅模板化查询；LLM 生成 Cypher 作为后续研究项）。

### 2.5 成功标准（目标值，待 P0 基线校准）

| 类别 | 指标 | 目标 |
| --- | --- | --- |
| 质量 | 版本/报错类问题答案正确率 | 较向量基线 +15 个百分点 |
| 质量 | 引用准确率（回答中的依据可回查原文） | ≥ 95% |
| 质量 | 拒答准确率（无证据时明确说不知道） | ≥ 90% |
| 质量 | 实体链接 F1（gold 集） | ≥ 0.90 |
| 性能 | 图谱查询 p95 | ≤ 150 ms |
| 性能 | 检索段 p95（含查询编码，不含 LLM） | ≤ 2.0 s |
| 性能 | 降级切换耗时 | ≤ 1 s |
| 工程 | 全量图谱重建 | ≤ 4 小时 |
| 工程 | 单文档增量更新 | ≤ 10 分钟 |
| 工程 | 证据覆盖率 / 重建确定性 | ≥ 95% / 100% |
| 交付 | 软著材料、评测报告、运维手册 | 各一套，可复现 |

---

## 3. 目标架构

### 3.1 总体分层

```
┌────────────────────────────────────────────────────────────────────────────┐
│ 接入层   FastAPI / WebSocket / CLI / RAI 工具（保持 /retrieve 兼容）          │
└───────────────────────────────┬────────────────────────────────────────────┘
                                ▼
┌────────────────────────────────────────────────────────────────────────────┐
│ 在线编排层  Query Orchestrator                                              │
│   归一化 → 符号抽取 → 实体链接 → 意图路由 → 查询计划 → 并行召回 → 证据融合     │
└───────────────┬───────────────────────────────┬────────────────────────────┘
                ▼                               ▼
┌──────────────────────────────┐   ┌──────────────────────────────────────────┐
│ 图谱检索层 GraphRetriever     │   │ 向量检索层 VectorRetriever（现有改造）      │
│  实体锚定 / 子图 / 路径 / 模板 │   │  BGE-M3 dense+sparse → Milvus hybrid      │
│  路径打分 / 版本过滤          │   │  distro/doc_type/issue_state 过滤 + 符号加权│
└───────────────┬──────────────┘   └───────────────────┬──────────────────────┘
                ▼                                      ▼
┌──────────────────────────────┐   ┌──────────────────────────────────────────┐
│ Neo4j 5（图谱事实与证据路径）  │   │ Milvus 2.5（原文片段与向量，证据面）        │
└──────────────────────────────┘   └──────────────────────────────────────────┘
                ▲                                      ▲
                └──────────────┬───────────────────────┘
                               │ 离线构建（可重跑、幂等、带 build_id）
┌──────────────────────────────┴─────────────────────────────────────────────┐
│ 图谱构建层  规则抽取 → LLM 受控抽取 → 实体消歧 → 校验门禁 → 人工审核 → 导入    │
└──────────────────────────────┬─────────────────────────────────────────────┘
                               ▼
┌────────────────────────────────────────────────────────────────────────────┐
│ 事实源  ROS2_data 原始文档 / changelog / issue / 错误码目录 → 统一语料与稳定 ID │
└────────────────────────────────────────────────────────────────────────────┘
```

### 3.2 离线构建链路

| 步骤 | 输入 | 处理 | 产出 | 可重跑 |
| --- | --- | --- | --- | --- |
| 1. 归一化 | 原始 `.rst` / `.md` / changelog / issue JSONL | 修复 Nav2 标题解析、补齐 `distros`、读取原始文件保留行内字面量 | 规范化文档对象 | 是 |
| 2. 切分 | 规范化文档 | 复用现有结构感知切分与稳定 ID | `Chunk`（与 Milvus 同 ID） | 是 |
| 3. 规则抽取 | changelog、issue、章节路径、代码字面量 | 正则/解析器产出高置信节点与边 | 结构化三元组 + 证据 | 是 |
| 4. LLM 受控抽取 | 文档正文片段 | JSON schema 约束、实体白名单、引文必填、批量缓存 | 候选边 + 置信度 + 证据 | 是（按内容哈希缓存） |
| 5. 实体消歧 | 候选实体 | 别名归一、类型阻断、模糊匹配、负例表 | 规范实体 ID | 是 |
| 6. 校验门禁 | 全部候选 | 域/值域校验、证据存在性、矛盾检测、质量指标 | 通过集 / 审核集 / 拒绝集 | 是 |
| 7. 人工审核 | 审核集 | 工作台 approve / reject / merge / edit | 审核结论 + 审计日志 | 是 |
| 8. 导入 | 通过集 | 批量 `UNWIND`、`build_id` 标记、快照 | 新图谱版本 | 是 |

### 3.3 在线查询链路

```
用户问题
  → 归一化（空白、全半角、语言识别）
  → 符号抽取（复用 TF_OLD_DATA / [node] / xxx.cpp 等模式）
  → 实体链接（精确别名 → 归一化 → 模糊 → 向量兜底；带类型与发行版约束）
  → 意图路由（规则优先：version_change / error_diagnosis / config_howto / dependency_impact / concept / doc_lookup）
  → 查询计划（模板选择 + 参数绑定；限制跳数、边类型、返回条数、超时）
  → 并行召回 ┌ 图谱：子图/路径/模板查询（预算 800 ms）
             └ 向量：BGE-M3 编码 + Milvus hybrid_search（预算 1.2 s）
  → 证据融合（按 Chunk ID 关联、去重、RRF 排序、上下文预算裁剪）
  → 可选精排（默认关闭）
  → 生成（事实 + 原文 + 引用规则；版本声明；证据不足则拒答）
  → 返回答案 + 引用列表 + 检索轨迹
```

### 3.4 现有模块处置

| 现有模块 | 处置 | 说明 |
| --- | --- | --- |
| `fetch_*.py` | 保留 | 可重复拉取；P0 补 `tf2`/`geometry2` 源码或错误码目录 |
| `build_corpus.py` / `slim_corpus.py` / `build_small.py` | 保留 + 修补 | 修 Nav2 标题解析、mkdocs 残留；图谱抽取读原始文件，避免清洗后丢失行内字面量 |
| `ingest_ros2.py` | 保留 + 小改 | 补 `distros` 字段；`Chunk` ID 与 Milvus 主键保持一致，便于证据回查 |
| `retrieve_ros2.py` | 改造 | 抽成 `VectorRetriever` 组件，保留符号抽取、过滤、加权；新增统一返回契约 |
| `edu_rag` 接入层 | 参考/保留 | 不把 ROS 2 在线链路绑到旧 `app.py`（避免导入即初始化全栈）；保留旧系统不动 |
| `eval/recall_eval.py` | 扩展 | 增加图谱指标与 ROS 2 gold set 支持；不破坏原用法 |
| 新增 `kg/` 模块 | 新增 | 本体、抽取、存储、查询、服务、审核、评测 |

### 3.5 部署拓扑

| 服务 | 镜像/版本 | 端口（仅本机） | 资源建议 | 备注 |
| --- | --- | --- | --- | --- |
| Neo4j | `neo4j:5-community` | 7474 / 7687 | 堆 1 GB + page cache 512 MB–1 GB | 数据卷持久化；开启认证；仅 `127.0.0.1` |
| Milvus | 现有 standalone | 19530 | 现有配置 | 不迁移、不重建集合 |
| MySQL | 现有 | 3307 | 现有配置 | 审核任务、审计日志、会话 |
| Redis | 现有 | 6379 | 现有配置 | 答案缓存、实体链接缓存、子图缓存 |
| API 服务 | 新增/改造 | 8081 | 2–4 GB | FastAPI；模型懒加载；提供 `/kg/*` 与 `/retrieve` |
| 审核控制台 | 轻量 Web | 8082 | 256 MB | P3 交付；RBAC；软著截图来源 |

> 虚拟机（Ubuntu / ROS 2 Jazzy）只访问 API 端口，不直接访问 Neo4j / Milvus / MySQL；防火墙按来源 IP 放行。

### 3.6 企业级能力对照（为什么不是 demo）

| 能力 | Demo 级做法 | 本方案做法 | 阶段 |
| --- | --- | --- | --- |
| 数据血缘 | 三元组直接写库，来源丢失 | 边级 `evidence` 片段 ID + `extractor` + `confidence` | P1 |
| 版本正确性 | 把包版本当发行版 | `Distro` / `Package` / `ReleaseVersion` 分离；未知映射不硬断言 | P1 |
| 本体治理 | 随手加标签 | 版本化本体、约束、域/值域校验、迁移规则 | P1 |
| 抽取质量 | 全量 LLM 一把梭 | 规则优先、LLM 受控、审核队列、质量门禁 | P2 |
| 可重建 | 手工修图 | 内容哈希 + 确定性 ID + `build_id` + 快照回滚 | P2 |
| 降级 | 图库挂了就报错 | 图/向量/LLM 三级降级矩阵与开关 | P4 |
| 评测 | 演示几个问题 | 80 题 gold set、三组对照、holdout、人工盲评 | P0/P5 |
| 权限与审计 | 无 | 内部 API Key、审核 RBAC、操作审计 | P3 |
| 可观测 | 打日志 | 指标、追踪 ID、分阶段耗时、告警 | P3 |
| 许可合规 | 不关注 | Neo4j 仅作独立服务；数据 CC-BY-4.0 署名；第三方清单 | P6 |
| 软著 | 最后凑代码 | 模块与代码量前置规划，命名版本统一 | P1–P6 |

---

## 4. 知识图谱本体设计

### 4.1 设计方法：以「能力问题」驱动

本体不做「大而全」，只覆盖能回答目标问题所需的实体与关系。先定义 8 个必须回答的问题（Competency Questions, CQ），每个问题映射到一条图路径；路径走不通就不加实体/关系。

| 编号 | 能力问题 | 依赖的图路径 |
| --- | --- | --- |
| CQ1 | `controller_server` 的哪些参数在 jazzy 被移除或改名？ | `Parameter -[REMOVED_IN/CHANGED_IN]-> ReleaseVersion <-[HAS_RELEASE]- Package` |
| CQ2 | `TF_OLD_DATA` 报错通常由什么引起，在哪个版本修复？ | `ErrorSymbol -[MANIFESTS_AS]-> Symptom <-[HAS_SYMPTOM]- Issue <-[FIXES]- PullRequest <-[INCLUDES_PR]- ReleaseVersion` |
| CQ3 | `nav2_controller` 依赖哪些包，哪些包依赖它？ | `Package -[DEPENDS_ON*1..2]-> Package`（正反向） |
| CQ4 | `controller_manager 6.13.0` 包含哪些 PR，修了哪些 issue？ | `ReleaseVersion -[INCLUDES_PR]-> PullRequest -[FIXES]-> Issue` |
| CQ5 | `FollowPath` 插件有哪些参数？ | `Plugin -[HAS_PARAMETER]-> Parameter` |
| CQ6 | `bt_navigator` 在 humble 与 jazzy 的默认行为树有何不同？ | `Node <-[DOCUMENTS]- DocSection -[APPLIES_TO]-> Distro` + 版本变更边 |
| CQ7 | 从报错到修复的最短证据路径是什么？ | `ErrorSymbol` 到 `ReleaseVersion` 的最短路径（≤ 5 跳） |
| CQ8 | 某参数在 rolling 存在但 jazzy 不存在，如何证明？ | `Parameter -[INTRODUCED_IN/REMOVED_IN]-> ReleaseVersion` + 证据 |

### 4.2 节点类型

> 所有节点统一带 `:Entity` 公共标签与 `id` 唯一约束；下表「预估量」为规划估算，P2 实测校准。

| 标签 | 中文 | 关键属性 | 示例 | 预估量 |
| --- | --- | --- | --- | --- |
| `Distro` | 发行版 | `name`, `status`, `eol` | rolling, jazzy, humble | 3 |
| `Stack` | 技术栈/项目 | `name`, `repo` | ros2_core, nav2, ros2_control | 3–5 |
| `Repo` | 代码仓库 | `full_name`, `url` | ros-navigation/navigation2 | 5–8 |
| `Package` | 功能包 | `name`, `stack`, `description` | controller_manager, nav2_controller, tf2 | 80–120 |
| `ReleaseVersion` | 包发布版本 | `package`, `version`, `released_at` | controller_manager@6.13.0 | 300–500 |
| `PullRequest` | 合并请求 | `repo`, `number`, `title`, `url` | ros2_control#3710 | 3,500–4,500 |
| `Issue` | 问题单 | `repo`, `number`, `title`, `state`, `labels`, `url` | navigation2#6759 | 263 |
| `Comment` | 评论 | `issue`, `body`, `url` | 某 issue 下的修复建议 | 417 |
| `Node` | ROS 节点 | `name`, `package`, `lifecycle` | controller_server, bt_navigator, amcl | 40–80 |
| `Plugin` | 插件 | `name`, `base_class`, `package` | FollowPath, NavFn, SmacPlanner | 30–60 |
| `Interface` | 接口 | `name`, `kind`（topic/service/action/msg/srv）, `package` | /cmd_vel, NavigateToPose, Twist | 80–200 |
| `Parameter` | 参数 | `fqn`, `type`, `default`, `unit`, `dynamic` | controller_server.use_sim_time | 150–400 |
| `Command` | 命令/启动文件 | `kind`（cli/launch）, `text` | ros2 launch nav2_bringup navigation_launch.py | 30–80 |
| `Concept` | 概念 | `name`, `aliases`, `definition` | DDS, QoS, lifecycle, costmap | 60–120 |
| `Frame` | 坐标帧 | `name`, `parent` | map, odom, base_link | 10–20 |
| `ErrorSymbol` | 错误符号 | `symbol`, `kind`, `description` | TF_OLD_DATA, RCLError | 20–60 |
| `Symptom` | 症状 | `canonical`, `aliases` | robot pose jumps, costmap not updating | 80–200 |
| `DocSection` | 文档章节 | `source`, `section`, `distro`, `doc_type`, `url` | jazzy/source/... > Installation | 5,000–8,000 |
| `Chunk` | 证据片段 | `id`（复用 Milvus 主键）, `text_hash`, `chunk_index` | docs:jazzy:24eb40e14ecb555c | 14,268 |

**规模估算：** 节点约 2.5 万–3.5 万，边约 6 万–12 万；Neo4j 存储约 200–500 MB，16 GB 机器可承载。

### 4.3 关系类型

| 关系 | 起点 → 终点 | 语义 | 关键属性 | 示例 |
| --- | --- | --- | --- | --- |
| `HAS_RELEASE` | Package → ReleaseVersion | 包有某发布版本 | `evidence` | controller_manager → 6.13.0 |
| `SHIPPED_IN` | ReleaseVersion → Distro | 包版本随发行版发布 | `evidence`, `confidence` | 6.13.0 → jazzy（需 rosdistro 或文档证据） |
| `INCLUDES_PR` | ReleaseVersion → PullRequest | 版本包含某 PR | `evidence` | 6.13.0 → #3710 |
| `FIXES` | PullRequest → Issue | PR 修复某 issue | `evidence`, `confidence` | #3710 → issue |
| `ON` | Comment → Issue | 评论属于某 issue | `evidence` | 评论 → #6759 |
| `PROPOSES_FIX` | Comment → PullRequest | 评论提出修复 | `confidence` | 评论 → PR |
| `AFFECTS` | Issue → Package / Node / Parameter / Plugin | 问题影响的对象 | `confidence` | issue → controller_server |
| `HAS_SYMPTOM` | Issue → Symptom | issue 表现出的症状 | `evidence` | issue → robot pose jumps |
| `MANIFESTS_AS` | ErrorSymbol → Symptom | 错误符号表现为症状 | `confidence` | TF_OLD_DATA → pose jump |
| `CHANGES` | PullRequest → Parameter / Interface / Node / Plugin | PR 修改的对象 | `evidence` | PR → use_sim_time |
| `INTRODUCED_IN` | 实体 → ReleaseVersion | 在某版本引入 | `distro`, `version`, `date`, `evidence` | 参数 → 6.0.0 |
| `DEPRECATED_IN` | 实体 → ReleaseVersion | 在某版本弃用 | 同上 | 参数 → 6.10.0 |
| `REMOVED_IN` | 实体 → ReleaseVersion | 在某版本移除 | 同上 | 参数 → 6.13.0 |
| `CHANGED_IN` | 实体 → ReleaseVersion | 在某版本行为/默认值变化 | 同上 | 参数默认值变化 |
| `REPLACED_BY` | 实体 → 实体 | 被某实体替代 | `evidence` | 旧参数 → 新参数 |
| `DEPENDS_ON` | Package → Package | 依赖 | `evidence` | nav2_controller → nav2_core |
| `PROVIDES` | Package → Node / Plugin / Interface / Parameter | 包提供的能力 | `evidence` | nav2_bringup → bt_navigator |
| `HAS_PARAMETER` | Node / Plugin → Parameter | 拥有参数 | `evidence` | controller_server → use_sim_time |
| `PUBLISHES` | Node → Interface | 发布话题/接口 | `evidence` | amcl → /amcl_pose |
| `SUBSCRIBES` | Node → Interface | 订阅话题/接口 | `evidence` | controller_server → /cmd_vel |
| `PROVIDES_INTERFACE` | Node → Interface | 提供服务或 Action 接口 | `evidence` | bt_navigator → NavigateToPose |
| `IMPLEMENTS` | Plugin → Concept | 实现某抽象 | `confidence` | FollowPath → controller |
| `DOCUMENTS` | DocSection → 实体 | 章节正式说明某实体 | `evidence`, `confidence` | 文档 → Parameter |
| `MENTIONS` | DocSection → 实体 | 章节提及某实体 | `evidence`, `confidence` | 文档 → Concept |
| `APPLIES_TO` | DocSection → Distro | 章节适用于某发行版 | `evidence` | jazzy 文档 → jazzy |
| `PART_OF` | Chunk → DocSection | 片段属于章节 | — | chunk → section |
| `USES` | Command → Node / Package / Interface | 命令使用某对象 | `evidence` | ros2 launch → bt_navigator |
| `CHILD_OF` | Frame → Frame | TF 父子帧 | `evidence` | base_link → odom |
| `RELATED_TO` | Concept → Concept | 概念相关 | `confidence` | DDS → QoS |

**边属性（所有知识边）：**

| 属性 | 类型 | 说明 |
| --- | --- | --- |
| `evidence` | string[] | 证据 `Chunk` ID 列表，至少 1 个；结构化边可用 changelog 片段 |
| `confidence` | float 0–1 | 规则 0.95 / 结构化解析 0.90 / LLM 0.60–0.85 / 人工 1.00 |
| `extractor` | enum | `rule` / `dict` / `llm` / `manual` |
| `review_status` | enum | `auto` / `pending` / `approved` / `rejected` |
| `build_id` | string | 构建批次，用于快照与回滚 |
| `distro` / `version` / `date` | string | 仅变更类边必填 |
| `created_at` | datetime | 写入时间 |

### 4.4 属性规范与约束

- **唯一约束**：`:Entity(id)` 唯一；`Chunk(id)` 与 Milvus 主键一致。
- **索引**：`Entity(name)`、`Entity(symbol)`、`Entity(fqn)`；全文索引 `entity_name_ft` 覆盖 `name` + `aliases`；关系属性索引 `distro`、`build_id`。
- **正文不落图**：`Chunk` 只存 ID、哈希、序号、来源，正文留在 Milvus/语料；渲染证据时按 ID 回查，避免双写不一致。
- **必填校验**：知识边缺 `evidence` 直接拒绝；变更边缺 `version` 或 `distro` 直接拒绝；`confidence < 0.6` 不自动入图。
- **枚举约束**：`Interface.kind`、`Command.kind`、`review_status`、`extractor` 使用固定枚举，写入前校验。
- **命名规范**：实体名保留原始大小写（`TF_OLD_DATA`、`controller_server`），另存 `normalized_name` 用于匹配；别名放 `aliases` 数组。

### 4.5 版本与时间建模（关键设计）

当前语料把 `nav2` 当作 `distro` 使用，这是建模混淆：**Nav2 是技术栈，不是 ROS 2 发行版**。图谱必须拆开：

```
Distro        rolling / jazzy / humble
Stack         ros2_core / nav2 / ros2_control
Package       controller_manager / nav2_controller / tf2
ReleaseVersion controller_manager@6.13.0
```

**两层版本语义：**

1. **文档层**：文档本身按发行版分支维护，`DocSection -[APPLIES_TO]-> Distro` 可直接建立，置信度高。
2. **包版本层**：changelog 给的是包版本（如 `controller_manager 6.13.0`），它与发行版的对应关系需要 rosdistro 元数据或文档明确说明。**禁止把包版本变化直接断言为发行版变化。**

**处理规则：**

- 变更断言先建到包版本粒度：`Parameter -[REMOVED_IN {version: "6.13.0"}]-> ReleaseVersion`。
- 只有拿到可靠映射（rosdistro 或文档明确说明）才建 `ReleaseVersion -[SHIPPED_IN]-> Distro`；否则回答到包版本粒度，并明确说明「这是 controller_manager 6.13.0 的变化，是否进入 jazzy 需以发行版元数据为准」。
- 查询默认发行版由 `KG_DEFAULT_DISTRO` 配置（建议 `jazzy`）；用户问题里显式提到发行版时以问题为准；没有映射时降级为包版本回答，不猜测。
- 时间属性：`ReleaseVersion.released_at`、`Issue.created_at`、边上的 `date` 用于时间排序与「最近变更」类查询。

### 4.6 ID 与命名空间规范

| 类型 | 模式 | 示例 |
| --- | --- | --- |
| 发行版 | `ent:distro:ros2:<name>` | `ent:distro:ros2:jazzy` |
| 技术栈 | `ent:stack:ros2:<name>` | `ent:stack:ros2:nav2` |
| 功能包 | `ent:pkg:ros2:<name>` | `ent:pkg:ros2:nav2_controller` |
| 发布版本 | `ent:rel:ros2:<pkg>@<version>` | `ent:rel:ros2:controller_manager@6.13.0` |
| PR | `ent:pr:<repo_slug>:<number>` | `ent:pr:ros2_control:3710` |
| Issue | `ent:issue:<repo_slug>:<number>` | `ent:issue:nav2:6759` |
| 节点 | `ent:node:ros2:<name>` | `ent:node:ros2:controller_server` |
| 插件 | `ent:plugin:<stack>:<name>` | `ent:plugin:nav2:FollowPath` |
| 接口 | `ent:iface:ros2:<kind>:<name>` | `ent:iface:ros2:topic:/cmd_vel` |
| 参数 | `ent:param:ros2:<fqn>` | `ent:param:ros2:controller_server.use_sim_time` |
| 错误符号 | `ent:err:ros2:<symbol>` | `ent:err:ros2:TF_OLD_DATA` |
| 症状 | `ent:symptom:ros2:<slug>` | `ent:symptom:ros2:robot_pose_jump` |
| 文档章节 | `ent:doc:<distro>:<path>#<section_slug>` | `ent:doc:jazzy:source/Concepts/About-Domain.rst#domain` |
| 证据片段 | 复用 Milvus 主键 | `docs:jazzy:24eb40e14ecb555c` |

> 实体 ID 统一 `ent:` 前缀，片段 ID 沿用 `docs:` / `issue:` / `comment:` 前缀，天然隔离，避免与 Milvus 主键冲突。

### 4.7 本体版本管理

- 本体以 YAML/JSON 定义（标签、关系、属性、枚举、约束、版本号），仓库内版本化，例如 `ontology/v1.0.yaml`。
- 每次图谱构建记录 `ontology_version` 与 `extractor_version`；升级本体时评估是否需要重抽，必要时按 `build_id` 全量重建。
- 兼容规则：新增标签/关系为小版本；修改语义或删除为 Major，必须同步迁移脚本与评测集。
- 禁止在代码里散落硬编码标签字符串；统一从本体定义读取（同时便于测试与软著模块划分）。

### 4.8 示例子图

```
ent:pkg:ros2:controller_manager
   ─[HAS_RELEASE]→ ent:rel:ros2:controller_manager@6.13.0
   ─[INCLUDES_PR]→ ent:pr:ros2_control:3710
   ─[FIXES]→ ent:issue:nav2:6759
   ─[HAS_SYMPTOM]→ ent:symptom:ros2:robot_pose_jump
   ◄─[MANIFESTS_AS]─ ent:err:ros2:TF_OLD_DATA

旁支：
ent:issue:nav2:6759 ─[AFFECTS]→ ent:node:ros2:controller_server
ent:pkg:ros2:controller_manager ─[DEPENDS_ON]→ ent:pkg:ros2:hardware_interface
```

> 上图为设计示意，用于说明「错误 → 症状 → issue → PR → 版本 → 包」的可追溯链路；每条边的方向与 4.3 表一致（`MANIFESTS_AS` 由 ErrorSymbol 指向 Symptom，故写作 `◄─`）。

---

## 5. 图谱构建流水线

### 5.1 数据源到图谱的映射

| 数据源 | 结构化信号 | 产出节点 | 产出边 | 抽取方式 | 预期精度 |
| --- | --- | --- | --- | --- | --- |
| CHANGELOG | `X.Y.Z (date)` 版本头；`* 条目 (#PR)`；包名来自文件名 | ReleaseVersion、PullRequest、Package | HAS_RELEASE、INCLUDES_PR、CHANGES | 规则解析 | 高（≥ 0.95） |
| CHANGELOG 条目文本 | 动词短语（fix/add/remove/deprecate）+ 实体词典 | Parameter / Node / Interface / Plugin | CHANGES、REMOVED_IN 等 | 规则 + 词典；歧义进 LLM | 中高 |
| ROS 2 文档 | 文件路径、标题层级、行内字面量、`:doc:` 链接 | DocSection、Concept、Parameter、Interface、Command | DOCUMENTS、MENTIONS、APPLIES_TO、USES | 规则抽字面量；正文 LLM | 中高 |
| Nav2 文档 | 标题、代码块、mkdocs 链接（需先修解析） | Node、Plugin、Parameter、Concept | DOCUMENTS、MENTIONS、HAS_PARAMETER | 规则 + LLM | 中 |
| Issue | number、state、labels、title、body 代码片段 | Issue、ErrorSymbol、Symptom | AFFECTS、HAS_SYMPTOM | 规则 + LLM 归一化症状 | 中高 |
| Comment | 评论文本、代码块、PR 引用 | Comment | ON、PROPOSES_FIX | 规则 + LLM | 中 |
| 错误码目录 | 人工整理/源码常量 | ErrorSymbol | MANIFESTS_AS | 人工 + 规则 | 高 |
| 现有语料 | 稳定 Chunk ID、source、section、distro | Chunk、DocSection | PART_OF | 直接映射 | 确定 |

### 5.2 抽取策略分级

| 级别 | 方法 | 适用 | 入图条件 | 成本 |
| --- | --- | --- | --- | --- |
| L1 | 确定性规则/解析器 | changelog 版本与 PR、章节路径、文件路径、代码字面量、issue 字段 | 直接入图，`confidence=0.90–0.95` | 极低 |
| L2 | 词典/别名匹配 | 已知包名、节点名、参数名、插件名、错误符号 | 直接入图，`confidence=0.85–0.90` | 低 |
| L3 | LLM + JSON schema | 文档正文中的 `MENTIONS`、`DOCUMENTS`、症状归一化、关系候选 | 校验通过 + 置信度阈值；低置信进审核 | 中（按 token 计费） |
| L4 | 人工 | 错误码目录、版本映射、审核裁决、实体合并 | 直接入图，`confidence=1.0` | 高（人力） |

**LLM 抽取的硬约束：**

- 输入必须是 `DocSection` 级上下文，不跨章节；每段要求返回 `{subject, predicate, object, evidence_quote, confidence}`。
- 实体必须在白名单或已存在实体集合中；新实体只能进入 `new_entity` 提案队列，不能直接建节点。
- 每条候选边必须带 `evidence_quote`（原文连续片段）；服务端按 quote 反查 chunk 文本，查不到则拒绝。
- 输出经 Pydantic/JSON Schema 校验；不合法重试 1 次，仍失败则丢弃并记录。
- 按 `(chunk_id, schema_version, model)` 缓存结果，重跑不重复计费。
- 默认并发 4–8，带限流与超时；失败不影响整批，可断点续跑。

### 5.3 实体链接与消歧

**候选生成：**

1. 精确匹配：符号类（`TF_OLD_DATA`、`/cmd_vel`、`controller_server`）大小写敏感；概念类大小写不敏感。
2. 归一化匹配：去前缀 `/`、统一 `-`/`_`、小写、去命名空间；按类型约束过滤（参数只匹配 `Parameter`，包只匹配 `Package`）。
3. 模糊匹配：trigram / Jaro-Winkler ≥ 0.88，仅在同一类型内比较。
4. 向量兜底：复用查询的 BGE-M3 向量（不额外编码），取 top-3，阈值不足则不链接。

**负例表（必须显式配置，禁止合并）：**

- `TF_OLD_DATA` ≠ `TF_OLD_TIMESTAMP`（相似但语义不同）
- `controller_manager`（包）≠ `controller_manager`（ros2_control 节点，类型不同）
- `controller_server`（Nav2 节点）≠ `controller_manager`（ros2_control 节点）
- `nav2_controller`（包）≠ `controller_server`（节点）
- `amcl`（节点）≠ `amcl`（包，类型不同）

**输出：** 每个提及返回 `{entity_id, type, confidence, alternatives[]}`；置信度 < 0.70 时不强行链接，转为向量检索或向用户澄清。

### 5.4 关系抽取与校验

| 校验项 | 规则 | 不通过处理 |
| --- | --- | --- |
| Schema 校验 | 标签、关系、属性符合本体定义 | 拒绝，记录原因 |
| 域/值域 | 关系起点/终点类型正确 | 拒绝 |
| 证据存在 | `evidence` 指向的 Chunk 存在且文本包含引文 | 拒绝或降级为审核 |
| 版本必填 | 变更类边必须有 `version` 或 `distro` | 拒绝 |
| 矛盾检测 | 同一 `(s, p, o, version)` 出现冲突断言 | 进审核，人工裁决 |
| 置信度 | 低于阈值不自动入图 | 进审核队列 |
| 重复检测 | 相同 `(s, p, o, version)` 合并证据 | 合并 `evidence` 数组 |

### 5.5 质量门禁

| 指标 | 定义 | 门槛 | 不达标动作 |
| --- | --- | --- | --- |
| 证据覆盖率 | 有 ≥ 1 条有效证据的知识边 / 全部知识边 | ≥ 95% | 阻断发布，补证或回退 |
| 关系准确率 | 抽样 200 条边人工判定正确比例 | ≥ 90% | 调整抽取器/阈值后重跑 |
| 实体重复率 | 抽样 200 个实体中重复规范实体比例 | ≤ 2% | 触发合并任务 |
| 孤儿节点率 | 无边连接的实体 / 全部实体 | ≤ 5% | 补边或清理 |
| 未裁决矛盾 | 冲突断言中未审核的数量 | 0 | 阻断发布 |
| 版本映射准确率 | 抽样 `SHIPPED_IN` 边正确比例 | ≥ 95% | 降级为包版本粒度 |
| 重建确定性 | 同一语料重建两次的节点/边计数与哈希一致 | 100% | 修复非确定性（排序、ID、并发写） |
| 评测回归 | gold set 指标不低于基线 | 不低于基线 | 阻断上线 |

### 5.6 人工审核

- **审核范围：** 100% 的低置信 LLM 边（`confidence < 0.75`）；5% 的高置信 LLM 边随机抽检；100% 新实体提案；100% 版本变更断言（`REMOVED_IN` 等，涉及参数/接口时）。
- **审核动作：** 通过、拒绝、修改（改主体/客体/关系/版本）、合并实体、补充证据。
- **工作台：** 左侧候选边与原文高亮，右侧图谱邻域预览；支持按类型、置信度、来源筛选；键盘快捷操作。
- **审计：** 所有审核动作写入 MySQL `kg_review_audit`（操作人、时间、前后值、原因），图谱边保留 `review_status` 与 `reviewed_by`。
- **工作量估算：** P2 抽检 500–800 条边，约 2–3 人日；P5 回归抽检 200 条，约 0.5 人日。

### 5.7 增量更新与幂等重建

- **变更检测：** 对每个源文件计算 `hash(raw_content + parser_version + extractor_version + ontology_version)`；任一变化触发该文档范围重算。
- **影响范围：** 文档 → 章节 → 片段 → 该文档贡献的边；共享实体（如 `Package`、`Node`）保留，仅重算其关联边。
- **写入策略：** 按 `document_id` 删除旧边（保留被其他文档引用的共享节点），再批量 upsert 新边；所有新元素打 `build_id`。
- **快照与回滚：** 每次构建生成 `kg-YYYYMMDD-N` 快照；在线服务按 `KG_BUILD_ID` 读取；回滚切换配置即可。
- **灾备：** 图谱可由「原始语料 + 抽取器 + 本体」全量确定性重建，这是主恢复手段；Neo4j Community 无在线备份，辅以离线 `dump/load`。
- **验证：** 重建两次比对节点/边计数与内容哈希；增量更新后跑 10 条回归问题。

### 5.8 成本与耗时估算

| 阶段 | 估算 | 说明 |
| --- | --- | --- |
| 规则抽取（changelog + issue + 章节） | < 10 分钟 | 纯本地解析 |
| LLM 抽取（文档正文） | 约 8,000–10,000 片段；1–3 小时 | 并发 4–8；按内容哈希缓存；token 约 12–15M 输入 / 2.5–3.5M 输出，费用按所选模型单价核算 |
| 实体消歧与校验 | < 10 分钟 | 本地词典 + 规则 |
| Neo4j 批量导入 | < 5 分钟 | 2.5 万–3.5 万节点、6 万–12 万边 |
| 人工审核 | 2–3 人日 | 抽检 500–800 条边 |
| 全量构建目标 | ≤ 4 小时 | 含 LLM 重试与限流等待 |

> 建议 P1 先用 412 条小库跑通全链路，实测单条 token 与耗时，再乘全量系数，避免直接在全量上试错。

---

## 6. 存储与检索

### 6.1 图数据库选型

| 候选 | 许可证 | 查询语言 | 部署/运维 | 集群/权限 | 适配判断 |
| --- | --- | --- | --- | --- | --- |
| **Neo4j 5 Community** | GPLv3 | Cypher | 单机 Docker 简单，生态成熟 | 单库、无细粒度 RBAC | **P1–P4 试点推荐**；以独立服务通过 Bolt 访问，不修改/分发其代码 |
| Neo4j Enterprise | 商业许可 | Cypher | 成熟 | 集群、RBAC、在线备份 | 商业交付且需要权限/集群时评估 |
| NebulaGraph | Apache-2.0 | nGQL | 分布式，运维复杂度较高 | 集群、权限 | 长期替代候选；v1 数据量用不上分布式 |
| TuGraph | Apache-2.0 | Cypher 兼容 | 单机/分布式 | 有权限体系 | 国产化替代候选，生态较新 |
| HugeGraph | Apache-2.0 | Gremlin | 单机/分布式 | 有权限 | 若团队偏好 Gremlin 可评估 |
| PostgreSQL + AGE | Apache-2.0 | openCypher | 复用现有 DB 运维 | 依赖 PG | 不想新增组件时的保守方案；图查询性能与生态弱于专用库 |

**建议：** P1–P4 使用 Neo4j 5 Community，原因：Cypher 成熟、路径查询表达力强、Docker 单机部署快、资料多，适合 3 万节点/10 万边规模。同时在代码中抽象 `GraphRepository` 接口，Cypher 模板集中在 `store/templates`，为后续切换 NebulaGraph/TuGraph 留出口。

**许可提示：** Neo4j Community 为 GPLv3。以独立服务方式通过 Bolt 访问、不修改也不分发其源码，通常不触发对外源码义务；但若未来把数据库随软件一起打包分发，需法务评估，或改用 Apache-2.0 图库 / 采购 Enterprise。**软著提交的源程序不得包含 Neo4j 源码。**

### 6.2 图 Schema 与索引

- 约束：`:Entity(id)` 唯一；`:Chunk(id)` 唯一；`:ReleaseVersion(package, version)` 唯一。
- 索引：`Entity(name)`、`Entity(symbol)`、`Entity(fqn)`、`Entity(normalized_name)`；全文索引 `entity_name_ft`（name + aliases）；关系属性索引 `distro`、`build_id`。
- 公共标签：所有实体带 `:Entity`，同时带具体标签（如 `:Parameter`）；便于统一约束与按类型查询。
- 读路径：查询服务使用 `session.execute_read`，只执行模板化 Cypher；写路径只在离线构建服务，使用独立连接与凭据。
- 超时与限制：所有查询带 `timeout`、`LIMIT`、最大跳数；禁止无界变长路径（`*` 必须带上限，如 `*1..2`）。

### 6.3 查询理解与路由

| 意图 | 触发信号 | 图谱模板 | 向量角色 |
| --- | --- | --- | --- |
| `version_change` | 「哪个版本移除/新增/改名」「deprecated」「removed in」+ 版本号 | 变更边 + `HAS_RELEASE` + 证据 | 补充文档段落 |
| `error_diagnosis` | 错误符号、日志片段、「报错/原因/修复」 | `ErrorSymbol → Symptom → Issue → PR → ReleaseVersion` | 召回 issue/评论原文 |
| `config_howto` | 参数名、节点名、插件名、「怎么配置」 | `Node/Plugin -[HAS_PARAMETER]-> Parameter` + 文档章节 | 召回教程与示例 |
| `dependency_impact` | 包名、「依赖/影响/被谁用」 | `DEPENDS_ON` 1–2 跳（正反向） | 召回依赖说明段落 |
| `concept_explain` | 「是什么/区别/原理」 | `Concept -[RELATED_TO]-> Concept` + `DOCUMENTS` 章节 | 召回概念段落 |
| `doc_lookup` | 章节名、命令、launch 文件 | `Command -[USES]-> Node/Package` + 章节 | 召回原文 |
| `unknown / ambiguous` | 无实体、实体歧义、置信度低 | 不查或澄清 | 低置信召回；不足则拒答 |

**路由原则：** 规则优先（关键词 + 符号模式 + 实体类型），LLM 仅作为兜底分类器（可选，失败不影响主链路）；路由结果与置信度写入 trace，便于评测。

### 6.4 子图检索与路径打分

**检索模式：**

1. **实体锚定子图**：以链接到的实体为起点，按允许的关系类型与方向扩展 1–2 跳，按边置信度、证据数、时间排序，返回子图与路径。
2. **模板查询**：针对 6 类意图预置参数化 Cypher，返回结构化事实（路径 + 版本 + 证据 ID）。
3. **路径查询**：两实体间最短路径（≤ 4–5 跳），用于「报错→修复」类问题；返回路径与每跳证据。
4. **变更对比**：同一实体在不同发行版/版本的 `INTRODUCED_IN` / `REMOVED_IN` 对比，用于「某版本是否存在」。

**路径打分（设计）：**

```
path_score = Π(edge.confidence × edge.authority × edge.recency) × 0.85^(hops-1)
```

- `authority`：官方文档 1.0、changelog 0.95、issue 0.8、comment 0.6。
- `recency`：默认 1.0；对「最近变更」类查询按时间衰减。
- 精确符号命中 × 1.3；版本匹配 × 1.2。
- 返回前做长度惩罚与去重；单次最多 5 条路径、20 条事实。

### 6.5 图谱与向量融合

- **并行召回**：图谱与向量同时发起，各自预算（图 800 ms / 向量 1.2 s），任一超时不影响另一路。
- **证据关联**：图谱事实带 `evidence` Chunk ID；向量结果带 Chunk ID；按 ID 合并去重，保证同一证据不重复进入上下文。
- **融合排序**：使用 RRF（Reciprocal Rank Fusion，k=60）合并「图谱事实列表」与「向量片段列表」，避免两类分数不可比的问题；再叠加符号精确命中与版本匹配加成。
- **上下文预算**：默认 6–8 条事实 + 4–6 条原文片段，总 token 上限可配（建议 4,000）；超出按分数截断。
- **精排**：默认关闭；如开启，仅对原文片段做 CrossEncoder，事实保持结构顺序。

### 6.6 证据契约 v2（设计示意）

```json
{
  "request_id": "req_20261223_0001",
  "mode": "hybrid",
  "degraded": false,
  "entities": [
    {"id": "ent:err:ros2:TF_OLD_DATA", "type": "ErrorSymbol", "confidence": 0.98}
  ],
  "intent": "error_diagnosis",
  "facts": [
    {
      "path": ["ent:err:ros2:TF_OLD_DATA", "MANIFESTS_AS", "ent:symptom:ros2:robot_pose_jump"],
      "text": "TF_OLD_DATA 通常表现为机器人位姿跳变",
      "version": "jazzy",
      "confidence": 0.82,
      "evidence": ["docs:jazzy:24eb40e14ecb555c"],
      "source_url": "https://github.com/ros-navigation/navigation2/issues/6759"
    }
  ],
  "passages": [
    {
      "chunk_id": "docs:jazzy:24eb40e14ecb555c",
      "text": "...",
      "score": 0.72,
      "source": "jazzy/source/...",
      "section": "Concepts > TF2",
      "distro": "jazzy"
    }
  ],
  "trace": {
    "entity_ms": 12,
    "graph_ms": 45,
    "vector_ms": 420,
    "fusion_ms": 3,
    "cypher_template": "error_chain_v1"
  }
}
```

> 该契约与 `docs/RAG-RAI_技术报告.md` §9.2 的证据契约方向一致，并补充图谱事实、降级标记与分阶段耗时，便于 RAI 工具与前端复用。

### 6.7 生成与引用

**Prompt 结构（设计）：**

1. 系统规则：只使用给定证据；区分官方文档、changelog、issue/评论；必须标注版本与来源；证据不足明确说不知道；不编造命令或修复步骤。
2. 结构化事实：按路径列出，带 `[F1]`、`[F2]` 编号、版本与证据链接。
3. 原文片段：按 `[P1]`、`[P2]` 编号。
4. 用户问题与输出格式要求：结论 + 依据 + 版本说明 + 来源列表。

**回答规则：**

- 版本敏感问题必须写明「在 controller_manager 6.13.0 移除」或「jazzy 文档说明」，不把包版本偷换成发行版。
- 报错类问题优先给「可能原因 + 证据 + 修复版本/PR」，不保证唯一原因。
- 无事实且无高置信片段时拒答，并说明缺少哪类证据。
- 引用列表必须可点击回原文；每条引用对应 Chunk ID。

### 6.8 降级与缓存

| 故障/场景 | 行为 | 用户可见 |
| --- | --- | --- |
| Neo4j 超时/不可用 | 降级为纯向量检索 | `mode=vector`, `degraded=true`，答案仍带原文引用 |
| Milvus 不可用 | 仅用图谱事实，标注「原文暂不可用」 | 事实不足则拒答 |
| LLM 超时/不可用 | 返回模板化摘要（事实 + 原文标题 + 链接） | 不生成自由文本 |
| 实体链接置信度低 | 转向量检索或向用户澄清 | 不强行绑定实体 |
| 图谱快照不一致 | 回退上一 `build_id` | 告警，不暴露内部细节 |

**缓存：**

- 实体链接缓存：`query_hash + distro + ontology_version`，TTL 1 小时。
- 子图缓存：`entity_ids + rel_types + distro + build_id`，TTL 10 分钟。
- 答案缓存：沿用 Redis；`build_id` 变化时失效。
- 所有缓存 key 带 `build_id`，避免新旧图谱混用。

---

## 7. 服务与接口改造

### 7.1 模块划分（新增代码估算）

| 模块 | 职责 | 预估行数 | 阶段 |
| --- | --- | --- | --- |
| `kg/ontology` | 本体定义、约束、版本、校验器 | 400–500 | P1 |
| `kg/extract` | 规则抽取、LLM 抽取、实体消歧、校验 | 1,800–2,200 | P1–P2 |
| `kg/build` | 构建编排、断点续跑、差异更新、快照 | 500–700 | P2 |
| `kg/store` | Neo4j 客户端、Repository、Cypher 模板 | 600–800 | P2–P3 |
| `kg/query` | 实体链接、意图路由、子图/路径、打分、融合 | 900–1,100 | P3–P4 |
| `kg/api` | FastAPI 路由、Schema、鉴权、指标 | 500–700 | P3 |
| `kg/review` | 审核任务、工作台后端、审计 | 300–400 | P3 |
| `eval/kg_eval.py` | gold set 评测、质量报告 | 300–400 | P0/P5 |
| **合计** | | **5,300–6,800** | |

> 现有核心代码约 2,600 行；新增后总量约 7,900–9,300 行，按 50 行/页约 158–186 页，满足软著「前后各 30 页、共 60 页」的提交要求（实际以 P6 代码统计为准）。

### 7.2 新增 API

| 方法 | 路径 | 用途 | 鉴权 | 主要返回 |
| --- | --- | --- | --- | --- |
| GET | `/kg/health` | 进程存活 | 无 | `{status}` |
| GET | `/kg/ready` | Neo4j + 模型 + 快照就绪 | 内部 | `{ready, build_id, checks}` |
| GET | `/kg/stats` | 节点/边计数、构建信息 | 内部 | `{nodes, edges, build_id, ontology_version}` |
| POST | `/kg/link` | 实体链接 | 内部 API Key | `{entities[], alternatives[]}` |
| GET | `/kg/entity/{id}` | 实体详情与 1 跳邻域 | 内部 API Key | `{entity, neighbors}` |
| POST | `/kg/subgraph` | 按实体集合取子图 | 内部 API Key | `{nodes, edges, paths}` |
| POST | `/kg/path` | 两实体间路径 | 内部 API Key | `{paths[]}` |
| POST | `/kg/query` | 图谱问答上下文（事实 + 证据） | 内部 API Key | 证据契约 v2 |
| POST | `/retrieve` | 检索 v2，新增 `mode`（auto/vector/graph/hybrid） | 内部 API Key | 兼容旧字段 + 新字段 |
| POST | `/api/query` | 现有问答入口 | 保持现有 | 原字段 + `citations`、`graph_facts`、`retrieval_mode`、`trace_id` |
| GET/POST | `/kg/review/*` | 审核任务列表、裁决、实体合并 | JWT + RBAC | 审核结果 + 审计 ID |

### 7.3 现有接口兼容策略

- `/retrieve` 与 `/api/query` 保持现有请求参数与核心返回字段（`answer`、`sources` 等）；新增字段为追加式，不删除旧字段。
- 新增 `mode` 参数：`auto`（默认，按意图路由）、`vector`（强制纯向量，用于对照与降级）、`graph`、`hybrid`。
- WebSocket 流式接口：在首 token 前可选推送 `event: evidence`（引用与图谱事实摘要），不改变现有消息格式；客户端不订阅则忽略。
- RAI 工具封装继续调用 `/retrieve`；后续可将 `/kg/query` 作为第二个工具，属于另一条工作线。

### 7.4 配置与密钥

| 配置项 | 说明 | 默认 |
| --- | --- | --- |
| `KG_ENABLED` | 图谱开关（灰度/回退） | `false`（P4 后按环境开启） |
| `KG_NEO4J_URI` / `KG_NEO4J_USER` / `KG_NEO4J_PASSWORD` | 图库连接 | 无默认，必须显式配置 |
| `KG_DEFAULT_DISTRO` | 默认发行版 | `jazzy` |
| `KG_MAX_HOPS` / `KG_QUERY_TIMEOUT_MS` | 查询上限 | `2` / `800` |
| `KG_VECTOR_TIMEOUT_MS` | 向量预算 | `1200` |
| `KG_FUSION_K` | RRF 常数 | `60` |
| `KG_BUILD_ID` | 当前服务快照 | 由部署注入 |
| `KG_LLM_EXTRACT_MODEL` | 离线抽取模型 | 显式配置 |
| `API_KEY` | 内部接口鉴权 | 无默认，启动时校验缺失即失败 |

**安全整改：** 删除 `config.py`、`config.ini`、`docker-compose.yml` 中的真实 DashScope Key，改为环境变量注入；轮换已泄露密钥；仓库加入 `.env` 忽略规则与密钥扫描（如 gitleaks）到提交前检查。

### 7.5 可观测性

- **指标（Prometheus 风格）：** `kg_query_total{intent,mode,degraded}`、`kg_stage_latency_ms{stage}`、`kg_entity_link_confidence` 直方图、`kg_cypher_latency_ms{template}`、`kg_fallback_total{reason}`、`kg_review_queue_depth`、`kg_graph_nodes{label}`、`kg_graph_edges{type}`、`kg_build_duration_s`。
- **日志：** JSON 结构化，带 `trace_id`、`request_id`、`intent`、实体 ID、模板名、分阶段耗时、是否降级；不记录用户敏感输入全文（可哈希）。
- **追踪：** 一次请求贯穿「链接 → 图查询 → 向量查询 → 融合 → 生成」，每段耗时可在响应 `trace` 与日志中对照。
- **告警：** 检索段 p95 超阈值、降级率 > 5%、图库连接失败、构建失败、审核积压超阈值。

### 7.6 安全与权限

- **网络：** Neo4j / Milvus / MySQL / Redis 只绑定 `127.0.0.1`；API 8081 仅在需要时对虚拟机网段放行；禁止把数据库端口暴露给虚拟机。
- **鉴权：** 内部接口使用 API Key（Header）；审核控制台使用 JWT + 角色（admin / reviewer / viewer）；按角色限制审核、合并、导出操作。
- **查询安全：** 只执行参数化模板；禁止字符串拼接 Cypher；`execute_read` 只读会话；跳数、返回条数、超时硬上限；如未来引入 LLM 生成 Cypher，必须做标签/关系白名单与 AST 校验，v1 不启用。
- **审计：** 审核裁决、实体合并、图谱构建、权限变更写入审计表；保留操作人、时间、前后值。
- **依赖：** 固定版本、`pip check`、许可证清单；不把 GPL 代码复制进自有源码。

### 7.7 测试策略

| 类型 | 内容 | 门槛 |
| --- | --- | --- |
| 单元测试 | 解析器、抽取规则、消歧负例、打分函数 | 核心模块覆盖率 ≥ 70% |
| 契约测试 | `/kg/*`、`/retrieve`、`/api/query` 字段兼容 | 全部通过 |
| 黄金集回归 | 80 题 gold set，实体/路径/证据/答案 | 不低于基线，不退化 |
| 确定性测试 | 同语料重建两次比对计数与哈希 | 100% 一致 |
| 故障注入 | 停 Neo4j / Milvus、LLM 超时、慢查询 | 降级符合矩阵 |
| 负载测试 | 20 并发查询、1 小时浸泡 | p95 达标、无内存泄漏 |
| 安全测试 | 密钥扫描、鉴权、Cypher 注入、越权 | 无高危 |

---

## 8. 评测体系

### 8.1 评测集构建

| 意图 | 题量 | 来源 | 标注字段 |
| --- | --- | --- | --- |
| 版本变更 | 15 | changelog + 文档迁移说明 | 实体、版本、期望边、证据片段 |
| 报错诊断 | 15 | issue + 评论 + 错误码目录 | 错误符号、症状、期望路径、证据 |
| 配置/用法 | 15 | 文档教程 + 参数表 | 节点/插件/参数、期望章节 |
| 依赖影响 | 10 | 包文档 + changelog | 包、依赖闭包、证据 |
| 概念解释 | 10 | 文档 Concepts | 概念、相关章节 |
| 文档定位/命令 | 5 | 文档 + launch | 命令、章节、证据 |
| 未知/歧义 | 10 | 人工构造 | 期望行为（拒答/澄清） |
| **合计** | **80** | | 其中 20 题作为 holdout，不参与调参 |

**构建方法：**

- P0 先做 40 题 v0（每类 5–8 题），用于建立向量基线；P5 扩到 80 题并冻结。
- 每题必须有「人工可核对依据」（原文片段 ID、issue 链接或 changelog 行）；没有依据的题不进集。
- 标注「期望行为」：回答 / 澄清 / 拒答；拒答题不计入召回分母。
- 保留 holdout 20 题，避免调参过拟合；最终评测由未参与开发的人盲评 30%。

### 8.2 指标

| 指标 | 定义 | 目标 |
| --- | --- | --- |
| 实体链接 F1 | 链接结果与 gold 实体的 P/R/F1 | ≥ 0.90 |
| 路径召回率 | 期望路径边被返回路径覆盖的比例（top-5） | ≥ 0.85 |
| 证据召回率 | gold 证据片段出现在 top-10 的比例 | ≥ 0.90 |
| 答案正确率 | 人工 0/1/2 评分（0 错、1 部分、2 正确） | 版本/报错类较基线 +15pp |
| 引用准确率 | 引用片段确实支持该句的比例 | ≥ 95% |
| 拒答准确率 | 无证据题正确拒答 / 全部无证据题 | ≥ 90% |
| 检索段 p95 | 含查询编码、图查询、向量检索、融合，不含 LLM | ≤ 2.0 s |
| 图谱查询 p95 | 单次 Cypher 执行 | ≤ 150 ms |
| 构建指标 | 全量耗时、增量耗时、证据覆盖率、准确率抽检 | 见 5.5 与 2.5 |

### 8.3 实验设计

| 组 | 配置 | 用途 |
| --- | --- | --- |
| B0 | 现有向量 RAG（`ros2_small_v1` / 全量集合） | 基线 |
| B1 | 仅图谱（模板 + 路径） | 验证图谱独立价值与边界 |
| B2 | 图谱 + 向量融合（本方案） | 目标系统 |
| B3（可选） | B2 + rerank | 评估精排增量与成本 |

**控制变量：** 同一 LLM、同一温度（0）、同一 top_k 预算、同一 prompt 框架、同一评测集；每组跑 3 次取均值；人工盲评 30% 样本；记录 token 成本与延迟。

### 8.4 验收与失败处理

- 若 B2 在版本/报错类提升 < 10pp：先检查实体链接与路径召回，再检查证据融合；不盲目扩大图谱。
- 若 B2 在配置/概念类下降 > 2pp：检查图谱事实是否挤占原文上下文，调整融合预算。
- 若引用准确率 < 95%：收紧生成规则，要求逐句引用，必要时后置校验。
- 若图谱查询 p95 超标：减少跳数/边类型、加索引、预计算高频模板。

---

## 9. 实施路线图

### 9.1 阶段总览

| 阶段 | 目标 | 关键任务 | 交付物 | 准出条件 | 工期（人日） |
| --- | --- | --- | --- | --- | --- |
| P0 | 基线与数据修补 | 清理密钥；修 `distros`/Nav2 标题；补错误码目录；建 40 题 v0；跑向量基线 | 基线报告、数据修补清单、40 题 | 基线指标可复现；P0 问题关闭 | 4–6 |
| P1 | 本体与试点图谱 | 本体 v1.0；3 个试点子图（changelog 链、报错链、参数变更）；小库跑通抽取 | 本体文件、试点图谱、试点报告 | 20 题试点中 ≥ 15 题有正确路径与证据 | 5–8 |
| P2 | 全量构建流水线 | 规则/LLM 抽取、消歧、校验、审核、导入；全量 14,268 片段 | 全量图谱、质量报告、审核记录 | 质量门禁全部达标；重建确定 | 10–15 |
| P3 | 图谱服务与 API | Neo4j Repository、FastAPI、鉴权、指标、审核工作台 | 服务镜像、API 文档、控制台 | 契约测试通过；p95 达标 | 5–8 |
| P4 | 混合检索与生成 | 实体链接、意图路由、并行召回、RRF、证据契约 v2、降级 | 混合问答链路 | B2 达标；降级矩阵验证 | 8–12 |
| P5 | 评测加固与验收 | 80 题评测、故障注入、负载、安全、运维手册 | 评测报告、验收报告、运维手册 | 成功标准全部达成或有解释 | 5–8 |
| P6 | 软著材料 | 代码清理、页眉页码、说明书、申请表、一致性核对 | 软著提交包 | 材料一致、可提交 | 3–5 |
| **合计** | | | | | **40–62** |

> 假设：1 名全栈/算法工程师，已有开发环境与模型；不含数据标注外包、采购审批与等待时间。若 2 人并行（一人数据/抽取，一人服务/评测），可压缩到 4–6 周。

### 9.2 关键路径与依赖

```
P0 ──► P1 ──► P2 ──► P3 ──► P4 ──► P5 ──► P6
 │             │       │
 │             └───────┴──► 可并行：P3 的服务骨架可在 P2 后期启动
 └──► 评测脚本与 gold set 在 P0 建立，P5 只扩展与回归
```

- P2 是最重阶段，建议先用 412 条小库跑通再全量，避免在错误本体/抽取器上烧 token。
- P3 可在 P2 后期并行，接口先按证据契约 v2 定型，避免 P4 返工。
- P5 的验收数据必须来自冻结的 80 题与 holdout，不接受「演示几个问题」。

### 9.3 里程碑

| 里程碑 | 时点 | 判定 |
| --- | --- | --- |
| M0 基线冻结 | P0 结束 | 向量基线数字、40 题、数据修补完成 |
| M1 试点图谱 | P1 结束 | 3 个试点子图可回答 CQ1/CQ2/CQ5 |
| M2 全量图谱 | P2 结束 | 质量门禁通过、可重建 |
| M3 图谱服务 | P3 结束 | `/kg/*` 可用、审核控制台可用 |
| M4 混合问答验收 | P5 结束 | B2 达标、降级与安全通过 |
| M5 软著提交 | P6 结束 | 材料提交 |

### 9.4 团队与分工

| 角色 | 职责 | 最小配置 |
| --- | --- | --- |
| 后端/检索工程师 | 本体、抽取、图查询、融合、API | 1 人（必需） |
| 数据/评测工程师 | 语料修补、gold set、评测、质量报告 | 0.5 人（可由后端兼） |
| 前端 | 审核控制台、引用展示 | 0.3 人（P3 短期） |
| 测试/运维 | 故障注入、负载、部署、监控 | 0.3 人（P5） |
| 知识产权 | 软著材料核对、合规 | 0.2 人（P6） |

---

## 10. 资源与成本

### 10.1 人力

| 阶段 | 人日（低） | 人日（高） | 主要投入 |
| --- | --- | --- | --- |
| P0 | 4 | 6 | 数据修补、评测集、基线 |
| P1 | 5 | 8 | 本体、试点抽取 |
| P2 | 10 | 15 | 全量抽取、审核、导入 |
| P3 | 5 | 8 | 服务、审核台、指标 |
| P4 | 8 | 12 | 链接、路由、融合、降级 |
| P5 | 5 | 8 | 评测、加固、文档 |
| P6 | 3 | 5 | 软著材料 |
| 合计 | 40 | 62 | |

### 10.2 运行资源

| 资源 | 现状 | 建议 | 说明 |
| --- | --- | --- | --- |
| 内存 | 16 GB | **32 GB**（P2 起） | 现有模型常驻 6–8 GB + Milvus + Neo4j + MySQL/Redis，16 GB 余量过小 |
| Neo4j 堆 | — | 1 GB | `server.memory.heap.max_size=1g` |
| Neo4j page cache | — | 512 MB–1 GB | 3 万节点/10 万边足够 |
| 磁盘 | 70 GB 可用 | 保留 ≥ 10 GB | 图谱 200–500 MB；快照与日志另计 |
| 模型加载 | 启动加载全部 | 按需懒加载 | 在线只加载 BGE-M3；reranker 默认关闭；抽取模型离线使用 |
| GPU | 无 | 可选 | CPU 可跑通；GPU 可加速编码与抽取，但不是 v1 必需 |

### 10.3 LLM 成本

- **离线抽取：** 约 8,000–10,000 个文档片段 ×（1,200–1,800 输入 + 250–400 输出 token）≈ 12–15M 输入 / 2.5–3.5M 输出；按所选模型单价核算。先做 500 条试点实测单条 token，再乘总量。
- **在线问答：** 相比纯向量，增加约 300–600 token 的图谱事实上下文，成本增加约 10–20%；通过上下文预算与缓存控制。
- **优化：** 按内容哈希缓存抽取结果；规则能覆盖的不送 LLM；低置信才进审核；批处理与限流避免重试浪费。

### 10.4 其他

- 软著登记费按中国版权保护中心现行公示执行；如委托代理机构，服务费另计。
- 硬件升级（内存）与可选 GPU 属于一次性投入，按实际采购价核算。
- 人工审核 2–3 人日、评测标注 2–3 人日已计入 P2/P5 工期。

---

## 11. 风险与应对

| 编号 | 风险 | 概率 | 影响 | 应对 | 触发信号 |
| --- | --- | --- | --- | --- | --- |
| R1 | LLM 抽取幻觉污染图谱 | 高 | 高 | 规则优先；schema 约束；引文反查；置信度阈值；人工审核；质量门禁 | 抽检准确率 < 90% |
| R2 | 实体消歧错误（同名包/节点、相似错误码） | 中 | 高 | 类型命名空间；负例表；阻断键；抽检；合并需审核 | 重复率 > 2% |
| R3 | 包版本与发行版语义错配 | 中 | 高 | 分层建模；无可靠映射只答包版本；`SHIPPED_IN` 需证据 | 用户反馈版本答错 |
| R4 | 数据缺口（错误码、issue 覆盖） | 高 | 中 | P0 补错误码目录；可选扩 issue；明确覆盖边界，不编造 | 报错类题命中率低 |
| R5 | 16 GB 内存不足 | 中 | 中 | 限制 Neo4j 内存；模型懒加载；离线构建；建议 32 GB | OOM、频繁换页 |
| R6 | 图查询扇出大/延迟高 | 中 | 中 | 限制跳数与边类型；模板化；索引；超时；缓存 | 图查询 p95 > 150 ms |
| R7 | 范围蔓延（想抽全领域） | 高 | 中 | 以 8 个 CQ 为边界；v1 只做 6 类意图；MoveIt2 留 v1.1 | 需求新增但无 CQ 支撑 |
| R8 | 评测集过拟合 | 中 | 中 | 20 题 holdout；盲评；定期换题；不把测试题用于调参 | 线上与评测差距大 |
| R9 | 软著材料不一致/代码量不足 | 低 | 中 | 统一名称版本；提前用 cloc 统计；页眉页码模板 | 材料核对不通过 |
| R10 | 开源许可/商标合规 | 低 | 中 | Neo4j 独立服务不修改不分发；数据 CC-BY-4.0 署名；第三方清单；ROS 2 仅描述性使用 | 法务/审查提出异议 |
| R11 | 工期延误 | 中 | 中 | 试点先行；阶段准出；P3/P4 可并行；预留 20% 缓冲 | 阶段延期 > 1 周 |

---

## 12. 软著申请规划

### 12.1 软件命名与版本

**建议名称（三选一，最终以申请表为准，所有材料必须完全一致）：**

1. 《ROS 2 技术文档知识图谱问答系统 V1.0》
2. 《基于知识图谱与向量混合检索的机器人技术文档问答系统 V1.0》
3. 《ROS 2 智能诊断知识图谱检索软件 V1.0》

**注意：**

- ROS 2 是 Open Robotics 的商标，名称中仅作描述性使用，不暗示官方背书；如担心商标审查，优先选第 2 个。
- 版本号统一 `V1.0`；源程序页眉、说明书封面、申请表、截图标题必须一致。
- 软件全称一旦提交不要中途更改；简称可另设（如「ROS2-KGQA」）。

### 12.2 材料清单

| 材料 | 要求 | 负责人 | 时点 |
| --- | --- | --- | --- |
| 申请表 | 中国版权保护中心线上填写；软件名称、版本、功能、技术特点、开发环境 | 项目负责人 | P6 |
| 源程序 | 前、后各连续 30 页，共 60 页；每页不少于 50 行；页眉软件全称 + 版本号，页码右上；不足 60 页全部提交 | 后端 | P6 |
| 文档 | 任一种文档前、后各连续 30 页，共 60 页；每页不少于 30 行；通常为用户手册/设计说明书 | 后端 + 前端 | P6 |
| 身份证明 | 个人身份证或单位营业执照 | 申请人 | P6 |
| 权利归属证明 | 委托开发/合作开发/职务作品按需提供 | 申请人 | P6 |

> 以上依据国家版权局《计算机软件著作权登记办法》及中国版权保护中心「所需文件」说明；提交前以官网当期要求为准。

### 12.3 代码量规划

| 模块 | 内容 | 预估行数 | 来源 |
| --- | --- | --- | --- |
| 现有数据与检索 | fetch / build / ingest / retrieve + 现有框架核心 | ~2,600 | 已有 |
| 本体与 schema | 标签、关系、属性、约束、版本迁移 | 400–500 | 新增 |
| 抽取与消歧 | 规则、LLM 抽取、实体链接、校验 | 1,800–2,200 | 新增 |
| 构建编排与快照 | 构建流程、断点续跑、差异更新、快照回滚 | 500–700 | 新增 |
| 图谱存储与查询 | Repository、Cypher 模板、路径打分 | 600–800 | 新增 |
| 混合检索与编排 | 意图路由、并行召回、RRF、证据契约 | 900–1,100 | 新增 |
| 服务与审核 | FastAPI、鉴权、审核工作流、指标 | 800–1,000 | 新增 |
| 评测与工具 | gold set、质量报告、脚本 | 300–400 | 新增 |
| **合计** | | **7,900–9,300** | |

**提交页选择建议：**

- 前 30 页：入口、配置、本体定义、数据接入与核心检索（体现代码结构与领域逻辑）。
- 后 30 页：图谱抽取、查询、融合、服务核心（体现新增价值）。
- 不要把自动生成代码、第三方库、空行、注释堆砌进提交页；每页 50 行需为有效代码行。
- 提交前用 `cloc` 统计并记录，确保总行数 ≥ 3,000（60 页 × 50 行），实际预计 8,000+。

### 12.4 说明书结构（60 页，每页 ≥ 30 行）

1. 概述：背景、目标、适用对象、术语。
2. 运行环境：硬件（CPU/内存/磁盘）、操作系统、Python、Milvus、Neo4j、MySQL、Redis、模型。
3. 系统架构：分层图、离线构建链路、在线查询链路、模块清单。
4. 功能模块：数据接入、本体管理、图谱构建、图谱检索、混合问答、审核控制台、评测与报表。
5. 操作说明：安装部署、建图、查询、审核、导出、故障降级。
6. 技术特点：版本感知本体、证据可溯抽取、图谱-向量融合、可降级可重建、评测治理。
7. 典型场景：6 类查询各 1 个截图示例（版本变更、报错诊断、配置、依赖、概念、拒答）。
8. 性能与指标：检索延迟、构建耗时、评测结果（用实测数字，不写估算）。
9. 附录：术语表、错误码、参考来源。

**截图要求：** 审核控制台、问答页面（带引用与图谱路径）、评测报告；截图中的软件名称与版本号与申请表一致；不出现真实 API Key。

### 12.5 技术特点/创新点表述（用于申请表与说明书）

1. **版本感知的领域本体**：将 `Distro`、`Package`、`ReleaseVersion` 分层建模，变更断言绑定版本与证据，避免跨发行版答案混淆。
2. **证据可溯的图谱构建**：规则优先、LLM 受控，边级证据片段与置信度，人工审核与质量门禁，保证图谱可解释、可审计。
3. **图谱-向量混合检索**：实体链接 + 模板化子图/路径查询 + 向量混合召回 + RRF 融合 + 统一证据契约，兼顾结构化推理与原文语义。
4. **可降级、可重建的工程架构**：图谱可全量幂等重建，在线故障自动降级纯向量，`build_id` 快照回滚，适合企业运维。
5. **评测与治理闭环**：版本化本体、质量门禁、80 题评测集、三组对照实验、审核审计，形成可持续迭代的知识治理流程。

### 12.6 合规与清理

- **密钥：** 提交前清除代码、配置、截图、日志中的真实 API Key；轮换密钥；仓库启用密钥扫描。
- **第三方代码：** 提交页不包含 FastAPI、PyMilvus、Neo4j 驱动、模型代码等第三方源码；在说明书中列为依赖。
- **数据许可：** ROS 2 文档为 CC-BY-4.0，说明书与文档中保留署名与来源链接；Nav2 文档/issue 保留 GitHub 链接；模型许可以各自仓库 LICENSE 为准。
- **Neo4j 许可：** 作为独立服务通过 Bolt 访问；不修改、不复制其源码；如未来随软件分发，改用 Apache-2.0 图库或采购商业许可。
- **商标：** ROS 2 仅作描述性使用，不暗示官方认证。
- **原创性：** 新增模块为自主编写；现有 `edu_rag` 代码如复用，需确认权属清晰、无第三方代码混入。

### 12.7 时间安排

| 时点 | 动作 |
| --- | --- |
| P5 结束前 2 周 | 开始整理代码目录、页眉模板、截图清单 |
| P5 结束 | 冻结功能与评测报告；跑 `cloc` 统计 |
| P6 第 1 周 | 生成源程序 PDF（前后 30 页）、说明书初稿、申请表信息 |
| P6 第 2 周 | 一致性核对（名称/版本/页眉/页码/截图）、内部评审、提交 |
| 提交后 | 按中国版权保护中心当期审查周期跟进补正；预留 30–60 个工作日缓冲 |

---

## 13. 待决策事项

| 编号 | 决策 | 选项 | 建议 | 截止 |
| --- | --- | --- | --- | --- |
| D1 | 图数据库 | Neo4j Community / Neo4j Enterprise / NebulaGraph / TuGraph / PG+AGE | P1–P4 用 Neo4j Community；抽象 Repository；商业交付前复评 | P1 开始前 |
| D2 | 图谱范围 | ROS 2 core + Nav2 + ros2_control changelog / 加 MoveIt2 | v1 只做前者；MoveIt2 留 v1.1 | P1 开始前 |
| D3 | LLM 抽取预算与模型 | 商用 API 中档 / 高档 / 本地模型 | 先用中档做 500 条试点测 token 与准确率，再定 | P1 第 1 周 |
| D4 | 审核控制台 | 轻量 Web / CLI 审核 | 做轻量 Web（企业级 + 软著截图需要） | P2 开始前 |
| D5 | 部署内存 | 16 GB 现状 / 升级 32 GB | P2 起升级 32 GB；否则限制 Neo4j 堆并关闭 reranker | P1 结束前 |
| D6 | 软著申请主体与名称 | 个人 / 单位；三个候选名 | 先定主体与名称，P6 不再改 | P3 结束前 |
| D7 | 评测集规模 | 80 题（20 holdout）/ 120 题 | 80 题足够验证；后续按需扩 | P0 结束前 |
| D8 | 是否保留旧 `edu_rag` 在线链路 | 保留不动 / 合并进新服务 | 保留不动，新服务独立；避免回归风险 | P3 开始前 |

---

## 14. 附录

### A. 术语表

| 术语 | 含义 |
| --- | --- |
| GraphRAG | 图谱增强检索生成：图谱负责结构与多跳，向量负责原文语义，LLM 负责组织答案 |
| 本体（Ontology） | 领域内实体类型、关系类型、属性与约束的形式化定义 |
| 证据契约 | 检索结果的结构化返回格式，包含事实、原文、引用、版本与耗时 |
| 实体链接 | 把问题中的提及映射到图谱中的规范实体 ID |
| RRF | Reciprocal Rank Fusion，按排名融合多路召回结果 |
| `build_id` | 一次图谱构建的快照标识，用于灰度、回滚与缓存隔离 |
| CQ | Competency Question，能力问题，用于驱动本体设计 |
| 包版本 / 发行版 | `controller_manager 6.13.0` 是包版本；`jazzy` 是发行版，二者不可混为一谈 |

### B. 参考依据

**仓库内：**

- `ROS2_data/README.md`：数据源、规模、语料字段、已知缺口
- `ROS2_data/retrieve_ros2.py`：版本过滤、符号加权、混合检索现状
- `ROS2_data/ingest_ros2.py`：Milvus schema 与索引
- `docs/RAG-RAI_技术报告.md`：架构分层、实测性能、问题清单（§8）、证据契约（§9.2）
- `docs/简历_ROS2技术文档检索系统.md`：数据规模、组件对应关系
- `RAI_RAG_TODO.md`：RAI 接入边界与阶段任务
- `eval/recall_eval.py`：现有评测脚本

**外部：**

- 国家版权局《计算机软件著作权登记办法》及中国版权保护中心「所需文件」说明（源程序/文档前后各 30 页、每页行数要求）
- Neo4j 官方许可说明（Community Edition 为 GPLv3，Enterprise 为商业许可）
- ROS 2 文档许可（CC-BY-4.0）与 Nav2 仓库许可

### C. 本稿不做的事

- 不修改 `ROS2_data`、`edu_rag`、`eval` 下任何代码与配置。
- 不写入 Milvus / MySQL / Redis，不安装依赖，不创建集合，不启动/停止服务。
- 不生成或修改图谱数据；文中节点/边数量均为规划估算，需 P2 实测校准。

### D. 文档变更记录

| 版本 | 日期 | 变更 | 状态 |
| --- | --- | --- | --- |
| V1.0 | 2026-12-23 | 初版：现状评估、目标架构、本体设计、构建流水线、检索融合、服务改造、评测、路线图、资源、风险、软著规划 | 待评审 |
