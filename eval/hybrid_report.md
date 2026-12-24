# 混合检索第一版对比结果

- gold：eval/gold_graph.json（30 条：answer 27，gap/unknown 3）
- 集合：`ros2_small_v1`，`top_k=10`，BGE-M3，RRF k=60 两路等权

## 总体

| 模式 | n | Hit@1 | Hit@3 | Hit@5 | MRR@10 | Recall@5 | 平均 ms | P95 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| vector | 27 | 0.889 | 1.000 | 1.000 | 0.938 | 0.935 | 196 | 225 |
| graph | 27 | 0.741 | 0.815 | 0.852 | 0.787 | 0.843 | 11.8 | 22 |
| hybrid | 27 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 206.2 | 238 |

## 分意图（answer 题）

| 意图 | 模式 | n | Hit@3 | Hit@5 | MRR@10 | Recall@5 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| concept_explain | vector | 3 | 1.000 | 1.000 | 1.000 | 1.000 |
| concept_explain | graph | 3 | 0.000 | 0.000 | 0.000 | 0.000 |
| concept_explain | hybrid | 3 | 1.000 | 1.000 | 1.000 | 1.000 |
| config_howto | vector | 5 | 1.000 | 1.000 | 0.767 | 0.750 |
| config_howto | graph | 5 | 0.800 | 0.800 | 0.733 | 0.750 |
| config_howto | hybrid | 5 | 1.000 | 1.000 | 1.000 | 1.000 |
| error_diagnosis | vector | 9 | 1.000 | 1.000 | 0.944 | 1.000 |
| error_diagnosis | graph | 9 | 1.000 | 1.000 | 1.000 | 1.000 |
| error_diagnosis | hybrid | 9 | 1.000 | 1.000 | 1.000 | 1.000 |
| version_change | vector | 10 | 1.000 | 1.000 | 1.000 | 0.950 |
| version_change | graph | 10 | 0.900 | 1.000 | 0.858 | 1.000 |
| version_change | hybrid | 10 | 1.000 | 1.000 | 1.000 | 1.000 |

## 混合 vs 纯向量

- Hit@5 胜/平/负：**0 / 27 / 0**
- 图谱贡献（混合命中且 graph 通道命中、纯向量 top5 未命中）：**0/27**
- 图谱 top1 贡献（混合 top1 命中 gold 且含 graph 通道、纯向量 top1 未命中）：**3/27**
- 意图准确率：**1.000**（30/30）
- Hit@5 差值均值：+0.0000，bootstrap 95% CI [0.0, 0.0]
- MRR 差值均值：+0.0617，bootstrap 95% CI [0.0, 0.142]

## 逐题结果

| ID | 意图 | 期望 | B0 Hit@5 | B0 MRR | B2 Hit@5 | B2 MRR | top1 渠道 | 图谱事实/证据 | 备注 |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- | --- | --- |
| V01 | version_change | answer | 1 | 1.000 | 1 | 1.000 | vector+graph | 11/15 | paraphrase |
| V02 | version_change | answer | 1 | 1.000 | 1 | 1.000 | vector+graph | 1/1 | direct |
| V03 | version_change | answer | 1 | 1.000 | 1 | 1.000 | vector+graph | 1/1 | direct |
| V04 | version_change | answer | 1 | 1.000 | 1 | 1.000 | vector+graph | 1/2 | multi-evidence |
| V05 | version_change | answer | 1 | 1.000 | 1 | 1.000 | vector+graph | 1/1 | direct |
| V06 | version_change | answer | 1 | 1.000 | 1 | 1.000 | vector+graph | 1/1 | direct |
| V07 | version_change | answer | 1 | 1.000 | 1 | 1.000 | vector+graph | 1/1 | zh paraphrase |
| V08 | version_change | answer | 1 | 1.000 | 1 | 1.000 | vector+graph | 1/1 | direct |
| V09 | version_change | answer | 1 | 1.000 | 1 | 1.000 | vector+graph | 1/3 | direct |
| V10 | version_change | answer | 1 | 1.000 | 1 | 1.000 | vector+graph | 1/1 | zh paraphrase |
| E01 | error_diagnosis | answer | 1 | 1.000 | 1 | 1.000 | vector+graph | 6/6 | zh paraphrase |
| E02 | error_diagnosis | answer | 1 | 1.000 | 1 | 1.000 | vector+graph | 9/9 | direct |
| E03 | error_diagnosis | answer | 1 | 1.000 | 1 | 1.000 | vector+graph | 4/4 | zh paraphrase |
| E04 | error_diagnosis | answer | 1 | 1.000 | 1 | 1.000 | vector+graph | 6/6 | zh paraphrase |
| E05 | error_diagnosis | answer | 1 | 1.000 | 1 | 1.000 | vector+graph | 10/10 | direct |
| E06 | error_diagnosis | answer | 1 | 0.500 | 1 | 1.000 | vector+graph | 1/1 | direct |
| E07 | error_diagnosis | answer | 1 | 1.000 | 1 | 1.000 | vector+graph | 9/9 | direct |
| E08 | error_diagnosis | answer | 1 | 1.000 | 1 | 1.000 | vector+graph | 10/10 | zh paraphrase |
| E09 | error_diagnosis | answer | 1 | 1.000 | 1 | 1.000 | vector+graph | 8/8 | direct |
| E10 | error_diagnosis | gap | - | - | - | - | vector | 0/0 | known gap: small corpus has no TF_OLD_DATA |
| C01 | config_howto | answer | 1 | 1.000 | 1 | 1.000 | vector+graph | 5/9 | multi-evidence |
| C02 | config_howto | answer | 1 | 1.000 | 1 | 1.000 | vector+graph | 2/4 | multi-evidence |
| C03 | config_howto | answer | 1 | 1.000 | 1 | 1.000 | vector+graph | 3/3 | multi-source |
| C04 | config_howto | answer | 1 | 0.333 | 1 | 1.000 | vector+graph | 5/8 | direct |
| C05 | config_howto | answer | 1 | 0.500 | 1 | 1.000 | vector+graph | 20/26 | keyword fallback |
| C06 | config_howto | gap | - | - | - | - | vector+graph | 5/8 | known gap: small docs has no Nav2 planner plugin docs |
| K01 | concept_explain | answer | 1 | 1.000 | 1 | 1.000 | vector | 0/0 | concept |
| K02 | concept_explain | answer | 1 | 1.000 | 1 | 1.000 | vector | 0/0 | concept |
| K03 | concept_explain | answer | 1 | 1.000 | 1 | 1.000 | vector | 0/0 | concept |
| K04 | unknown | unknown | - | - | - | - | vector | 0/0 | negative control |

## Gap / Unknown

| ID | 查询 | 期望 | 预测意图 | 图谱事实/证据 | 混合 top1 |
| --- | --- | --- | --- | --- | --- |
| E10 | TF_OLD_DATA error in controller_server | gap | error_diagnosis | 0/0 | changelog:controller_manager:4.4.0:27 |
| C06 | How to configure Nav2 planner plugin? | gap | config_howto | 5/8 | docs:humble:7c550d53b03f87ea |
| K04 | 今天天气怎么样 | unknown | unknown | 0/0 | issue:nav2:6316 |
