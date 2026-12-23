"""
下载 ROS 2 官方文档（多发行版），只保留 .rst / .md 源文件。
================================================================
不用 git clone：本机 git 的 HTTPS 通道被代理拦截（CONNECT 502），
但 codeload.github.com 的 tarball 直连可用，且不消耗 API 配额。

用法：
    python ROS2_data/fetch_docs.py
    python ROS2_data/fetch_docs.py --distros jazzy humble

输出：
    ROS2_data/docs/<distro>/source/**.rst
    ROS2_data/docs/_manifest.json
"""
import argparse
import io
import json
import os
import sys
import tarfile
import time

import requests

REPO = "ros2/ros2_documentation"
HERE = os.path.dirname(os.path.abspath(__file__))
DOCS_DIR = os.path.join(HERE, "docs")
MANIFEST = os.path.join(DOCS_DIR, "_manifest.json")

KEEP_EXT = (".rst", ".md")
SKIP_DIRS = ("_build", ".github", "source/_static", "source/_templates")


def log(msg):
    print(msg, flush=True)


def download(distro):
    url = f"https://codeload.github.com/{REPO}/tar.gz/refs/heads/{distro}"
    log(f"  下载 {url}")
    t0 = time.time()
    r = requests.get(url, timeout=180, stream=True)
    if r.status_code != 200:
        return None, f"HTTP {r.status_code}"

    buf = io.BytesIO()
    total = 0
    for chunk in r.iter_content(1 << 16):
        buf.write(chunk)
        total += len(chunk)
    log(f"    收到 {total / 1e6:.1f} MB，耗时 {time.time() - t0:.1f}s")
    buf.seek(0)
    return buf, None


def extract(buf, distro):
    """只解出 .rst/.md，并去掉 tar 包顶层目录前缀。"""
    out_root = os.path.join(DOCS_DIR, distro)
    n_files, n_bytes, n_skip = 0, 0, 0

    with tarfile.open(fileobj=buf, mode="r:gz") as tar:
        for m in tar:
            if not m.isfile():
                continue
            name = m.name
            parts = name.split("/", 1)
            if len(parts) < 2:
                continue
            rel = parts[1]

            if any(rel.startswith(d) for d in SKIP_DIRS):
                continue
            if not rel.lower().endswith(KEEP_EXT):
                continue
            if not rel.startswith("source/"):
                n_skip += 1
                continue

            f = tar.extractfile(m)
            if f is None:
                continue
            data = f.read()

            dst = os.path.join(out_root, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "wb") as out:
                out.write(data)

            n_files += 1
            n_bytes += len(data)

    log(f"    解出 {n_files} 个文件，{n_bytes / 1e6:.2f} MB（跳过非 source/ 的 {n_skip} 个）")
    return {"distro": distro, "files": n_files, "bytes": n_bytes,
            "path": os.path.relpath(out_root, HERE).replace("\\", "/")}


def count_chars(distro):
    root = os.path.join(DOCS_DIR, distro)
    total = 0
    for dp, _, fns in os.walk(root):
        for fn in fns:
            if fn.lower().endswith(KEEP_EXT):
                try:
                    total += len(open(os.path.join(dp, fn), encoding="utf-8", errors="ignore").read())
                except OSError:
                    pass
    return total


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--distros", nargs="+", default=["rolling", "jazzy", "humble"])
    args = p.parse_args()

    os.makedirs(DOCS_DIR, exist_ok=True)
    results, failed = [], []

    for d in args.distros:
        log(f"[{d}]")
        buf, err = download(d)
        if err:
            log(f"    失败：{err}")
            failed.append({"distro": d, "error": err})
            continue
        info = extract(buf, d)
        info["chars"] = count_chars(d)
        results.append(info)
        log(f"    字符数约 {info['chars']:,}")

    manifest = {
        "source": f"https://github.com/{REPO}",
        "license": "CC-BY-4.0",
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "distros": results,
        "failed": failed,
    }
    with open(MANIFEST, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    log("")
    log(f"完成：成功 {len(results)} 个发行版，失败 {len(failed)} 个")
    for r in results:
        log(f"  {r['distro']:8s} {r['files']:5d} 文件  {r['bytes']/1e6:7.2f} MB  {r['chars']:>10,} 字符")
    if failed:
        log(f"  失败：{[x['distro'] for x in failed]}")


if __name__ == "__main__":
    main()
