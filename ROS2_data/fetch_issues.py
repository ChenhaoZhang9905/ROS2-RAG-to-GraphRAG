"""
拉取 navigation2 的 issue 与评论，保存为 JSONL。
================================================================
未认证的 GitHub API 限流为 60 次/小时。脚本会读 X-RateLimit-Remaining，
配额不足时自动等待重置，而不是失败退出。

用法：
    python ROS2_data/fetch_issues.py                    # 全量 issue + 30 条评论样本
    python ROS2_data/fetch_issues.py --max-pages 5      # 只拉前 5 页（调试用）
    python ROS2_data/fetch_issues.py --comment-targets 50

输出：
    ROS2_data/issues/navigation2_issues.jsonl     每条 issue 一行
    ROS2_data/issues/navigation2_comments.jsonl   每条评论一行
    ROS2_data/issues/fetch_log.txt                运行记录
"""
import argparse
import json
import os
import sys
import time

import requests

REPO = "ros-navigation/navigation2"
BASE = "https://api.github.com"
HERE = os.path.dirname(os.path.abspath(__file__))
ISSUES_FILE = os.path.join(HERE, "issues", "navigation2_issues.jsonl")
COMMENTS_FILE = os.path.join(HERE, "issues", "navigation2_comments.jsonl")
LOG_FILE = os.path.join(HERE, "issues", "fetch_log.txt")

SESSION = requests.Session()
SESSION.headers.update({
    "Accept": "application/vnd.github+json",
    "User-Agent": "ros2-kb-builder",
})


def log(msg):
    print(msg, flush=True)
    os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {msg}\n")


def api_get(url, params=None, max_retry=5):
    """带限流处理的 GET。配额耗尽时等待重置。"""
    for attempt in range(max_retry):
        r = SESSION.get(url, params=params, timeout=30)

        if r.status_code == 200:
            return r

        if r.status_code in (403, 429):
            remaining = r.headers.get("X-RateLimit-Remaining")
            reset = int(r.headers.get("X-RateLimit-Reset", 0) or 0)
            wait = max(reset - int(time.time()), 0) + 5
            log(f"    限流（remaining={remaining}），等待 {wait}s 后重试")
            time.sleep(wait)
            continue

        if 500 <= r.status_code < 600:
            wait = 5 * (attempt + 1)
            log(f"    服务端 {r.status_code}，{wait}s 后重试")
            time.sleep(wait)
            continue

        r.raise_for_status()

    raise RuntimeError(f"重试 {max_retry} 次仍失败: {url}")


def slim_issue(it):
    """只保留做知识库需要的字段，去掉 url/user 等噪音。"""
    return {
        "number": it["number"],
        "title": it["title"],
        "body": it.get("body") or "",
        "state": it["state"],
        "state_reason": it.get("state_reason"),
        "labels": [l["name"] for l in it.get("labels", [])],
        "comments": it.get("comments", 0),
        "created_at": it.get("created_at"),
        "closed_at": it.get("closed_at"),
        "html_url": it["html_url"],
    }


def fetch_issues(max_pages):
    os.makedirs(os.path.dirname(ISSUES_FILE), exist_ok=True)
    seen, count = set(), 0
    total_pages = None

    with open(ISSUES_FILE, "w", encoding="utf-8") as f:
        page = 1
        while True:
            if max_pages and page > max_pages:
                break

            log(f"  issue 第 {page} 页")
            r = api_get(f"{BASE}/repos/{REPO}/issues",
                        params={"state": "all", "per_page": 100,
                                "page": page, "sort": "created", "direction": "desc"})

            if total_pages is None:
                link = r.headers.get("Link", "")
                if 'rel="last"' in link:
                    total_pages = int(link.split('rel="last"')[0].rstrip("> ").split("page=")[-1])
                    log(f"  共 {total_pages} 页")

            batch = r.json()
            if not batch:
                break

            for it in batch:
                if "pull_request" in it:      # 这个端点会混入 PR，剔除
                    continue
                if it["number"] in seen:
                    continue
                seen.add(it["number"])
                f.write(json.dumps(slim_issue(it), ensure_ascii=False) + "\n")
                count += 1

            if len(batch) < 100:
                break
            page += 1

    log(f"  issue 完成：{count} 条 → {ISSUES_FILE}")
    return count


def pick_comment_targets(n):
    """挑选最可能有答案的 issue：已关闭、评论多。"""
    if not os.path.exists(ISSUES_FILE):
        return []

    items = []
    with open(ISSUES_FILE, encoding="utf-8") as f:
        for line in f:
            it = json.loads(line)
            if it["state"] == "closed" and it["comments"] >= 2:
                items.append(it)

    items.sort(key=lambda x: (-x["comments"], x["number"]))
    picked = items[:n]
    log(f"  评论目标：{len(picked)} 条（从 {len(items)} 条已关闭且有评论的中挑）")
    return picked


def fetch_comments(targets):
    os.makedirs(os.path.dirname(COMMENTS_FILE), exist_ok=True)
    count = 0

    with open(COMMENTS_FILE, "w", encoding="utf-8") as f:
        for i, it in enumerate(targets, 1):
            num = it["number"]
            log(f"  评论 [{i}/{len(targets)}] #{num}（{it['comments']} 条）")
            try:
                r = api_get(f"{BASE}/repos/{REPO}/issues/{num}/comments",
                            params={"per_page": 100})
            except Exception as e:
                log(f"    #{num} 失败：{e}")
                continue

            for c in r.json():
                if not (c.get("body") or "").strip():
                    continue
                f.write(json.dumps({
                    "issue_number": num,
                    "issue_title": it["title"],
                    "comment_id": c["id"],
                    "body": c["body"],
                    "created_at": c.get("created_at"),
                    "html_url": c.get("html_url"),
                }, ensure_ascii=False) + "\n")
                count += 1

    log(f"  评论完成：{count} 条 → {COMMENTS_FILE}")
    return count


def main():
    p = argparse.ArgumentParser()
    # 未认证 API 每小时只有 60 次。这个端点会混入 PR，全量约 45+ 页，
    # 加上评论请求会超配额，所以默认只取最近 20 页（约 2000 条 issue）。
    p.add_argument("--max-pages", type=int, default=20, help="0 表示全部（会超配额）")
    p.add_argument("--comment-targets", type=int, default=20)
    p.add_argument("--skip-issues", action="store_true",
                   help="只拉评论，不动已有的 issue 文件")
    args = p.parse_args()

    log("=" * 60)
    log(f"开始拉取 {REPO}")

    if args.skip_issues:
        n_issues = sum(1 for _ in open(ISSUES_FILE, encoding="utf-8")) \
            if os.path.exists(ISSUES_FILE) else 0
        log(f"  跳过 issue 抓取，已有 {n_issues} 条")
    else:
        n_issues = fetch_issues(args.max_pages)
    targets = pick_comment_targets(args.comment_targets)
    n_comments = fetch_comments(targets) if targets else 0

    log(f"完成：issue {n_issues} 条，评论 {n_comments} 条")
    print(f"\nissue: {n_issues}  评论: {n_comments}")


if __name__ == "__main__":
    main()
