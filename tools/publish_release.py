"""发布 GitHub Release（v1.4.0）。

用法：
    python tools/publish_release.py

步骤：
1. 确保 tag v1.4.0 指向 main 最新提交（没有就创建）；
2. 创建 Release（标题 + 说明取自 release/RELEASE_NOTES_v1.4.0.md）；
3. 上传三个资产：Stone_Setup.exe / Stone_Portable.zip / Stone_Source.zip；
4. 上传后逐个回读 digest，与本地 sha256 比对。

凭据取自 `git credential fill`，不落盘、不打印。
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
REPO = "liukexin2/stone-desktop-pet"
API = f"https://api.github.com/repos/{REPO}"
UPLOADS = "https://uploads.github.com/repos/{repo}/releases/{rid}/assets"
TAG = "v1.4.0"
NAME = "Stone v1.4.0"
NOTES = PROJECT_ROOT / "release" / "RELEASE_NOTES_v1.4.0.md"
ASSETS = [
    PROJECT_ROOT / "release" / "Stone_Setup.exe",
    PROJECT_ROOT / "release" / "Stone_Portable.zip",
    PROJECT_ROOT / "release" / "Stone_Source.zip",
]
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
        raise SystemExit(f"API {method} {url} 失败 {exc.code}: {detail[:500]}") from exc


def upload(url: str, token: str, path: Path) -> dict:
    data = path.read_bytes()
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/octet-stream",
            "Content-Length": str(len(data)),
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with OPENER.open(req, timeout=600) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise SystemExit(f"上传 {path.name} 失败 {exc.code}: {detail[:500]}") from exc


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    token = credential()
    for p in ASSETS:
        if not p.exists():
            raise SystemExit(f"缺少资产 {p}，先运行 tools/make_release_assets.py")

    # ---- 1. main 最新提交 ----
    branch = call("GET", f"{API}/branches/main", token)
    main_sha = branch["commit"]["sha"]
    print(f"main: {main_sha[:10]}")

    # ---- 2. tag ----
    try:
        ref = call("GET", f"{API}/git/ref/tags/{TAG}", token)
        tag_sha = ref["object"]["sha"]
        if tag_sha != main_sha:
            print(f"tag {TAG} 已存在但指向 {tag_sha[:10]}，与 main 不一致，停止（不擅自移动已有标签）")
            return 1
        print(f"tag {TAG} 已存在且指向 main")
    except SystemExit:
        call("POST", f"{API}/git/refs", token, {"ref": f"refs/tags/{TAG}", "sha": main_sha})
        print(f"已创建 tag {TAG} -> {main_sha[:10]}")

    # ---- 3. Release ----
    try:
        rel = call("GET", f"{API}/releases/tags/{TAG}", token)
        print(f"Release 已存在: #{rel['id']}，复用并补传资产")
    except SystemExit:
        rel = call(
            "POST",
            f"{API}/releases",
            token,
            {
                "tag_name": TAG,
                "name": NAME,
                "body": NOTES.read_text(encoding="utf-8"),
                "draft": False,
                "prerelease": False,
            },
        )
        print(f"已创建 Release #{rel['id']}")

    # ---- 4. 资产 ----
    existing = {a["name"]: a for a in call("GET", f"{API}/releases/{rel['id']}/assets", token)}
    for path in ASSETS:
        if path.name in existing:
            old = existing[path.name]
            call("DELETE", f"{API}/releases/assets/{old['id']}", token)
            print(f"  删除旧资产 {path.name}")
        url = UPLOADS.format(repo=REPO, rid=rel["id"]) + f"?name={path.name}"
        up = upload(url, token, path)
        print(f"  上传 {path.name}  {path.stat().st_size / 1024 / 1024:.2f} MiB  asset_id={up['id']}")

    # ---- 5. 回读校验 ----
    print("\n=== 线上资产校验 ===")
    ok = True
    for a in call("GET", f"{API}/releases/{rel['id']}/assets", token):
        path = next((p for p in ASSETS if p.name == a["name"]), None)
        if path is None:
            print(f"[SKIP] {a['name']}（本地无对应文件）")
            continue
        local = sha256(path)
        remote = (a.get("digest") or "").replace("sha256:", "")
        match = local == remote
        ok = ok and match
        print(f"[{'OK' if match else 'MISMATCH'}] {a['name']}  {a['size']} 字节  sha256={remote[:16]}…")

    print(f"\nRelease: {rel['html_url']}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
