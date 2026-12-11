# -*- coding: utf-8 -*-
"""关于页 / GitHub 更新：设置持久化、检查更新、拉取代码、代理与加速下载。

设置落 app_settings 表（整库备份会一起带走）。检查更新走 GitHub commits API；
拉取更新优先本地 git pull，非 git 工作区则下载分支 zip，覆盖白名单代码文件并留代码备份。
代理（IP/端口/账号密码）与加速（镜像前缀、超时、并发分片）对所有网络请求生效。
"""
import json
import os
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from importlib.metadata import PackageNotFoundError, version as pkg_version
from pathlib import Path

import config
from db import now, transaction

ROOT = config.ROOT
MAX_ZIP = 60 * 1024 * 1024
# 允许被更新覆盖的条目；data/、.workbuddy/、上传附件一律不动
SYNC_ITEMS = ("app.py", "config.py", "db.py", "schema.sql", "requirements.txt",
              "api", "services", "static", "scripts")

DEFAULTS = {
    "repo_url": config.REPO_URL,
    "repo_branch": config.REPO_BRANCH,
    "proxy_enabled": "0",
    "proxy_ip": "",
    "proxy_port": "",
    "proxy_user": "",
    "proxy_password": "",
    "mirror_enabled": "0",
    "mirror_prefix": "https://ghfast.top/",
    "timeout": "15",
    "concurrent": "4",
}
SETTINGS_KEYS = tuple(DEFAULTS)
SECRET_MASK = "******"


def _stamp():
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _set(conn, key, value, operator=""):
    conn.execute("""INSERT INTO app_settings(key,value,updated_by,updated_at) VALUES(?,?,?,?)
                    ON CONFLICT(key) DO UPDATE SET value=excluded.value,
                        updated_by=excluded.updated_by, updated_at=excluded.updated_at""",
                 (key, str(value), operator, now()))


def get_settings(conn, mask_secret=True):
    out = dict(DEFAULTS)
    for r in conn.execute("SELECT key, value FROM app_settings"):
        if r["key"] in DEFAULTS or r["key"].startswith("update_"):
            out[r["key"]] = r["value"]
    if mask_secret and out.get("proxy_password"):
        out["proxy_password"] = SECRET_MASK
    return out


def _check_int(value, key, low, high):
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{key} 必须是 {low}~{high} 的整数")
    if not low <= n <= high:
        raise ValueError(f"{key} 必须是 {low}~{high} 的整数")
    return str(n)


def save_settings(conn, data, operator=""):
    """只接受白名单键；密码传 ****** 表示不改；返回脱敏后的设置。"""
    if not isinstance(data, dict):
        raise ValueError("设置数据格式不正确")
    clean = {}
    for key in SETTINGS_KEYS:
        if key not in data:
            continue
        v = str(data[key] if data[key] is not None else "").strip()
        if key == "proxy_password" and v == SECRET_MASK:
            continue
        clean[key] = v
    if "repo_url" in clean:
        _repo_parts({"repo_url": clean["repo_url"]})
    if "mirror_prefix" in clean and clean["mirror_prefix"]:
        p = clean["mirror_prefix"]
        if not p.startswith(("http://", "https://")):
            raise ValueError("加速地址必须以 http:// 或 https:// 开头")
        clean["mirror_prefix"] = p if p.endswith("/") else p + "/"
    if "timeout" in clean:
        clean["timeout"] = _check_int(clean["timeout"], "超时秒数", 1, 120)
    if "concurrent" in clean:
        clean["concurrent"] = _check_int(clean["concurrent"], "并发分片数", 1, 8)
    if "proxy_port" in clean and clean["proxy_port"]:
        clean["proxy_port"] = _check_int(clean["proxy_port"], "代理端口", 1, 65535)
    merged = get_settings(conn, mask_secret=False)
    merged.update(clean)
    if merged.get("proxy_enabled") == "1" and not merged.get("proxy_ip"):
        raise ValueError("启用代理时必须填写代理 IP")
    with transaction(conn):
        for key, value in clean.items():
            _set(conn, key, value, operator)
    return get_settings(conn)


