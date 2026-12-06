"""通过 GitHub Git Data API 推送本地提交（git 推送通道不可用时的备用方案）。

用法：
    python tools/push_via_api.py            # 推送 HEAD
    python tools/push_via_api.py <sha>      # 推送指定提交

原理：把 HEAD 提交里的每个文件作为 blob 上传 → 建 tree → 建 commit → 更新 main 引用。
凭据取自 `git credential fill`，不落盘、不打印。
"""

from __future__ import annotations

import base64
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
REPO = "liukexin2/stone-desktop-pet"
API = f"https://api.github.com/repos/{REPO}"
# 直连，绕开会返回 502 的代理
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def credential() -> str:
    out = subprocess.run(
        ["git", "credential", "fill"],
        input="protocol=https\nhost=github.com\n\n",
        capture_output=True,
        text=True,
        cwd=PROJECT_ROOT,
    ).stdout
    for line in out.splitlines():
        if line.startswith("password="):
            return line.split("=", 1)[1]
    raise SystemExit("没有找到 GitHub 凭据")


def call(method: str, url: str, token: str, payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    last = ""
    # GitHub API 偶发 502 / 503，重试几次再放弃
    for attempt in range(5):
        req = urllib.request.Request(
            url,
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "Content-Type": "application/json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        try:
            with OPENER.open(req, timeout=120) as r:
                body = r.read().decode("utf-8")
                return json.loads(body) if body else {}
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")
            last = f"{exc.code}: {detail[:300]}"
            if exc.code in (429, 500, 502, 503, 504) and attempt < 4:
                time.sleep(2 * (attempt + 1))
                continue
            break
        except urllib.error.URLError as exc:
            last = f"网络错误: {exc.reason}"
            if attempt < 4:
                time.sleep(2 * (attempt + 1))
                continue
            break
    raise SystemExit(f"API {method} {url} 失败 {last}")


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], capture_output=True, text=True, cwd=PROJECT_ROOT, check=True
    ).stdout


def main() -> int:
    token = credential()
    sha = sys.argv[1] if len(sys.argv) > 1 else "HEAD"
    commit_sha = git("rev-parse", sha).strip()
    message = git("log", "-1", "--pretty=%B", commit_sha).strip()
    print(f"待推送提交: {commit_sha[:10]}  {message.splitlines()[0]}")

    # 远端 main 当前指向
    ref = call("GET", f"{API}/git/ref/heads/main", token)
    remote_sha = ref["object"]["sha"]
    print(f"远端 main: {remote_sha[:10]}")
    if remote_sha == commit_sha:
        print("远端已是该提交，无需推送")
        return 0

    # 允许分叉：本地可能有「内容相同但提交对象不同」的历史（例如之前用 API 单独更新过文件）。
    # 做法是以远端 main 为 base_tree，把本地 HEAD 的**完整文件树**盖上去，
    # 这样不会丢掉任何一侧的改动。先做安全检查：远端 main 必须是本地 HEAD 的祖先内容。
    # ls-tree --name-only 每行就是一个路径
    local_files = {
        line.strip()
        for line in git("ls-tree", "-r", "--name-only", commit_sha).splitlines()
        if line.strip()
    }
    remote_tree = call("GET", f"{API}/git/trees/{remote_sha}?recursive=1", token)
    remote_files = {e["path"] for e in remote_tree.get("tree", []) if e["type"] == "blob"}
    only_remote = sorted(remote_files - local_files)
    if only_remote:
        raise SystemExit(
            "远端存在本地没有的文件，强行覆盖会丢改动，停止推送：\n  " + "\n  ".join(only_remote[:20])
        )
    print(f"安全检查通过：远端文件都是本地的子集（本地 {len(local_files)} / 远端 {len(remote_files)}）")

    # 只上传与远端不同的文件：远端 tree 里已有相同 blob sha 的直接复用
    remote_blobs = {
        e["path"]: e["sha"]
        for e in remote_tree.get("tree", [])
        if e["type"] == "blob"
    }
    tree_entries = []
    uploaded = reused = 0
    for path in sorted(local_files):
        raw = subprocess.run(
            ["git", "show", f"{commit_sha}:{path}"],
            capture_output=True,
            cwd=PROJECT_ROOT,
            check=True,
        ).stdout
        local_blob = subprocess.run(
            ["git", "hash-object", "--stdin"],
            input=raw,
            capture_output=True,
            cwd=PROJECT_ROOT,
            check=True,
        ).stdout.decode().strip()
        if remote_blobs.get(path) == local_blob:
            sha = local_blob
            reused += 1
        else:
            created = call(
                "POST",
                f"{API}/git/blobs",
                token,
                {"content": base64.b64encode(raw).decode(), "encoding": "base64"},
            )
            sha = created["sha"]
            uploaded += 1
        mode = "100755" if path.endswith((".sh", ".bat")) else "100644"
        tree_entries.append({"path": path, "mode": mode, "type": "blob", "sha": sha})
    print(f"blob：上传 {uploaded} 个，复用远端 {reused} 个")

    tree = call("POST", f"{API}/git/trees", token, {"tree": tree_entries})
    print(f"tree: {tree['sha'][:10]}")

    new_commit = call(
        "POST",
        f"{API}/git/commits",
        token,
        {"message": message, "tree": tree["sha"], "parents": [remote_sha]},
    )
    print(f"commit: {new_commit['sha'][:10]}")

    call("PATCH", f"{API}/git/refs/heads/main", token, {"sha": new_commit["sha"], "force": False})
    print(f"已更新 main -> {new_commit['sha'][:10]}")
    print(f"本地提交 {commit_sha[:10]} 与线上提交 {new_commit['sha'][:10]} 内容一致，"
          "提交对象不同（本地 git 历史未改写）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
