# GraphRAG C 试点对比结果

- 问题数：6（全局主题题）；每路 top_k=5；模型 `deepseek-chat`
- C 图谱：{'nodes': 942, 'edges': 806, 'components': 213, 'communities_total': 229, 'communities_summarized': 20, 'modularity': 0.878}
- 抽取阶段 token：约 110,816（71 calls）；社区摘要：22081 tokens（20 calls）

## 平均分（0–5，LLM judge，同模型评审，仅作相对参考）

| 模式 | Coverage | Correctness | Faithfulness | 平均 ms |
| --- | ---: | ---: | ---: | ---: |
| vector | 2.67 | 4.33 | 4.83 | 3109.8 |
| hybrid | 2.67 | 4.33 | 5.00 | 2694.3 |
| c_global | 3.33 | 4.17 | 4.83 | 2637.3 |

## 逐题

| ID | 问题 | C 选中社区 | C 分数(cov/cor/fai) | Vector 分数 | Hybrid 分数 |
| --- | --- | --- | --- | --- | --- |
| G1 | 总结这份语料中 ROS 2 参数处理的主要主题。 | C10,C08,C05,C06,C07,C01 | 5/5/5 | 3/5/5 | 3/5/5 |
| G2 | Nav2 的 issue 中反复出现哪些生命周期相关问题？ | C14,C04,C01,C05,C06,C08 | 3/4/5 | 4/5/5 | 3/4/5 |
| G3 | controller_interface 和 controller_ | C01,C06,C02,C04,C05,C07 | 4/4/5 | 3/4/5 | 3/5/5 |
| G4 | tf2 的用途是什么？它的 changelog/issue 中出现了 | C02,C12,C19,C03,C04,C09 | 3/4/5 | 2/4/5 | 2/4/5 |
| G5 | 文档如何描述通过命令行和 YAML 配置参数？ | C10,C08,C07,C01,C03,C04 | 3/4/5 | 2/4/4 | 3/4/5 |
| G6 | Nav2 issue 中常见的故障症状和受影响包有哪些？ | C14,C02,C04,C15,C03,C13 | 2/4/4 | 2/4/5 | 2/4/5 |