def _proxy_url(s):
    if s.get("proxy_enabled") != "1":
        return ""
    ip = str(s.get("proxy_ip") or "").strip()
    if not ip:
        return ""
    if ip.startswith(("http://", "https://", "socks5://")):
        url = ip
    else:
        port = str(s.get("proxy_port") or "").strip()
        url = "http://" + ip + (":" + port if port else "")
    user, pwd = str(s.get("proxy_user") or ""), str(s.get("proxy_password") or "")
    if user and pwd and pwd != SECRET_MASK and "://" in url and "@" not in url.split("://", 1)[1]:
        scheme, rest = url.split("://", 1)
        url = f"{scheme}://{urllib.parse.quote(user)}:{urllib.parse.quote(pwd)}@{rest}"
    return url


def _opener(s):
    proxy = _proxy_url(s)
    handler = (urllib.request.ProxyHandler({"http": proxy, "https": proxy}) if proxy
               else urllib.request.ProxyHandler({}))  # 空字典=不走系统代理
    return urllib.request.build_opener(handler)


def _timeout(s):
    try:
        return max(1, min(120, int(s.get("timeout") or 15)))
    except (TypeError, ValueError):
        return 15


def _repo_parts(s):
    p = urllib.parse.urlparse(str(s.get("repo_url") or ""))
    parts = [x for x in p.path.split("/") if x]
    if "github.com" not in p.netloc or len(parts) < 2:
        raise ValueError("仓库地址需为 https://github.com/owner/repo 形式")
    return parts[0], re.sub(r"\.git$", "", parts[1])


def _download_url(s):
    owner, repo = _repo_parts(s)
    branch = urllib.parse.quote(str(s.get("repo_branch") or "main"), safe="")
    raw = f"https://codeload.github.com/{owner}/{repo}/zip/refs/heads/{branch}"
    if s.get("mirror_enabled") == "1" and s.get("mirror_prefix"):
        return s["mirror_prefix"] + raw
    return raw


def _flask_version():
    try:
        return pkg_version("flask")
    except PackageNotFoundError:
        return "unknown"


def environment_info():
    """运行模式与实际启动方式自检：判断当前进程是否按预期方式启动（生产 waitress / 开发 app.run）。"""
    # config.PROD 由 serve.py 在 import config 前设置；sys.modules 兜底覆盖直接 waitress-serve app:app
    on_waitress = "waitress" in sys.modules
    prod = bool(config.PROD) or on_waitress
    try:
        wv = pkg_version("waitress")
    except PackageNotFoundError:
        wv = ""
    wsgi = ("waitress " + wv).strip() if on_waitress else "Flask 开发服务器 (app.run)"
    listen = f"{config.PROD_HOST}:{config.PROD_PORT}" if prod else f"{config.HOST}:{config.PORT}"
    secret_strong = config.SECRET_KEY != "pin-inventory-dev-secret-change-me" and len(config.SECRET_KEY) >= 24
    exposed = prod and config.PROD_HOST in ("0.0.0.0", "::")
    https_ok = (config.COOKIE_SECURE and bool(config.PROD_TRUSTED_PROXY)) if exposed else True
    checks = [
        {"label": "WSGI 服务器", "ok": prod == on_waitress, "detail": wsgi},
        {"label": "会话密钥", "ok": (secret_strong if prod else True),
         "detail": "环境变量强密钥" if secret_strong else "开发默认密钥（仅本机试用）"},
        {"label": "DEBUG", "ok": (not config.DEBUG) if prod else True,
         "detail": "已关闭" if not config.DEBUG else "开启中（生产禁用）"},
        {"label": "安全加固", "ok": prod == bool(config.PROD),
         "detail": "安全头 / CSP / 请求ID / 结构化日志 / 就绪探针" if config.PROD else "未启用（开发模式）"},
        {"label": "监听地址", "ok": True, "detail": listen},
        {"label": "反向代理 / HTTPS", "ok": https_ok,
         "detail": ("已配置 Secure Cookie + 可信代理" if https_ok else
                    "监听公网/全网卡但缺 PIN_COOKIE_SECURE 与 PIN_PROD_TRUSTED_PROXY") if exposed
                   else ("回环地址，无需 HTTPS" if prod else "本机开发，无需 HTTPS")},
    ]
    ok = all(c["ok"] for c in checks)
    if prod:
        hint = ("生产启动方式正确：waitress + 强密钥 + 安全加固已生效"
                if ok else "生产启动方式存在不符项，请按下方红叉项核对启动命令与环境变量")
    else:
        hint = "开发环境：Flask 内置服务器，仅用于本机开发/试用；上线改用 python serve.py"
    return {"mode": "production" if prod else "development",
            "label": "生产环境" if prod else "开发环境",
            "wsgi": wsgi, "listen": listen, "ok": ok, "hint": hint, "checks": checks}


