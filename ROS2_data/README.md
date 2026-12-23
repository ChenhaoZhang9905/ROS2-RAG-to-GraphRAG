# ROS2_data — ROS 2 报错诊断助手的数据底库

用于构建「ROS 2 报错诊断助手」的知识库。全部数据来自公开仓库，License 干净，可重复拉取。

拉取日期：2026-11-10

---

## 1. 一句话结论

**数据完全拿得到。** 4 个数据源、1,234 个文档文件、27,214 条检索片段、1,287 万字符，总量 21.7 MB。
唯一没解决的是「运行时错误码」这一类（见第 5 节）。

---

## 2. 目录结构

```
ROS2_data/
├── docs/
│   ├── rolling/          ROS 2 官方文档，rolling 分支（340 个 .rst）
│   ├── jazzy/            ROS 2 官方文档，jazzy 分支（311 个）
│   ├── humble/           ROS 2 官方文档，humble 分支（311 个）
│   ├── nav2/             Nav2 文档，rolling 分支（272 个 .md）
│   └── _manifest.json    拉取清单与统计
├── issues/
│   ├── navigation2_issues.jsonl      263 条 issue
│   ├── navigation2_comments.jsonl    417 条评论
│   └── fetch_log.txt                 拉取日志（含限流等待记录）
├── corpus.jsonl         统一语料，27,214 条，可直接入库
├── fetch_docs.py        下载 ROS 2 文档（多发行版）
├── fetch_nav2.py        下载 Nav2 文档
├── fetch_issues.py      拉取 issue 与评论
└── build_corpus.py      转成统一语料
```

---

## 3. 数据源与规模

| 数据源 | 仓库 | 分支 | 文件 | 字符数 |
| --- | --- | --- | --- | --- |
| ROS 2 文档 | `ros2/ros2_documentation` | rolling | 340 | 5,186,555 |
| ROS 2 文档 | 同上 | jazzy | 311 | 4,696,190 |
| ROS 2 文档 | 同上 | humble | 311 | 4,667,380 |
| Nav2 文档 | `ros-navigation/docs.nav2.org` | rolling | 272 | 1,687,567 |
| Nav2 issue | `ros-navigation/navigation2` | — | 263 条 | 1,319,524 |
| Nav2 评论 | 同上 | — | 417 条 | ~480 KB |

**License**：ROS 2 文档为 CC-BY-4.0（可自由使用与分发）。Nav2 文档与 issue 为开源仓库内容，使用时保留来源链接。

**时间范围**：issue 覆盖 2025-12-04 至 2026-11-09，与当前 Nav2 版本同期。

---

## 4. 语料格式

`corpus.jsonl` 每行一条片段，字段对齐 Milvus 的动态字段（`enable_dynamic_field=True`，加字段不用改 schema）：

| 字段 | 说明 | 示例 |
| --- | --- | --- |
| `id` | 稳定 ID，`<类型>:<发行版>:<哈希>` | `docs:jazzy:24eb40e14ecb555c` |
| `text` | 片段正文（已清洗 RST 标记） | `TF2 uses a distributed...` |
| `source` | 来源路径或 issue 编号 | `jazzy/source/Concepts/...rst` |
| `doc_type` | `docs` / `issue` / `comment` | `issue` |
| `distro` | `rolling` / `jazzy` / `humble` / `nav2` / `null` | `jazzy` |
| `section` | 章节路径（RST 标题层级） | `Getting started > Installation` |
| `issue_state` | `open` / `closed` / `null` | `closed` |
| `labels` | issue 标签 | `["bug"]` |
| `url` | 仅 issue/comment 有 | GitHub 链接 |
| `chunk_index` | 同一文档内的块序号 | `3` |

**片段分布**：docs 24,223 条（humble 6,884 / jazzy 6,949 / rolling 7,621 / nav2 2,769）、issue 2,178 条、comment 813 条。平均 472 字符/片段。

---

## 5. 已知缺口（重要）

