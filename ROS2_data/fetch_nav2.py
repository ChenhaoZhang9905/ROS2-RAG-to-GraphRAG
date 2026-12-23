"""
下载 Nav2 文档（docs.nav2.org）的 Markdown 源文件。
================================================================
为什么不用 tarball：该仓库 686 MB，绝大部分是图片资源，
tarball 超过 400 MB，下载要半小时以上。

改为：先用 tree API 取一次文件清单（1 次请求），
再逐个从 raw.githubusercontent.com 拉取（不消耗 API 配额）。

用法：
    python ROS2_data/fetch_nav2.py
    python ROS2_data/fetch_nav2.py --branch rolling --out nav2
"""
import argparse
import json
import os
import time

import requests

REPO = "ros-navigation/docs.nav2.org"
HERE = os.path.dirname(os.path.abspath(__file__))
DOCS_DIR = os.path.join(HERE, "docs")
MANIFEST = os.path.join(DOCS_DIR, "_manifest.json")
SKIP_PREFIX = (".github/",)


def log(m):
    print(m, flush=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--branch", default="rolling")
    p.add_argument("--out", default="nav2")
    args = p.parse_args()

    log(f"取文件清单 {REPO}@{args.branch}")
    r = requests.get(
        f"https://api.github.com/repos/{REPO}/git/trees/{args.branch}",
        params={"recursive": "1"}, timeout=30)
    r.raise_for_status()
    tree = r.json()
    if tree.get("truncated"):
        log("  警告：清单被截断，结果可能不完整")

    files = [t for t in tree.get("tree", [])
             if t["type"] == "blob"
             and t["path"].lower().endswith((".md", ".rst"))
             and not t["path"].startswith(SKIP_PREFIX)]
    log(f"  待下载 {len(files)} 个文件，共 {sum(f.get('size', 0) for f in files)/1e6:.2f} MB")

    out_root = os.path.join(DOCS_DIR, args.out)
    session = requests.Session()
    session.headers.update({"User-Agent": "ros2-kb-builder"})

    ok, fail, nbytes = 0, 0, 0
    t0 = time.time()
    for i, f in enumerate(files, 1):
        path = f["path"]
        url = f"https://raw.githubusercontent.com/{REPO}/{args.branch}/{path}"
        try:
            resp = session.get(url, timeout=30)
            if resp.status_code != 200:
                fail += 1
                continue
            dst = os.path.join(out_root, path)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "wb") as out:
                out.write(resp.content)
            ok += 1
            nbytes += len(resp.content)
        except Exception as e:
            fail += 1
            log(f"    {path} 失败：{e}")

        if i % 50 == 0:
            log(f"    进度 {i}/{len(files)}（{time.time() - t0:.0f}s）")

    chars = 0
    for dp, _, fns in os.walk(out_root):
        for fn in fns:
            if fn.lower().endswith((".md", ".rst")):
                chars += len(open(os.path.join(dp, fn), encoding="utf-8",
                                  errors="ignore").read())

    log(f"  完成 {ok} 个，失败 {fail} 个，{nbytes/1e6:.2f} MB，{chars:,} 字符")

    manifest = json.load(open(MANIFEST, encoding="utf-8")) if os.path.exists(MANIFEST) else {"distros": []}
    manifest["distros"] = [d for d in manifest.get("distros", []) if d.get("distro") != args.out]
    manifest["distros"].append({
        "distro": args.out, "files": ok, "bytes": nbytes, "chars": chars,
        "repo": REPO, "branch": args.branch, "path": f"docs/{args.out}",
    })
    json.dump(manifest, open(MANIFEST, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
