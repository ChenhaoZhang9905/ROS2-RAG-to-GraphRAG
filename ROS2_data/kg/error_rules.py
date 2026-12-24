"""M1 error_diagnosis 的规则：症状、包名、错误符号（构建与查询共用）。"""
import re

SYMPTOM_RULES = [
    ("deadlock", ["deadlock"]),
    ("data_race", ["data race", "race condition", "tsan"]),
    ("lock_order_inversion", ["lock-order inversion"]),
    ("crash", ["crash", "crashes", "segfault", "segmentation fault"]),
    ("timeout", ["timeout", "timed out", "wait indefinitely"]),
    ("use_after_free", ["uaf", "use-after-free", "use after free"]),
    ("high_cpu_usage", ["high cpu usage"]),
    ("parameter_ignored", ["ignores", "no effect", "not from param"]),
    ("invalid_configuration", ["invalid configuration", "configuration errors", "invalid config"]),
    ("load_failure", ["fails to load", "failed to load", "load failure", "readiness failures"]),
    ("stale_transform", ["stale transform", "stale transformations", "transform look-ups"]),
    ("division_by_zero", ["division by zero"]),
]

NAV2_PACKAGES = [
    "nav2_amcl", "nav2_behavior_tree", "nav2_bt_navigator", "nav2_bringup",
    "nav2_collision_monitor", "nav2_common", "nav2_constrained_smoother", "nav2_controller",
    "nav2_core", "nav2_costmap_2d", "nav2_dwb_controller", "nav2_lifecycle_manager",
    "nav2_map_server", "nav2_mppi_controller", "nav2_msgs", "nav2_navfn_planner",
    "nav2_planner", "nav2_regulated_pure_pursuit_controller", "nav2_rotation_shim_controller",
    "nav2_rviz_plugins", "nav2_simple_commander", "nav2_smac_planner", "nav2_smoother",
    "nav2_smoother_server", "nav2_util", "nav2_velocity_smoother", "nav2_voxel_grid",
    "nav2_waypoint_follower", "nav2_world_model", "nav2_ros_common", "nav2_container",
]

PACKAGE_ALIASES = {
    "amcl": "nav2_amcl",
    "mppi": "nav2_mppi_controller",
    "smac planner": "nav2_smac_planner",
    "lifecycle manager": "nav2_lifecycle_manager",
    "lifecyclemanager": "nav2_lifecycle_manager",
    "bt navigator": "nav2_bt_navigator",
    "collision monitor": "nav2_collision_monitor",
    "costmap": "nav2_costmap_2d",
    "controller_server": "nav2_controller",
}

ERROR_SYMBOL_RE = re.compile(
    r"\b(?:RCLCPP_(?:ERROR|WARN|FATAL)|TF_[A-Z0-9_]+|RCLError|[EeFf]\d{3,5})\b"
)


def match_symptoms(text):
    t = (text or "").lower()
    found = []
    for name, keywords in SYMPTOM_RULES:
        if any(k in t for k in keywords) and name not in found:
            found.append(name)
    return found


def match_packages(text):
    raw = text or ""
    found = []
    for pkg in NAV2_PACKAGES:
        if re.search(r"\b" + re.escape(pkg) + r"\b", raw) and pkg not in found:
            found.append(pkg)
    lower = raw.lower()
    for alias, pkg in PACKAGE_ALIASES.items():
        if alias in lower and pkg not in found:
            found.append(pkg)
    return found


def match_error_symbols(text):
    found = []
    for sym in ERROR_SYMBOL_RE.findall(text or ""):
        if sym not in found:
            found.append(sym)
    return found


def symbol_kind(symbol):
    if symbol.startswith("RCLCPP_"):
        return "log_macro"
    if symbol.startswith("TF_"):
        return "error_code"
    if symbol.lower().startswith("rcl"):
        return "exception"
    return "error_code"
