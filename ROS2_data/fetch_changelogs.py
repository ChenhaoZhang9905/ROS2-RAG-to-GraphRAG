"""
采集 ROS 2 各包的 CHANGELOG —— 多跳检索的「版本变更」层。
================================================================
为什么需要它：
  多跳链条是「报错 → 文档 → 版本变更 → issue/PR」。
  文档回答「怎么用」，changelog 回答「哪个版本改的、PR 号是多少」，
  没有这一段，检索只能单跳。

为什么不用 API：
  raw.githubusercontent.com 不计入 60 次/小时的配额，404 也免费。
  逐个路径探测比走 tree API 更省配额，代价是要猜路径。

覆盖说明：
  Nav2 仓库没有 CHANGELOG.rst（实测 404），它的变更记录在 GitHub Release 里，
  这条腿暂时缺，后面用 issue 补。

用法：
    python ROS2_data/fetch_changelogs.py
    python ROS2_data/fetch_changelogs.py --dry-run     # 只探测不下载
"""
import argparse
import json
import os
import re
import time

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, "changelogs")
MANIFEST = os.path.join(OUT_DIR, "_manifest.json")

# (包名, raw 路径) —— 只列 ROS 2 核心与导航栈常用的包
CANDIDATES = [
    ("rclcpp", "ros2/rclcpp/rolling/rclcpp/CHANGELOG.rst"),
    ("rclpy", "ros2/rclpy/rolling/rclpy/CHANGELOG.rst"),
    ("rcl", "ros2/rcl/rolling/rcl/CHANGELOG.rst"),
    ("rcl_action", "ros2/rcl/rolling/rcl_action/CHANGELOG.rst"),
    ("rcl_lifecycle", "ros2/rcl/rolling/rcl_lifecycle/CHANGELOG.rst"),
    ("rcl_logging", "ros2/rcl/rolling/rcl_logging_interface/CHANGELOG.rst"),
    ("rmw", "ros2/rmw/rolling/rmw/CHANGELOG.rst"),
    ("rmw_implementation", "ros2/rmw_implementation/rolling/rmw_implementation/CHANGELOG.rst"),
    ("launch", "ros2/launch/rolling/launch/CHANGELOG.rst"),
    ("launch_ros", "ros2/launch_ros/rolling/launch_ros/CHANGELOG.rst"),
    ("launch_testing", "ros2/launch/rolling/launch_testing/CHANGELOG.rst"),
    ("ros2cli", "ros2/ros2cli/rolling/ros2cli/CHANGELOG.rst"),
    ("ros2topic", "ros2/ros2cli/rolling/ros2topic/CHANGELOG.rst"),
    ("ros2node", "ros2/ros2cli/rolling/ros2node/CHANGELOG.rst"),
    ("ros2param", "ros2/ros2cli/rolling/ros2param/CHANGELOG.rst"),
    ("ros2service", "ros2/ros2cli/rolling/ros2service/CHANGELOG.rst"),
    ("ros2action", "ros2/ros2cli/rolling/ros2action/CHANGELOG.rst"),
    ("ros2bag", "ros2/rosbag2/rolling/rosbag2/CHANGELOG.rst"),
    ("rosbag2_py", "ros2/rosbag2/rolling/rosbag2_py/CHANGELOG.rst"),
    ("rcl_interfaces", "ros2/rcl_interfaces/rolling/rcl_interfaces/CHANGELOG.rst"),
    ("ament_cmake", "ament/ament_cmake/rolling/ament_cmake/CHANGELOG.rst"),
    ("ament_index", "ament/ament_index/rolling/ament_index_cpp/CHANGELOG.rst"),
    ("tf2", "ros2/geometry2/rolling/tf2/CHANGELOG.rst"),
    ("tf2_ros", "ros2/geometry2/rolling/tf2_ros/CHANGELOG.rst"),
    ("tf2_geometry_msgs", "ros2/geometry2/rolling/tf2_geometry_msgs/CHANGELOG.rst"),
    ("tf2_py", "ros2/geometry2/rolling/tf2_py/CHANGELOG.rst"),
    ("tf2_eigen", "ros2/geometry2/rolling/tf2_eigen/CHANGELOG.rst"),
    ("tf2_sensor_msgs", "ros2/geometry2/rolling/tf2_sensor_msgs/CHANGELOG.rst"),
    ("pluginlib", "ros/pluginlib/rolling/pluginlib/CHANGELOG.rst"),
    ("class_loader", "ros/class_loader/rolling/class_loader/CHANGELOG.rst"),
    ("rcutils", "ros2/rcutils/rolling/rcutils/CHANGELOG.rst"),
    ("rcpputils", "ros2/rcpputils/rolling/rcpputils/CHANGELOG.rst"),
    ("hardware_interface", "ros-controls/ros2_control/master/hardware_interface/CHANGELOG.rst"),
    ("controller_interface", "ros-controls/ros2_control/master/controller_interface/CHANGELOG.rst"),
    ("controller_manager", "ros-controls/ros2_control/master/controller_manager/CHANGELOG.rst"),
    ("ros2controlcli", "ros-controls/ros2_control/master/ros2controlcli/CHANGELOG.rst"),
    ("joint_state_broadcaster", "ros-controls/ros2_controllers/master/joint_state_broadcaster/CHANGELOG.rst"),
    ("diff_drive_controller", "ros-controls/ros2_controllers/master/diff_drive_controller/CHANGELOG.rst"),
    ("image_transport", "ros-perception/image_common/rolling/image_transport/CHANGELOG.rst"),
    ("cv_bridge", "ros-perception/vision_opencv/rolling/cv_bridge/CHANGELOG.rst"),
    ("pcl_ros", "ros-perception/perception_pcl/rolling/pcl_ros/CHANGELOG.rst"),
    ("nav2_msgs", "ros-navigation/navigation2/main/nav2_msgs/CHANGELOG.rst"),
    ("slam_toolbox", "SteveMacenski/slam_toolbox/ros2/slam_toolbox/CHANGELOG.rst"),
]

