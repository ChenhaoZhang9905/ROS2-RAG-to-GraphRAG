"""查询理解包：意图识别 + 问题改写。

借鉴自 edu_rag 的 QueryClassifier / StrategySelector / prompts，
但按 ROS 2 场景做了适配：
- 意图从二分类（通用知识/专业咨询）扩展为 ROS 2 六类意图
- 改写保留四种策略，但默认规则优先，LLM 仅作为可选增强
- 不硬编码任何 API Key
"""
from .intent import IntentClassifier, IntentResult, INTENTS
from .rewriter import QueryRewriter, RewriteResult
from .pipeline import ROS2Pipeline

__all__ = [
    "IntentClassifier",
    "IntentResult",
    "INTENTS",
    "QueryRewriter",
    "RewriteResult",
    "ROS2Pipeline",
]
