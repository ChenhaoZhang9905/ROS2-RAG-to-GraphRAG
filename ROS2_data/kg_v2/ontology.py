"""kg_v2 本体：实体类型、关系类型与三元组记录约定。

实验性试点，不参与在线检索链路。
"""

ENTITY_TYPES = {
    "Package": "ROS 2 功能包",
    "Node": "ROS 2 节点",
    "Plugin": "插件（planner/controller/bt 等）",
    "Parameter": "ROS 参数",
    "Interface": "消息/服务/动作接口",
    "Command": "命令行工具或子命令",
    "Concept": "概念/机制",
    "ReleaseVersion": "包发布版本",
    "PullRequest": "PR",
    "Issue": "GitHub issue",
    "Comment": "issue 评论",
    "ErrorSymbol": "错误码/异常/日志宏",
    "Symptom": "症状（deadlock/timeout/crash 等）",
    "Distro": "ROS 发行版",
    "DocSection": "文档章节",
    "Chunk": "证据片段",
}

RELATION_TYPES = {
    "HAS_RELEASE": ("Package", "ReleaseVersion"),
    "INCLUDES_PR": ("ReleaseVersion", "PullRequest"),
    "FIXES": ("PullRequest", "Issue"),
    "AFFECTS": ("Issue", "Package"),
    "HAS_SYMPTOM": ("Issue", "Symptom"),
    "MANIFESTS_AS": ("ErrorSymbol", "Symptom"),
    "REMOVED_IN": ("Parameter|Node|Plugin", "ReleaseVersion"),
    "INTRODUCED_IN": ("Parameter|Node|Plugin", "ReleaseVersion"),
    "CHANGED_IN": ("Parameter|Node|Plugin", "ReleaseVersion"),
    "DEPRECATED_IN": ("Parameter|Node|Plugin", "ReleaseVersion"),
    "DEPENDS_ON": ("Package|Node|Plugin", "Package|Node|Plugin"),
    "HAS_PARAMETER": ("Node|Plugin", "Parameter"),
    "CONFIGURED_BY": ("Plugin", "Parameter"),
    "DOCUMENTS": ("DocSection", "Parameter|Node|Plugin|Concept"),
    "MENTIONS": ("Chunk", "Package|Node|Plugin|Parameter|Concept|ErrorSymbol|Symptom"),
    "PART_OF": ("Chunk", "DocSection"),
    "APPLIES_TO": ("DocSection|ReleaseVersion", "Distro"),
    "EVIDENCED_BY": ("Issue|PullRequest|ReleaseVersion", "Chunk"),
    "RELATED_TO": ("*", "*"),
}


def _types(spec):
    return None if spec == "*" else set(spec.split("|"))


RELATION_DOMAINS = {name: _types(dom) for name, (dom, _) in RELATION_TYPES.items()}
RELATION_RANGES = {name: _types(ran) for name, (_, ran) in RELATION_TYPES.items()}


def valid_pair(subject_type, predicate, object_type):
    if predicate not in RELATION_TYPES:
        return False
    dom = RELATION_DOMAINS[predicate]
    ran = RELATION_RANGES[predicate]
    return (dom is None or subject_type in dom) and (ran is None or object_type in ran)

TRIPLE_FIELDS = [
    "subject", "subject_type", "predicate",
    "object", "object_type", "evidence_chunk",
    "confidence", "extractor", "build_id",
]