def about_info(conn):
    s = get_settings(conn)
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    records = sum(conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables)
    return {
        "app_name": config.APP_NAME, "version": config.APP_VERSION,
        "python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
        "flask": _flask_version(),
        "root": str(ROOT), "db_path": str(config.DB_PATH),
        "db_size": config.DB_PATH.stat().st_size if config.DB_PATH.is_file() else 0,
        "host": config.HOST, "port": config.PORT,
        "tables": len(tables), "records": records,
        "repo_url": s["repo_url"], "branch": s["repo_branch"],
        "current_commit": s.get("update_commit", ""),
        "last_check": s.get("update_last_check", ""),
        "last_update": s.get("update_at", ""),
        "git_workspace": (ROOT / ".git").is_dir(),
        "proxy_enabled": s["proxy_enabled"], "mirror_enabled": s["mirror_enabled"],
        "environment": environment_info(),
    }


def check_update(conn, operator=""):
    """查 GitHub 分支最新 commit；失败返回 online=False 与原因，不抛断页面。"""
    s = get_settings(conn, mask_secret=False)
    owner, repo = _repo_parts(s)
    branch = urllib.parse.quote(str(s.get("repo_branch") or "main"), safe="")
    url = f"https://api.github.com/repos/{owner}/{repo}/commits/{branch}"
    req = urllib.request.Request(url, headers={
        "User-Agent": "pin-inventory-updater", "Accept": "application/vnd.github+json"})
    result = {"online": False, "repo_url": s["repo_url"], "branch": s["repo_branch"],
              "source": "github-api", "checked_at": now(),
              "current_commit": s.get("update_commit", ""), "latest_sha": "", "has_update": False}
    try:
        with _opener(s).open(req, timeout=_timeout(s)) as r:
            body = json.load(r)
        sha = str(body.get("sha") or "")
        commit = body.get("commit") or {}
        message = str(commit.get("message") or "").splitlines()[0][:120] if commit.get("message") else ""
        author = ((commit.get("author") or {}).get("date") or "")
        result.update({"online": True, "latest_sha": sha, "latest_message": message,
                       "latest_date": author,
                       "has_update": (not s.get("update_commit")) or s.get("update_commit") != sha})
        with transaction(conn):
            _set(conn, "update_last_check", result["checked_at"], operator)
            _set(conn, "update_latest_sha", sha, operator)
    except Exception as exc:
        result["error"] = f"检查更新失败: {exc}"
        with transaction(conn):
            _set(conn, "update_last_check", result["checked_at"], operator)
    return result


def _range_get(url, opener, timeout, start, end):
    req = urllib.request.Request(url, headers={
        "User-Agent": "pin-inventory-updater", "Range": f"bytes={start}-{end}"})
    with opener.open(req, timeout=timeout) as r:
        if r.status != 206:
            raise ValueError("服务端不支持分片，回退单连接")
        return r.read(MAX_ZIP)


def _fetch_zip(url, s):
    """并发分片下载（服务端支持 Accept-Ranges 时），否则单连接流式读；上限 60MB。"""
    opener = _opener(s)
    timeout = _timeout(s)
    parts = max(1, min(8, int(s.get("concurrent") or 4)))
    req = urllib.request.Request(url, headers={"User-Agent": "pin-inventory-updater"})
    with opener.open(req, timeout=timeout) as head:
        total = int(head.headers.get("Content-Length") or 0)
        accept = head.headers.get("Accept-Ranges", "")
    if accept == "bytes" and total and parts > 1 and total > 1024 * 1024:
        step = total // parts
        spans = [(i * step, (total - 1 if i == parts - 1 else (i + 1) * step - 1)) for i in range(parts)]
        try:
            with ThreadPoolExecutor(max_workers=parts) as ex:
                chunks = list(ex.map(lambda sp: _range_get(url, opener, timeout, sp[0], sp[1]), spans))
            data = b"".join(chunks)
            if len(data) <= MAX_ZIP:
                return data, len(chunks)
        except Exception:
            pass  # 分片不被支持就落回单连接，不让加速设置把更新卡死
    with opener.open(req, timeout=timeout) as r:
        data = r.read(MAX_ZIP + 1)
    if len(data) > MAX_ZIP:
        raise ValueError("更新包超过 60MB 限制")
    return data, 1


