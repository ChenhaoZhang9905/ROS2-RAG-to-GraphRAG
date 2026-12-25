# ROS2-RAG-to-GraphRAG

[![CI](https://github.com/ChenhaoZhang9905/ROS2-RAG-to-GraphRAG/actions/workflows/ci.yml/badge.svg)](https://github.com/ChenhaoZhang9905/ROS2-RAG-to-GraphRAG/actions/workflows/ci.yml)

面向 ROS 2 技术文档与报错诊断的 RAG 系统。当前已实现 **Milvus 向量检索 + 意图识别 + 问题改写**，以及 **规则抽取的版本感知知识图谱（M0/M1/M2）与图谱-向量混合检索**；LLM 抽取（kg_v2）与 GraphRAG C 为实验性试点，未接入在线链路。完整升级方案见 [`docs/ROS2_GraphRAG_升级规划_V1.0.md`](docs/ROS2_GraphRAG_升级规划_V1.0.md)。

## 当前能力

- **数据管线**：ROS 2 官方文档（rolling / jazzy / humble，962 个 `.rst`）、Nav2 文档（272 个 `.md`）、36 个包的 changelog（6,149 个 PR 引用）、navigation2 issue 263 条与评论 417 条。
- **语料**：`corpus.jsonl` 27,214 条 → 跨版本去重后 `corpus_slim.jsonl` 14,268 条；主题切片 `corpus_small.jsonl` 412 条。
- **向量检索**：BGE-M3 dense（1024 维）+ sparse 双向量，Milvus `IVF_FLAT` + `SPARSE_INVERTED_INDEX`，`WeightedRanker` 融合；支持发行版、文档类型、issue 状态过滤与符号加权（`TF_OLD_DATA`、`[controller_server]` 等）；可选 BGE-Reranker-Large 精排。
- **查询理解**：规则意图识别（`concept_explain` / `version_change` / `error_diagnosis` / `config_howto` / `dependency_impact` / `doc_lookup` / `unknown`）+ 问题改写（`direct` / `subquery` / `backtracking`；`hyde` 仅在 LLM 路径）；报错、版本类查询强制保留原查询；查询中只出现一个发行版时自动加过滤。
- **评测**：检索功能/过滤/问题集测试，查询理解单元与集成测试。
- **规划**：GraphRAG 升级规划（领域本体、图谱构建流水线、图谱检索与融合、证据契约、评测、软著规划）。

## 目录结构

```
ROS2_data/
├── fetch_docs.py / fetch_nav2.py / fetch_changelogs.py / fetch_issues.py   # 数据拉取
├── build_corpus.py / slim_corpus.py / build_small.py                      # 语料构建
├── ingest_ros2.py / retrieve_ros2.py                                      # 入库与检索
├── understanding/                                                         # 意图识别 + 问题改写
│   ├── intent.py / rewriter.py / prompts.py / pipeline.py
├── docs/ / changelogs/ / issues/                                          # 原始语料
├── corpus.jsonl / corpus_slim.jsonl / corpus_small.jsonl                  # 统一语料
└── README.md
eval/
├── test_retrieval.py / questions_small.json / results_2026-12-23.json     # 检索测试
└── test_understanding.py                                                  # 查询理解测试
docs/
├── ROS2_GraphRAG_升级规划_V1.0.md
├── ROS2_检索测试报告_2026-12-23.md
└── 简历_ROS2技术文档检索系统.md
models/                                                                    # 不提交，需自行下载
```

## 环境要求

- Python 3.10
- Milvus 2.4+（默认 `http://localhost:19530`，数据库 `itcast09`）
- 内存建议 16 GB 以上；纯 CPU 可运行（BGE-M3 加载约 10–13 s）
- 模型不随仓库提交：`models/bge-m3`、`models/bge-reranker-large`

## 快速开始

### 1. 安装依赖

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

> PyTorch 为 CPU 版时可使用官方 CPU wheel 源；版本以 `requirements.txt` 为准。

### 2. 准备模型

```bash
huggingface-cli download BAAI/bge-m3 --local-dir models/bge-m3
huggingface-cli download BAAI/bge-reranker-large --local-dir models/bge-reranker-large
```

也可以从已有环境复制：

```bash
mkdir -p models
cp -r /path/to/bge-m3 models/bge-m3
cp -r /path/to/bge-reranker-large models/bge-reranker-large
```

### 3. 启动 Milvus 并构建小库

确保 Milvus 已启动（`localhost:19530`），然后：

```bash
cd ROS2_data
python build_small.py
python ingest_ros2.py --src corpus_small.jsonl --collection ros2_small_v1 --recreate --reset
```

小库 412 条，CPU 编码约 7–9 分钟。`corpus_slim.jsonl` 全量 14,268 条未入库；如需全量，可运行 `python ingest_ros2.py --src corpus_slim.jsonl --collection ros2_diag_v1`（按实测约 1.6 条/秒，需数小时）。

### 4. 检索

```bash
cd ROS2_data

# 默认：意图识别 -> 问题改写 -> 向量检索
python retrieve_ros2.py --query "How are parameters associated with nodes?" \
  --collection ros2_small_v1 --topk 3

# 退回原始检索（基线对比）
python retrieve_ros2.py --query "..." --collection ros2_small_v1 --no-understanding

# 可选 LLM 改写（需配置 LLM_API_KEY 或 DASHSCOPE_API_KEY；未配置自动回退规则）
python retrieve_ros2.py --query "..." --collection ros2_small_v1 --llm-rewrite
```

### 5. 运行测试

```bash
# 项目根目录
python eval/test_retrieval.py
python eval/test_understanding.py
```

两个脚本都会加载 BGE-M3 并连接 Milvus，只读，不写入数据。

## 知识图谱 M0/M1/M2（version_change + error_diagnosis + config_howto）

当前已实现 M0/M1/M2 试点：只用 **规则抽取**（不调 LLM），从 412 条小库中取 changelog / issue / comment / docs 建图：
- M0：`version_change`（changelog 的 Package → ReleaseVersion → PullRequest → 证据）
- M1：`error_diagnosis`（Symptom / ErrorSymbol / Package → Issue → Comment）
- M2：`config_howto`（Parameter / Node / DocSection → Chunk）

```bash
# 1. 启动 Neo4j 5 Community（端口 127.0.0.1:7474 / 7687，默认密码 ros2kg123）
docker compose -f deploy/docker-compose.neo4j.yml up -d

# 2. 规则抽取 -> 导入 -> 导出元数据
python ROS2_data/kg/build/extract_changelog.py
python ROS2_data/kg/build/extract_error.py
python ROS2_data/kg/build/extract_docs.py
python ROS2_data/kg/build/import_neo4j.py --graph ROS2_data/kg_data/m2_graph.json --reset
python ROS2_data/kg/build/export_metadata.py

# 3. 图谱查询（--intent auto 会按意图路由；也可显式指定）
python ROS2_data/kg/query_graph.py --query "controller_interface 2.15.0 remove autodeclare parameters"
python ROS2_data/kg/query_graph.py --query "controller_manager 6.5.0"
python ROS2_data/kg/query_graph.py --query "Lifecycle Manager change_state timeout"
python ROS2_data/kg/query_graph.py --query "MPPI controller ignores publish_optimal_trajectory parameter"
python ROS2_data/kg/query_graph.py --query "How to set use_sim_time?"
python ROS2_data/kg/query_graph.py --query "How to configure qos_overrides?"

# 4. M0/M1/M2 验证（需要本地 Neo4j）
python eval/test_graph_m0.py
python eval/test_graph_m1.py
python eval/test_graph_m2.py
```

M2 当前图谱：**886 个节点、724 条边**：
- 节点：Package 23 / ReleaseVersion 102 / PullRequest 107 / Issue 24 / Comment 4 / Chunk 412 / Symptom 12 / ErrorSymbol 2 / DocSection 190 / Parameter 6 / Node 4
- 关系：HAS_RELEASE 102 / INCLUDES_PR 107 / HAS_EVIDENCE 177 / ON 4 / HAS_SYMPTOM 31 / AFFECTS 31 / REPORTED_IN 3 / PART_OF 235 / MENTIONS 30 / HAS_PARAMETER 4

已知边界：
- `FIXES` 仍为 0 条（issue 与 changelog PR 无直接交叉引用）
- `TF_OLD_DATA` 等错误码不在小库语料中，查询返回 0 条
- 小库 docs 是 ROS 通用文档，不含 Nav2 的 `reverse_penalty` / `publish_optimal_trajectory` 等参数；`config_howto` 只抽取 docs 中实际出现的 6 个参数、4 个节点和 190 个章节，不硬造节点

### 图谱 + 向量混合检索（已接入）

`retrieve_ros2.py` 默认同时跑 Milvus 向量通道与 Neo4j 图谱通道，按 **Chunk ID** 对齐后用 RRF 融合（`k=60`，两路等权）；Neo4j 不可用时自动降级纯向量。

```bash
# 混合检索（默认；需要 Neo4j + Milvus）
python ROS2_data/retrieve_ros2.py --query "Lifecycle Manager change_state timeout" --collection ros2_small_v1 --topk 3
python ROS2_data/retrieve_ros2.py --query "How to set use_sim_time?" --collection ros2_small_v1 --topk 3

# 关闭图谱，只用 Milvus 向量（基线）
python ROS2_data/retrieve_ros2.py --query "..." --collection ros2_small_v1 --no-graph

# 混合检索集成验证（需要 Milvus + Neo4j + BGE-M3）
python eval/test_graph_fusion.py
```

输出中的 `渠道=vector+graph` 表示该片段同时被两路命中，`rrf=` 为融合分；仅图谱命中的片段会从 `corpus_small.jsonl` 回填正文与来源。

### 30 条 gold 对比评测（第一版）

`eval/gold_graph.json`：30 条（version_change 10 / error_diagnosis 10 / config_howto 6 / concept_explain 3 / unknown 1；其中 answer 27、gap 2、unknown 1）。运行：

```bash
python eval/eval_hybrid.py --gold eval/gold_graph.json --collection ros2_small_v1 --topk 10
```

第一版结果（`top_k=10`，BGE-M3，RRF k=60 两路等权）：

| 模式 | n | Hit@1 | Hit@3 | Hit@5 | MRR@10 | Recall@5 | 平均 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| vector | 27 | 0.889 | 1.000 | 1.000 | 0.938 | 0.935 | 196 |
| graph | 27 | 0.741 | 0.815 | 0.852 | 0.787 | 0.843 | 12 |
| hybrid | 27 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 206 |

结论与边界：
- 纯向量 Hit@5 已经 1.000，因此 Hit@5 没有提升空间；混合的收益体现在 **Hit@1 0.889→1.000、MRR 0.938→1.000、Recall@5 0.935→1.000**。
- 图谱 top1 贡献 3/27（E06、C04、C05）；图谱 top5 贡献 0/27（因为向量 top5 已覆盖全部 gold）。
- `TF_OLD_DATA` 缺口已改为不拿包名兜底：图谱事实/证据 0/0；`How to configure Nav2 planner plugin?` 仍会返回 rviz 相关 docs（小库无 Nav2 docs），记为已知误报。
- 30 条样本较小、纯向量已接近天花板；下一版应加入更多改写/跨版本/多跳题，并把图谱扩到 `corpus_slim` 后再判断 Hit@5 收益。

### GraphRAG C 试点（社区摘要 + global search）

> 实验性试点，不参与在线检索链路；仅用于离线对比实验。

在 412 条小库上跑了一版轻量 C：LLM 实体关系抽取 → Louvain 社区 → 社区摘要 → global search，与向量 RAG / 当前混合 RAG 在 6 条全局主题问题上对比。

```bash
# 需要环境变量 DEEPSEEK_API_KEY / DEEPSEEK_BASE_URL；C 试点使用 deepseek-chat
python ROS2_data/graphrag_c/extract.py --reset
python ROS2_data/graphrag_c/community.py
python eval/eval_graphrag_c.py
```

构建规模：
- 抽取：942 实体、806 关系；71 次 LLM 调用、约 110,816 tokens
- 社区：229 个 Louvain 社区，摘要前 20 个；社区摘要 20 次调用、22,081 tokens
- 社区规模 top：84 / 82 / 54 / 51 / 50；模块度 0.878

6 条全局问题平均分（0–5，LLM judge 同模型评审，仅作相对参考）：

| 模式 | Coverage | Correctness | Faithfulness | 平均 ms |
| --- | ---: | ---: | ---: | ---: |
| vector RAG | 2.67 | 4.33 | 4.83 | 3109.8 |
| hybrid RAG | 2.67 | 4.33 | 5.00 | 2694.3 |
| C-global | 3.33 | 4.17 | 4.83 | 2637.3 |

结论：
- C-global 的**覆盖度更高**（+0.66），尤其在“参数处理主题”“controller_interface/controller_manager 变更主题”“tf2 用途与问题”“命令行/YAML 配置”上；适合全局主题/总结类问题。
- 正确性略低（4.17 vs 4.33）：C 的社区摘要有时缺具体细节，且当前只按关键词选 6 个社区，选错社区会漏点（如 G2/G6）。
- 当前 hybrid 在精确版本/报错/局部查询上更稳；建议把 C-global 作为**全局主题通道**，与现有 hybrid-local 并存，不替换。
- 6 条问题、同模型评审、只摘要 20/229 个社区，样本小；下一版应扩问题集、改社区选择（embedding/LLM 路由）、做人工复核。

### kg_v2 离线图谱构建（试点）

> 实验性试点，不参与在线检索链路；试点结果仅用于验证抽取 prompt 与类型约束，未导入在线图谱。

目标：`corpus_slim` → LLM 实体/关系抽取 → schema 校验 → 三元组 JSONL → Neo4j 5（图数据库）/ 可选 MySQL8 三元组表。

```bash
# pilot 切片：120 条带 PR/修复线索 issue + 40 评论 + 70 Jazzy docs + 70 Nav2 docs
python ROS2_data/kg_v2/offline_build.py --slice pilot --reset
python ROS2_data/kg_v2/validate.py
```

Pilot 结果：
- 输入 277 chunks，47 次 LLM 调用（约 94,412 tokens）
- 原始：808 实体、668 三元组
- 校验后：**255 条有效三元组，413 条被拒绝**（`PullRequest→Symptom` 的 `FIXES`、`Parameter→ErrorSymbol` 的 `MANIFESTS_AS`、`DocSection→Plugin` 的 `PART_OF` 等）
- 有效边：`RELATED_TO` 198、`AFFECTS` 20、`DEPENDS_ON` 18、`HAS_PARAMETER` 7、`FIXES` 5、`HAS_SYMPTOM` 5、`MANIFESTS_AS` 2
- 结论：流程可跑，但原始抽取实体/关系类型噪声太大，**不能直接入图**；下一步必须把域/值域约束写进抽取 prompt、做两阶段抽取（先实体类型，再按允许的 pair 抽关系）并重跑 pilot。

## 可选 LLM 改写

不配置任何 Key 时，系统完全使用规则改写。需要 LLM 辅助（策略选择、HyDE、子查询、回溯）时设置：

```bash
LLM_API_KEY=...
LLM_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
LLM_MODEL=qwen-plus
```

兼容 `DASHSCOPE_API_KEY`。代码中不包含硬编码密钥。

## 当前数据与集合状态

| 项 | 状态 |
| --- | --- |
| `ros2_small_v1` | 412 条（docs 235 / changelog 149 / issue 24 / comment 4），`distros` 已修复，可直接检索 |
| `ros2_diag_v1` | 200 条 docs 小批量验证集，**未全量入库** |
| Milvus 数据 | 不在仓库中，需本地启动 Milvus 后自行入库 |
| 模型 | 不在仓库中，需自行下载或复制 |

## CI

仓库通过 `.github/workflows/ci.yml` 在每次 push / pull request 到 `main` 时运行两类检查：

- **Lint and compile**：`ruff check`（最小规则集：语法与未定义名称等硬错误）+ `python -m compileall`
- **Unit and contract tests**：`pytest` 运行意图识别、问题改写、编排层与语料契约测试

默认 CI **不运行**需要 4.3 GB 模型和 Milvus 的集成测试；这些测试在本地执行：

```bash
pip install -r requirements-dev.txt
pytest -q                    # CI 同款单元/契约测试
python eval/test_retrieval.py     # 需要 Milvus + BGE-M3
python eval/test_understanding.py # 需要 Milvus + BGE-M3
```

## 文档

- [`docs/ROS2_GraphRAG_升级规划_V1.0.md`](docs/ROS2_GraphRAG_升级规划_V1.0.md)：GraphRAG 升级规划（现状评估、本体、构建流水线、图谱检索与融合、路线图、软著规划）
- [`docs/ROS2_检索测试报告_2026-12-23.md`](docs/ROS2_检索测试报告_2026-12-23.md)：现有集合检索测试与查询理解测试结果
- [`ROS2_data/README.md`](ROS2_data/README.md)：数据源、语料格式、已知缺口与查询理解用法

## 数据来源与许可

- ROS 2 文档：`ros2/ros2_documentation`，CC-BY-4.0，使用时保留来源与署名。
- Nav2 文档与 issue：`ros-navigation/docs.nav2.org`、`ros-navigation/navigation2`，遵循原仓库许可，保留 GitHub 链接。
- 模型：BGE-M3、BGE-Reranker-Large，许可以各自模型仓库为准。
- 本项目代码为自主实现；如复用第三方代码，请遵循对应许可。

## 路线图

1. 建立 ROS 2 专用 gold set（人工改写、跨版本、含歧义/未知）。
2. 增加拒答/证据不足阈值，过滤目录/导航类片段。
3. 补运行时错误码目录（如 `TF_OLD_DATA`、`TF_OLD_TIMESTAMP`）。
4. 按规划实现图谱层（Neo4j + 证据契约 + 图谱/向量融合），不替换现有 Milvus。
5. 软著材料整理（代码页、说明书、合规清理）。