| 缺口 | 影响 | 现状 |
| --- | --- | --- |
| **运行时错误码未覆盖** | `TF_OLD_DATA` 这类报错串在文档里命中 0 次，它只出现在源码和 issue 里 | 需要补 `geometry2` / `tf2` 源码，或建一份错误码目录 |
| issue 只有 263 条 | GitHub 单端点分页上限 1000 条（其中约 3/4 是 PR） | 换 `state=closed` 单独翻页、或按日期窗口、或加 token 可扩到全量 2,678 条 |
| 评论只覆盖 30 个 issue | 有答案的样本偏少 | 加 token 后可按评论数排序批量拉 |
| 无 MoveIt2 / 其他框架 | 覆盖面限于 ROS 2 核心 + Nav2 | 需要时用同一套 `fetch_*.py` 扩 |

---

## 6. 复现方式

```bash
# 1. ROS 2 文档（3 个发行版）
python ROS2_data/fetch_docs.py

# 2. Nav2 文档
python ROS2_data/fetch_nav2.py

# 3. issue 与评论
python ROS2_data/fetch_issues.py --max-pages 20 --comment-targets 30
python ROS2_data/fetch_issues.py --skip-issues --comment-targets 30

# 4. 转语料
python ROS2_data/build_corpus.py --max-chars 800 --overlap 100
```

### 两个环境坑

1. **`git clone` 不可用**：本机 git 的 HTTPS 通道被代理拦截（`CONNECT tunnel failed, 502`）。因此改用 `codeload.github.com` 的 tarball 与 `raw.githubusercontent.com` 直连。
2. **GitHub API 限流**：未认证 60 次/小时。`fetch_issues.py` 会读 `X-RateLimit-Remaining`，配额耗尽时自动等待重置，不会失败退出。

---

## 7. 数据质量

- RST 清洗：指令、超链接目标、标题下划线、角色标记全部剥离，**残留率 0.000%**（21,454 条抽样检查）
- 章节层级：按 RST 标题层级保留为 `section` 字段，可用于「定位到第几节」
- 代码块保留：教程里的示例代码未剥离，对「这个 API 怎么用」类问题有价值
- 表格保留：以纯文本形式保留，对齐会丢失，但数值可检索

---

## 8. 下一步

数据已可入库。真正阻塞的是检索层：`vector_store.py` 的 `_doc_from_hit` 会丢弃 `source` / `id` / 分数，
导致上面这些字段进了 Milvus 也拿不出来。本目录的 `retrieve_ros2.py` 已独立重写检索契约，规避了上述问题；
原问题分析见原 `edu_rag` 工程的 `docs/RAG-RAI_技术报告.md` §8.1–8.3（未随本系统迁移）。

---

## 9. 查询理解（意图识别 + 问题改写）

`understanding/` 包借鉴 `edu_rag` 的 `QueryClassifier` / `StrategySelector` / `prompts`，
按 ROS 2 场景做了适配，默认在 `retrieve_ros2.py` 中启用。

```bash
# 默认：意图识别 -> 问题改写 -> 向量检索
python retrieve_ros2.py --query "controller_interface 2.15.0 remove autodeclare parameters" \
  --collection ros2_small_v1

# 退回原始检索（用于基线对比）
python retrieve_ros2.py --query "..." --collection ros2_small_v1 --no-understanding

# 可选 LLM 改写（需配置 LLM_API_KEY 或 DASHSCOPE_API_KEY；未配置自动回退规则）
python retrieve_ros2.py --query "..." --collection ros2_small_v1 --llm-rewrite
```

- **意图类别**：`concept_explain` / `version_change` / `error_diagnosis` / `config_howto` / `dependency_impact` / `doc_lookup` / `unknown`
- **改写策略**：`direct` / `subquery` / `backtracking` / `hyde`（HyDE 仅 LLM 路径）
- **保护规则**：报错、版本类查询强制 `direct`，避免改写破坏 `TF_OLD_DATA`、版本号等符号
- **自动发行版**：查询中只出现一个发行版时（如 `jazzy`），自动加 `ARRAY_CONTAINS(distros, "jazzy")` 过滤
- **模型说明**：未复制旧 `edu_rag` 的二分类 BERT 权重（教育域、通用/专业二分类，不能区分 ROS 2 六类意图）；当前用规则分类，后续可用 ROS 2 标注数据微调 BERT 替换
- **LLM 环境变量**：`LLM_API_KEY`（或 `DASHSCOPE_API_KEY`）、`LLM_BASE_URL`、`LLM_MODEL`；代码中不硬编码密钥
