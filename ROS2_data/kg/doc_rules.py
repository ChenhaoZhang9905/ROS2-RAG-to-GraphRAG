"""M2 config_howto 的规则：参数、节点、插件（构建与查询共用）。

小库 docs 是 ROS 通用文档，不含 Nav2 的 reverse_penalty / publish_optimal_trajectory 等参数，
因此这里只保留在 docs 中实际出现、可规则高精度识别的实体。
"""
import re

PARAMETERS = [
    "use_sim_time",
    "qos_overrides",
    "frame_id",
    "ipfrag_time",
    "ipfrag_high_thresh",
    "use_tf_static",
]

NODES = [
    "parameter_blackboard",
    "static_transform_publisher",
    "robot_state_publisher",
    "my_node",
]

PLUGINS = []


def _match_tokens(text, names):
    raw = text or ""
    found = []
    for name in names:
        if re.search(r"(?<![A-Za-z0-9_])" + re.escape(name) + r"(?![A-Za-z0-9_])", raw) and name not in found:
            found.append(name)
    return found


def match_parameters(text):
    return _match_tokens(text, PARAMETERS)


def match_nodes(text):
    return _match_tokens(text, NODES)


def match_plugins(text):
    return _match_tokens(text, PLUGINS)
