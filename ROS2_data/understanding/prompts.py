"""问题改写提示词。

改写自 edu_rag/rag_qa/core/prompts.py 与 strategy_selector.py，
示例从教育域替换为 ROS 2 技术文档场景，策略键统一为英文，
方便程序解析；LLM 仅在显式开启且配置了 API Key 时才会调用。
"""

STRATEGY_PROMPT = """你是一个检索策略选择器。根据用户查询，从以下四种策略中选择一个，只返回策略键，不要解释。

可选策略：
- direct：查询意图明确，直接检索即可。例如：
  查询：controller_server 的 use_sim_time 参数怎么配置？
  策略：direct
- hyde：查询较抽象、缺少具体术语，需要先生成假设答案再检索。例如：
  查询：ROS 2 的通信中间件是怎么工作的？
  策略：hyde
- subquery：查询包含多个实体或对比关系，需要拆成多个子查询。例如：
  查询：humble 和 jazzy 的 lifecycle 行为有什么区别？
  策略：subquery
- backtracking：查询表述冗长或绕弯，需要简化成更基础的问题。例如：
  查询：我想知道如果我的机器人跑 Nav2 的时候一直卡住不动，一般应该从哪些方面排查？
  策略：backtracking

用户查询：{query}
只返回 direct、hyde、subquery、backtracking 中的一个。"""

HYDE_PROMPT = """请针对下面的 ROS 2 技术问题，写一段简短、准确的假设性回答，用于向量检索。
只输出回答正文，不要解释，不要编造具体版本号或 PR 编号。
问题：{query}
假设回答："""

SUBQUERY_PROMPT = """请把下面的复杂查询拆成 2 到 4 个简单子查询，每行一个，不要编号，不要解释。
查询：{query}
子查询："""

BACKTRACK_PROMPT = """请把下面的查询简化成一个更短、更直接的问题，保留关键实体和版本信息，只输出简化后的问题。
查询：{query}
简化问题："""