PR_REF = re.compile(r"#(\d+)")
VERSION = re.compile(r"^(\d+\.\d+\.\d+)\s+\((\d{4}-\d{2}-\d{2})\)", re.M)
# 单条变更：* 描述 (`#1234 <url>`_)
ENTRY = re.compile(r"^\*\s+(.+?)\s*\(`#(\d+)\s*<([^>]+)>`_\)", re.M)


def log(m):
    print(m, flush=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()

    os.makedirs(OUT_DIR, exist_ok=True)
    session = requests.Session()
    session.headers.update({"User-Agent": "ros2-kb-builder"})

    ok, miss, fail = [], [], []
    for i, (name, path) in enumerate(CANDIDATES, 1):
        url = f"https://raw.githubusercontent.com/{path}"
        try:
            r = session.get(url, timeout=25)
        except Exception:
            fail.append(name)
            log(f"  [{i:>2}] {name:22s} FAIL")
            continue

        if r.status_code != 200:
            miss.append(name)
            log(f"  [{i:>2}] {name:22s} {r.status_code}")
            continue

        text = r.text
        if not text.strip():
            miss.append(name)
            log(f"  [{i:>2}] {name:22s} 空文件，跳过")
            continue

        versions = VERSION.findall(text)
        prs = PR_REF.findall(text)
        entries = ENTRY.findall(text)
        ok.append({"package": name, "path": path, "chars": len(text),
                   "versions": len(versions), "pr_refs": len(set(prs)),
                   "linked_entries": len(entries)})
        log(f"  [{i:>2}] {name:22s} OK  {len(text):>8,} 字符  "
            f"{len(versions):>3} 版本  {len(entries):>4} 条带链接变更")

        if not args.dry_run:
            dst = os.path.join(OUT_DIR, f"{name}.rst")
            with open(dst, "w", encoding="utf-8") as f:
                f.write(text)

    total_chars = sum(x["chars"] for x in ok)
    total_pr = sum(x["pr_refs"] for x in ok)

    log("")
    log(f"命中 {len(ok)} / {len(CANDIDATES)}，失败 {len(fail)}，缺失 {len(miss)}")
    log(f"总字符 {total_chars:,}，可提取 PR 引用 {total_pr:,} 条")
    if miss:
        log(f"未找到：{', '.join(miss)}")

    if not args.dry_run:
        json.dump({"fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                   "source": "raw.githubusercontent.com (不消耗 API 配额)",
                   "packages": ok, "missing": miss, "failed": fail},
                  open(MANIFEST, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
        log(f"写入 {OUT_DIR}")


if __name__ == "__main__":
    main()