def _atomic_copy(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".wb_tmp")
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)  # 原子替换，改坏可用 code_backup 回滚


def _backup_code():
    config.ensure_dirs()
    path = config.EXPORT_DIR / f"code_backup_{_stamp()}.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for item in SYNC_ITEMS:
            p = ROOT / item
            if p.is_dir():
                for f in p.rglob("*"):
                    if f.is_file() and "__pycache__" not in f.parts:
                        z.write(f, f.relative_to(ROOT))
            elif p.is_file():
                z.write(p, Path(item))
    return path


def _sync_code(src_root):
    copied = []
    for item in SYNC_ITEMS:
        sp = src_root / item
        if sp.is_dir():
            for f in sp.rglob("*"):
                if f.is_file() and "__pycache__" not in f.parts:
                    rel = f.relative_to(src_root)
                    _atomic_copy(f, ROOT / rel)
                    copied.append(str(rel).replace("\\", "/"))
        elif sp.is_file():
            _atomic_copy(sp, ROOT / item)
            copied.append(item)
    return copied


def pull_update(conn, operator=""):
    """拉取更新：git 工作区走 git pull；否则下载分支 zip 覆盖白名单代码文件。"""
    s = get_settings(conn, mask_secret=False)
    _repo_parts(s)  # 提前校验仓库地址
    branch = str(s.get("repo_branch") or "main")
    if not s.get("update_latest_sha"):
        check_update(conn, operator)  # 没检查过就顺带取一次最新提交号，失败不阻断拉取
        s = get_settings(conn, mask_secret=False)
    commit = s.get("update_latest_sha", "")
    if (ROOT / ".git").is_dir():
        env = os.environ.copy()
        proxy = _proxy_url(s)
        if proxy:
            env["http_proxy"] = env["https_proxy"] = proxy
        try:
            cp = subprocess.run(["git", "-C", str(ROOT), "pull", "--ff-only", "origin", branch],
                                capture_output=True, text=True, timeout=_timeout(s) * 4, env=env)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ValueError(f"git pull 执行失败: {exc}")
        if cp.returncode:
            raise ValueError("git pull 失败: " + (cp.stderr or cp.stdout or "")[:400])
        with transaction(conn):
            _set(conn, "update_commit", commit, operator)
            _set(conn, "update_at", now(), operator)
            _set(conn, "update_mode", "git", operator)
        return {"mode": "git", "branch": branch, "repo_url": s["repo_url"], "commit": commit,
                "output": (cp.stdout or "").strip()[:400], "restart_required": True}

    url = _download_url(s)
    data, used_parts = _fetch_zip(url, s)
    with tempfile.TemporaryDirectory(prefix="pin_upd_") as d:
        tmp = Path(d)
        zpath = tmp / "update.zip"
        zpath.write_bytes(data)
        try:
            with zipfile.ZipFile(zpath) as zf:
                names = zf.namelist()
                if not names:
                    raise ValueError("更新包为空")
                for n in names:
                    parts = Path(n).parts
                    if Path(n).is_absolute() or ".." in parts:
                        raise ValueError("更新包含非法路径，已中止")
                top = names[0].split("/")[0]
                zf.extractall(tmp / "src")
            src_root = tmp / "src" / top
            if not src_root.is_dir():
                raise ValueError("更新包结构异常（缺少顶层目录）")
            backup = _backup_code()
            copied = _sync_code(src_root)
        except Exception as exc:
            raise ValueError(f"更新包处理失败: {exc}")
    with transaction(conn):
        _set(conn, "update_commit", commit, operator)
        _set(conn, "update_at", now(), operator)
        _set(conn, "update_mode", "zip", operator)
        _set(conn, "update_operator", operator, operator)
    return {"mode": "zip", "branch": branch, "repo_url": s["repo_url"], "url": url,
            "commit": commit, "parts": used_parts, "files": len(copied),
            "backup": str(backup), "synced": copied[:20], "restart_required": True}
