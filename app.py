#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""WorkBuddy 签到助手 —— 独立轻量版。

仅负责 WorkBuddy（国内版）一家签到：打开自动查状态，一个按钮领取，
可选每天 09:10 静默自动签到（Windows 计划任务，无常驻进程）。
全程只用 Python 标准库，不打开客户端、不保存账号密码。
"""
from __future__ import annotations

import html
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from tkinter import messagebox
from typing import Any

# --------------------------------------------------------------------------- #
# 常量
# --------------------------------------------------------------------------- #
VERSION = "1.0.0"
APP_TITLE = "WorkBuddy 签到助手"
TASK_NAME = "WorkBuddyCheckin_Daily"
TASK_TIME = "09:10"
HTTP_TIMEOUT = 20
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

FROZEN = bool(getattr(sys, "frozen", False))
BASE_DIR = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent
RES_DIR = Path(getattr(sys, "_MEIPASS", BASE_DIR))
# 运行时日志与状态写到系统临时目录，不在程序目录生成任何文件夹
import tempfile  # noqa: E402
RUNTIME_DIR = Path(tempfile.gettempdir()) / "WorkBuddyCheckin"
LOG_DIR = RUNTIME_DIR / "logs"
STATE_DIR = RUNTIME_DIR / "state"
HELPER_JS = RES_DIR / "wb_helper.js"
ICON_FILE = RES_DIR / "app.ico"


def _asset(name: str) -> Path:
    """内置图片资源：打包后在 _MEIPASS，源码模式在脚本旁。"""
    direct = RES_DIR / name
    if direct.is_file():
        return direct
    return Path(__file__).resolve().parent / name

# 配色（极简白：黑白 + 一点蓝）
BG = "#fafaf9"
SURFACE = "#ffffff"
TEXT = "#18181b"
MUTED = "#5f6368"
LINE = "#e4e4e7"
PRIMARY = "#2563eb"
PRIMARY_DARK = "#1d4ed8"
SUCCESS = "#16a34a"
DONE_BG = "#dcfce7"
DONE_FG = "#15803d"
WARN = "#d97706"
HINT_BG = "#fffbeb"
HINT_LINE = "#fde68a"
HINT_TEXT = "#92400e"

# 状态
ST_CHECKING = "checking"
ST_READY = "ready"
ST_ALREADY = "already"
ST_CLAIMED = "claimed"
ST_NOLOGIN = "nologin"
ST_ERROR = "error"


# --------------------------------------------------------------------------- #
# 错误 / 数据
# --------------------------------------------------------------------------- #
class CheckinError(Exception):
    def __init__(self, message: str, hint: str = ""):
        super().__init__(message)
        self.hint = hint


@dataclass
class Session:
    token: str
    uid: str
    domain: str
    expires: str


@dataclass
class Result:
    state: str = ST_ERROR
    message: str = ""
    credits: int | None = None
    streak: int | None = None
    total: int | None = None
    hint: str = ""
    at: str = ""


# --------------------------------------------------------------------------- #
# 路径与运行时探测（Windows / macOS 双平台）
# --------------------------------------------------------------------------- #
IS_WIN = sys.platform.startswith("win")
IS_MAC = sys.platform == "darwin"


def _localappdata() -> Path:
    if IS_WIN:
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    return Path.home() / "Library" / "Application Support"


# 登录态文件候选位置（已知写法，命中即用，最快）。
# Windows：%LOCALAPPDATA%\CodeBuddyExtension\Data\Public\auth\workbuddy-desktop.info
# macOS（2026-12-12 用户实机确认，macOS 12.7.6 / Intel）：
#   ~/Library/Application Support/CodeBuddyExtension/Data/Public/auth/workbuddy-desktop.info
#   路径结构与 Windows 完全一致，只是根目录不同。
#   另外两个目录实测无用：WorkBuddy/ 是空的，com.tencent.workbuddy.mac/ 只有 TSS 临时文件。
_MAC_APP_SUPPORT = Path.home() / "Library" / "Application Support"
_MAC_BUDDY_ROOTS = (
    _MAC_APP_SUPPORT / "CodeBuddyExtension",
    _MAC_APP_SUPPORT / "WorkBuddy",
    _MAC_APP_SUPPORT / "com.tencent.workbuddy.mac",
)
# 每个根目录下，登录态文件可能的相对路径（按可能性排序）
_MAC_AUTH_RELATIVE = (
    Path("Data") / "Public" / "auth" / "workbuddy-desktop.info",
    Path("auth") / "workbuddy-desktop.info",
    Path("Data") / "auth" / "workbuddy-desktop.info",
    Path("Public") / "auth" / "workbuddy-desktop.info",
    Path("workbuddy-desktop.info"),
)
_AUTH_CANDIDATES = [
    # Windows
    _localappdata() / "CodeBuddyExtension" / "Data" / "Public" / "auth" / "workbuddy-desktop.info",
]
for _root in _MAC_BUDDY_ROOTS:
    for _rel in _MAC_AUTH_RELATIVE:
        _AUTH_CANDIDATES.append(_root / _rel)

# 认定为「登录态文件」的特征：文件名或所在路径带这些关键词
_AUTH_NAME_HINTS = ("workbuddy", "codebuddy", "buddy", "tencent")
_AUTH_FILE_HINTS = ("workbuddy-desktop.info", "desktop.info", "auth.json", "session.enc")
# 扫描时跳过的目录（体积大、无关）
_SKIP_DIRS = {"node_modules", "Cache", "Code Cache", "GPUCache", "CachedData",
              "CachedExtensionVSIXs", "logs", "Crashpad", "blob_storage", "Local Storage"}


def _scan_root() -> list[Path]:
    """可能存放客户端数据的根目录，按优先级排列。"""
    home = Path.home()
    if IS_MAC:
        return [
            home / "Library" / "Application Support",
            home / "Library" / "Preferences",
            home / "Library" / "Caches",
            home / ".config",
        ]
    if IS_WIN:
        return [
            _localappdata(),
            Path(os.environ.get("APPDATA", home / "AppData" / "Roaming")),
            home / ".workbuddy",
        ]
    return [home / ".config", home / ".local" / "share"]


_AUTH_SCAN_CACHE: dict[str, Any] = {"at": 0.0, "paths": []}
_SCAN_TTL = 30.0  # 模糊扫描较慢，30 秒内复用结果


def _discover_auth_files(max_depth: int = 5, force: bool = False) -> list[Path]:
    """在客户端数据目录里模糊搜索登录态文件。

    不写死文件名：只要路径里带 workbuddy / codebuddy，且文件名像凭据
    （desktop.info / auth.json / session.enc 等），就收进候选。
    这样客户端换目录名或文件名也能自适应。

    扫描一次可能要几秒，所以结果缓存 30 秒；诊断时用 force=True 强制刷新。
    """
    now = time.monotonic()
    if not force and _AUTH_SCAN_CACHE["paths"] and now - _AUTH_SCAN_CACHE["at"] < _SCAN_TTL:
        return list(_AUTH_SCAN_CACHE["paths"])

    found: list[Path] = []
    seen: set[str] = set()
    for root in _scan_root():
        if not root.is_dir():
            continue
        base_depth = len(root.parts)
        try:
            for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
                current = Path(dirpath)
                depth = len(current.parts) - base_depth
                if depth >= max_depth:
                    dirnames[:] = []
                    continue
                # 剪枝：跳过无关的大目录
                dirnames[:] = [d for d in dirnames
                               if d not in _SKIP_DIRS and not d.startswith(".")]
                low_path = str(current).lower()
                in_buddy_dir = any(h in low_path for h in _AUTH_NAME_HINTS)
                for name in filenames:
                    low = name.lower()
                    looks_like_auth = any(low.endswith(h) for h in _AUTH_FILE_HINTS)
                    if not looks_like_auth:
                        continue
                    if not (in_buddy_dir or any(h in low for h in _AUTH_NAME_HINTS)):
                        continue
                    path = current / name
                    key = str(path)
                    if key in seen:
                        continue
                    seen.add(key)
                    found.append(path)
        except OSError:
            continue

    _AUTH_SCAN_CACHE["at"] = now
    _AUTH_SCAN_CACHE["paths"] = found
    return list(found)


def auth_file() -> Path | None:
    """每次调用都重新探测，这样「先开程序、后登录客户端」也能读到。"""
    for path in auth_candidates():
        if path.is_file():
            return path
    for path in _discover_auth_files():
        if path.is_file():
            return path
    return None


def auth_candidates() -> list[Path]:
    """已知的候选位置（只返回当前平台相关的，报错时列出）。"""
    out = []
    for path in dict.fromkeys(_AUTH_CANDIDATES):
        in_mac_roots = any(str(path).startswith(str(r)) for r in _MAC_BUDDY_ROOTS)
        if in_mac_roots and not IS_MAC:
            continue
        if not in_mac_roots and IS_MAC and "CodeBuddyExtension" in str(path):
            # Windows 的 LOCALAPPDATA 路径在 Mac 上无意义
            if "AppData" in str(path):
                continue
        out.append(path)
    return out


def list_buddy_dirs(max_files: int = 25) -> list[tuple[Path, list[str]]]:
    """列出 macOS 上三个已知数据目录里实际有什么文件（诊断用）。

    即使登录态文件名与预期不同，也能从这份清单里看出来。
    只列相对路径与大小，不读内容。
    """
    result: list[tuple[Path, list[str]]] = []
    for root in _MAC_BUDDY_ROOTS:
        if not root.is_dir():
            continue
        entries: list[str] = []
        base_depth = len(root.parts)
        denied = False
        try:
            for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
                current = Path(dirpath)
                depth = len(current.parts) - base_depth
                if depth >= 4:
                    dirnames[:] = []
                dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
                for name in sorted(filenames):
                    path = current / name
                    try:
                        size = path.stat().st_size
                    except OSError:
                        size = 0
                    entries.append(f"{path.relative_to(root)}  ({size} 字节)")
                    if len(entries) >= max_files:
                        break
                if len(entries) >= max_files:
                    break
        except PermissionError:
            denied = True
        except OSError:
            pass
        if denied and not entries:
            entries = ["（没有读取权限）"]
        result.append((root, entries))
    return result


def scan_report(force: bool = True) -> dict:
    """完整扫描报告：已知候选 + 模糊搜索命中 + 已知目录清单。"""
    known = [(p, p.is_file()) for p in auth_candidates()]
    discovered = [p for p in _discover_auth_files(force=force) if p.is_file()]
    return {"known": known, "discovered": discovered, "dirs": list_buddy_dirs()}


def _clean_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("NODE_", "ELECTRON_", "WORKBUDDY_"))}
    env["ELECTRON_RUN_AS_NODE"] = "1"
    return env


def _run_helper(runtime: Path, request: dict) -> dict:
    if not HELPER_JS.is_file():
        raise CheckinError("工具文件缺失：wb_helper.js",
                           hint="请重新下载安装包，确保程序完整。")
    code = HELPER_JS.read_text(encoding="utf-8")
    payload = json.dumps(dict(request, version=1), ensure_ascii=True).encode("ascii")
    try:
        done = subprocess.run(
            [str(runtime), "-e", code], input=payload, capture_output=True,
            timeout=30, env=_clean_env(), creationflags=NO_WINDOW,
        )
    except subprocess.TimeoutExpired as exc:
        raise CheckinError("凭据解密超时",
                           hint="重启电脑后再试，或打开一次 WorkBuddy 重新登录。") from exc
    except OSError as exc:
        raise CheckinError(f"无法启动 WorkBuddy 运行时：{exc}",
                           hint="确认客户端安装完整；装在非常规位置时，可设 WORKBUDDY_EXE 指向客户端程序。") from exc
    out = done.stdout.decode("utf-8", "replace")[:65536]
    for line in reversed(out.splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            cand = json.loads(line)
        except ValueError:
            continue
        if isinstance(cand, dict) and cand.get("version") == 1:
            return cand
    err = done.stderr.decode("utf-8", "replace").strip()[:200]
    raise CheckinError("凭据解密失败（运行时没有返回）" + (f"：{err}" if err else ""),
                       hint="打开一次 WorkBuddy 确认能正常登录。")


def _parse_ver(name: str) -> tuple[int, ...] | None:
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", name)
    return tuple(int(x) for x in m.groups()) if m else None


def _registry_roots() -> list[Path]:
    try:
        import winreg
    except ImportError:
        return []
    roots: list[Path] = []
    hives = (
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    )
    for hive, key_path in hives:
        try:
            parent = winreg.OpenKey(hive, key_path)
        except OSError:
            continue
        with parent:
            for index in range(winreg.QueryInfoKey(parent)[0]):
                try:
                    entry = winreg.OpenKey(parent, winreg.EnumKey(parent, index))
                except OSError:
                    continue
                with entry:
                    def val(name: str) -> str:
                        try:
                            return str(winreg.QueryValueEx(entry, name)[0] or "")
                        except OSError:
                            return ""

                    if "workbuddy" not in val("DisplayName").replace(" ", "").lower():
                        continue
                    for raw in (val("DisplayIcon"), val("UninstallString")):
                        cand = raw.strip().strip('"').split(",")[0].strip().strip('"')
                        if cand.lower().endswith(".exe") and Path(cand).is_file():
                            roots.append(Path(cand).parent)
                    loc = val("InstallLocation").strip().strip('"')
                    if loc and Path(loc).is_dir():
                        roots.append(Path(loc))
    return roots


def find_runtimes() -> list[Path]:
    override = os.environ.get("WORKBUDDY_EXE")
    if override:
        p = Path(override)
        return [p] if p.is_file() else []
    if IS_MAC:
        return _find_runtimes_mac()
    return _find_runtimes_win()


def _collect_versions(root: Path, exe_names: tuple[str, ...]) -> list[Path]:
    """在一个安装根目录里找可执行文件，versions/<版本> 优先且按版本倒序。"""
    found: list[Path] = []
    versions = root / "versions"
    if versions.is_dir():
        cands: list[tuple[tuple[int, ...], Path]] = []
        try:
            children = list(versions.iterdir())
        except OSError:
            children = []
        for child in children:
            ver = _parse_ver(child.name)
            if not ver:
                continue
            for name in exe_names:
                path = child / name
                if path.is_file():
                    cands.append((ver, path))
                    break
        found += [p for _, p in sorted(cands, key=lambda x: x[0], reverse=True)]
    for name in exe_names:
        path = root / name
        if path.is_file():
            found.append(path)
    return found


def _find_runtimes_win() -> list[Path]:
    roots = _registry_roots()
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                 os.environ.get("ProgramW6432"), str(_localappdata() / "Programs")):
        if base:
            roots.append(Path(base) / "WorkBuddy")
    for drive in "CDEF":
        for folder in ("Program Files", "ProgramFiles", "ProgramFiles64", "apps"):
            roots.append(Path(f"{drive}:\\{folder}") / "WorkBuddy")
    exe_names = ("WorkBuddy-app.exe", "WorkBuddy.exe")
    found: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        if not root.is_dir() or str(root).casefold() in seen:
            continue
        seen.add(str(root).casefold())
        found += _collect_versions(root, exe_names)
    return found


def _find_runtimes_mac() -> list[Path]:
    """macOS 上客户端是标准 Electron 应用（Bundle ID com.workbuddy.workbuddy）。

    真机实测（macOS 26 / WorkBuddy 5.1.2）：
      /Applications/WorkBuddy.app/Contents/MacOS/Electron   ← 唯一的 Mach-O 可执行文件
      /Applications/WorkBuddy.app/Contents/Resources/app.asar
    主程序名就是 Electron，没有 versions/ 目录。
    Electron 程序支持 ELECTRON_RUN_AS_NODE=1 + -e 执行脚本，正好用来解密。
    """
    app_roots = [
        Path("/Applications/WorkBuddy.app"),
        Path.home() / "Applications" / "WorkBuddy.app",
        Path("/Applications/CodeBuddy.app"),
        Path.home() / "Applications" / "CodeBuddy.app",
        Path("/Applications/WorkBuddy CN.app"),
    ]
    # 再从 /Applications 里模糊找带 workbuddy / codebuddy 的 .app
    for base in (Path("/Applications"), Path.home() / "Applications"):
        if not base.is_dir():
            continue
        try:
            for entry in base.iterdir():
                name = entry.name.lower()
                if entry.suffix == ".app" and ("workbuddy" in name or "codebuddy" in name):
                    app_roots.append(entry)
        except OSError:
            pass

    found: list[Path] = []
    seen: set[str] = set()
    for app in app_roots:
        if not app.is_dir() or str(app) in seen:
            continue
        seen.add(str(app))
        macos = app / "Contents" / "MacOS"
        if not macos.is_dir():
            continue
        # 先按 Info.plist 里的 CFBundleExecutable 找，最准
        exe_name = _mac_bundle_executable(app)
        candidates = [exe_name] if exe_name else []
        # 再兜常见的 Electron 入口名
        candidates += ["Electron", "WorkBuddy-app", "WorkBuddy", "CodeBuddy"]
        for name in dict.fromkeys(candidates):
            path = macos / name
            if path.is_file():
                found.append(path)
                break
    return found


def _mac_bundle_executable(app: Path) -> str:
    """读 .app/Contents/Info.plist 的 CFBundleExecutable（用 plistlib，标准库）。"""
    import plistlib
    plist = app / "Contents" / "Info.plist"
    if not plist.is_file():
        return ""
    try:
        with open(plist, "rb") as handle:
            data = plistlib.load(handle)
        return str(data.get("CFBundleExecutable") or "")
    except Exception:  # noqa: BLE001
        return ""


# --------------------------------------------------------------------------- #
# 会话 / 接口
# --------------------------------------------------------------------------- #
# refresh_token 兜底方案
# ----------------------
# 背景：新版客户端把 accessToken 存成 AES-256-GCM 信封，解钥只在客户端进程里。
# Windows 上可以借客户端的 Electron 运行时解开；但 macOS 版客户端**不存在**
# 那个原生绑定（electron_browser_workbuddy_storage），借运行时行不通。
#
# 参考 onlyveyou/wb-checkin 的做法：既然 refreshToken 常常是明文，
# 就直接用官方接口换一个新的 accessToken：
#     POST /v2/plugin/auth/token/refresh   header: X-Refresh-Token
# 这样完全不依赖 Electron 原生绑定，Windows / macOS 通用。
_REFRESH_ENDPOINT = "/v2/plugin/auth/token/refresh"
_ALLOWED_HOSTS = ("www.codebuddy.cn", "www.workbuddy.cn", "www.workbuddy.ai")
_REFRESH_CACHE_FILE = STATE_DIR / "refresh_cache.json"


def _plain(value: Any) -> str:
    """取字符串凭据；信封对象一律视为不可用。"""
    if isinstance(value, str) and value.strip():
        return value.strip()
    return ""


def _refresh_token_from_info(info: dict, auth: dict) -> tuple[str, str] | None:
    """用 refreshToken 换新 accessToken。成功返回 (accessToken, refreshToken)。"""
    refresh = _plain(auth.get("refreshToken")) or _plain(auth.get("refresh_token"))
    if not refresh:
        # 也看看有没有缓存的 refreshToken（上次刷新拿到的）
        cached = _load_refresh_cache()
        refresh = cached.get("refresh_token", "")
        if not refresh:
            return None

    domain = str(auth.get("domain") or "www.workbuddy.cn").strip()
    if domain not in _ALLOWED_HOSTS:
        domain = "www.workbuddy.cn"

    account = info.get("account") or {}
    headers = {
        "X-Refresh-Token": refresh,
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": UA,
    }
    uid = _plain(account.get("uid"))
    if uid:
        headers["X-User-Id"] = uid
    headers["X-Domain"] = domain

    req = urllib.request.Request("https://" + domain + _REFRESH_ENDPOINT,
                                 data=b"{}", headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as response:
            payload = json.loads(response.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        # 401/403 说明 refreshToken 也过期了，交给上层给出「重新登录」提示
        return None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return None

    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        return None
    access = _plain(data.get("accessToken")) or _plain(data.get("access_token"))
    new_refresh = (_plain(data.get("refreshToken")) or _plain(data.get("refresh_token"))
                   or refresh)
    if not access:
        return None
    return access, new_refresh


def _load_refresh_cache() -> dict:
    try:
        if _REFRESH_CACHE_FILE.is_file():
            data = json.loads(_REFRESH_CACHE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except (OSError, ValueError):
        pass
    return {}


def _remember_refresh_token(info: dict, refresh_token: str) -> None:
    """把刷新得到的 refreshToken 记到临时目录，避免下次还得重新读客户端。

    只存 refreshToken（不含 accessToken），写在系统临时目录，不落程序目录。
    """
    if not refresh_token:
        return
    try:
        account = info.get("account") or {}
        auth = info.get("auth") or {}
        _REFRESH_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        _REFRESH_CACHE_FILE.write_text(json.dumps({
            "refresh_token": refresh_token,
            "uid": str(account.get("uid") or ""),
            "domain": str(auth.get("domain") or "www.workbuddy.cn"),
            "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }, ensure_ascii=False), encoding="utf-8")
        try:
            os.chmod(_REFRESH_CACHE_FILE, 0o600)
        except OSError:
            pass
    except OSError:
        pass


def export_credential(path: Path) -> str:
    """把当前可用的凭据（refreshToken 等）导出成一个文件，便于换机器使用。

    只导出续期所需的 refreshToken / uid / domain，不含 accessToken，
    也不含任何客户端原始密文。文件权限设为仅本人可读。
    """
    # 先尝试从客户端登录态读一次，补全 uid / domain 并把 refreshToken 解密进缓存
    auth_path = auth_file()
    info: dict = {}
    if auth_path is not None:
        try:
            with open(auth_path, "r", encoding="utf-8") as handle:
                info = json.load(handle)
        except (OSError, ValueError):
            info = {}

    auth = info.get("auth") or {}
    account = info.get("account") or {}
    uid = str(account.get("uid") or "")
    domain = str(auth.get("domain") or "www.workbuddy.cn")

    if auth:
        rt_field = auth.get("refreshToken") or auth.get("refresh_token")
        rt = _plain(rt_field)
        if rt:
            _remember_refresh_token(info, rt)
        elif isinstance(rt_field, dict):
            # 加密信封：借客户端运行时解开（Windows 可行）
            for runtime in find_runtimes():
                try:
                    reply = _run_helper(runtime, {"operation": "decrypt", "value": rt_field})
                    rt = str(reply.get("accessToken") or "")
                    if rt:
                        _remember_refresh_token(info, rt)
                        break
                except CheckinError:
                    continue

    data = _load_refresh_cache()
    if not data.get("refresh_token"):
        raise CheckinError("没有可导出的凭据",
                           hint="请先在装有 WorkBuddy 并已登录的电脑上运行本工具一次。")

    payload = {
        "type": "workbuddy-checkin-credential",
        "version": 1,
        "refresh_token": data["refresh_token"],
        "uid": data.get("uid") or uid,
        "domain": data.get("domain") or domain,
        "exported_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "note": "仅用于本人在自己账号上签到，请勿分享。有效期与客户端登录态一致。",
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return str(path)


def import_credential(path: Path) -> str:
    """导入导出的凭据文件，写入本机缓存，之后即可直接签到。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CheckinError(f"凭据文件读取失败：{exc}",
                           hint="确认选择的是本工具导出的 .json 文件。") from exc
    if not isinstance(data, dict) or data.get("type") != "workbuddy-checkin-credential":
        raise CheckinError("这不是本工具导出的凭据文件",
                           hint="请选择在 Windows 上用「导出凭据」生成的文件。")
    refresh = _plain(data.get("refresh_token"))
    if not refresh:
        raise CheckinError("凭据文件里没有有效的 refreshToken", hint="请重新导出。")

    domain = str(data.get("domain") or "www.workbuddy.cn")
    if domain not in _ALLOWED_HOSTS:
        domain = "www.workbuddy.cn"

    # 先验证能不能用，避免导入一份过期凭据还显示成功
    session = Session(token="", uid=str(data.get("uid") or ""), domain=domain, expires="")
    _REFRESH_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    _REFRESH_CACHE_FILE.write_text(json.dumps({
        "refresh_token": refresh,
        "uid": session.uid,
        "domain": domain,
        "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }, ensure_ascii=False), encoding="utf-8")
    try:
        os.chmod(_REFRESH_CACHE_FILE, 0o600)
    except OSError:
        pass

    token = _refresh_with_cached(session)
    if not token:
        try:
            _REFRESH_CACHE_FILE.unlink()
        except OSError:
            pass
        raise CheckinError("凭据已失效",
                           hint="这份凭据可能已过期，请在 Windows 上重新登录后导出新的。")
    return "凭据导入成功，现在可以直接签到了。"


def _session_from_cache() -> Session | None:
    """完全依赖缓存的 refreshToken 建立会话（不需要客户端、不需要解密）。

    这是跨平台兜底：在任一台机器上成功解密过一次后，refreshToken 被缓存在
    临时目录；之后即便换到解不开信封的环境（例如 macOS），也能靠它续期签到。
    """
    cached = _load_refresh_cache()
    refresh = cached.get("refresh_token", "")
    if not refresh:
        return None
    domain = cached.get("domain") or "www.workbuddy.cn"
    if domain not in _ALLOWED_HOSTS:
        domain = "www.workbuddy.cn"
    session = Session(token="", uid=cached.get("uid", ""), domain=domain, expires="")
    token = _refresh_with_cached(session)
    if not token:
        return None
    session.token = token
    return session


def read_session() -> Session:
    auth_path = auth_file()
    if auth_path is None:
        # 跨平台兜底：没有可读的客户端登录态，但之前缓存过 refreshToken 时直接续期
        session = _session_from_cache()
        if session is not None:
            return session
        hint = "请先打开一次 WorkBuddy 并登录，之后本工具就能一直用这份登录态签到。"
        others = [p for p in _discover_auth_files() if p.is_file()]
        if others:
            hint = ("找到了疑似登录文件但无法识别：" + str(others[0].name)
                    + "。请运行 --diagnose 把输出反馈给开发者。")
        raise CheckinError("本机没有找到 WorkBuddy 登录态", hint=hint)
    try:
        with open(auth_path, "r", encoding="utf-8") as handle:
            info = json.load(handle)
    except (OSError, ValueError) as exc:
        raise CheckinError(f"读取登录态失败：{exc}", hint="客户端可能正在写入，稍后再试。") from exc

    auth = info.get("auth") or {}
    account = info.get("account") or {}
    field = auth.get("accessToken")
    if not field:
        raise CheckinError("WorkBuddy 处于未登录状态", hint="打开一次 WorkBuddy 完成登录。")

    token = ""
    if isinstance(field, str) and field.strip():
        token = field.strip()
        # 明文场景也顺手缓存 refreshToken，供 401 时刷新
        rt = _plain(auth.get("refreshToken")) or _plain(auth.get("refresh_token"))
        if rt:
            _remember_refresh_token(info, rt)
    elif isinstance(field, dict):
        runtimes = find_runtimes()
        first_error = ""
        for runtime in runtimes:
            reply: dict = {}
            try:
                reply = _run_helper(runtime, {"operation": "decrypt", "value": field})
                if reply.get("ok"):
                    token = str(reply.get("accessToken") or "")
                    if token:
                        # 顺带解开 refreshToken 并缓存：两者共用同一把密钥（keyId 相同），
                        # 解开的 refreshToken 之后可用于 /v2/plugin/auth/token/refresh 续期，
                        # 让工具在 accessToken 过期后仍能自愈。
                        rt_field = auth.get("refreshToken") or auth.get("refresh_token")
                        if isinstance(rt_field, dict):
                            try:
                                rt_reply = _run_helper(
                                    runtime, {"operation": "decrypt", "value": rt_field})
                                rt = str(rt_reply.get("accessToken") or "")
                                if rt:
                                    _remember_refresh_token(info, rt)
                            except CheckinError:
                                pass
                        elif _plain(rt_field):
                            _remember_refresh_token(info, _plain(rt_field))
                        break
            except CheckinError as exc:
                if not first_error:
                    first_error = str(exc)
            reason = str(reply.get("reason") or "") if isinstance(reply, dict) else ""
            if reason and not first_error:
                first_error = reason

        # 解密失败时走 refresh_token 兜底（见 _refresh_token_from_info 说明）。
        if not token:
            refresh = _refresh_token_from_info(info, auth)
            if refresh:
                token, new_refresh = refresh
                _remember_refresh_token(info, new_refresh)
            else:
                hint = "打开一次 WorkBuddy 确认能正常登录。"
                if IS_MAC:
                    hint = ("macOS 上无法借客户端运行时解密凭据（客户端未提供该能力）。"
                            "请先用 Windows 电脑登录一次本工具，或在 Windows 上使用。")
                elif not runtimes:
                    hint = ("找不到 WorkBuddy 客户端程序。确认安装完整，"
                            "或设置环境变量 WORKBUDDY_EXE 指向客户端可执行文件。")
                raise CheckinError(first_error or "凭据解密失败", hint=hint)
    elif auth.get("refreshToken") or auth.get("refresh_token"):
        # accessToken 缺失但存在 refreshToken（可能是加密的），交给兜底刷新
        refresh = _refresh_token_from_info(info, auth)
        if refresh:
            token, new_refresh = refresh
            _remember_refresh_token(info, new_refresh)
        else:
            raise CheckinError("WorkBuddy 处于未登录状态", hint="打开一次 WorkBuddy 完成登录。")
    else:
        raise CheckinError("登录态格式无法识别", hint="请打开一次 WorkBuddy 重新登录。")

    expires = ""
    exp = auth.get("expiresAt")
    if isinstance(exp, (int, float)) and exp > 0:
        expires = datetime.fromtimestamp(exp / 1000).strftime("%Y-%m-%d %H:%M")
        # accessToken 过期时先试 refreshToken 续期，续不上再报错
        if exp / 1000 < time.time():
            renewed = _refresh_with_cached(Session(token=token, uid=str(account.get("uid") or ""),
                                                   domain=str(auth.get("domain")
                                                              or "www.workbuddy.cn"),
                                                   expires=expires))
            if not renewed:
                raise CheckinError("WorkBuddy 登录态已过期",
                                   hint="打开一次 WorkBuddy（保持登录）即可自动续期，再回来重试。")
            token = renewed
    return Session(token=token, uid=str(account.get("uid") or ""),
                   domain=str(auth.get("domain") or "www.workbuddy.cn"), expires=expires)


def _raw_post(session: Session, path: str) -> tuple[int, dict, str]:
    headers = {
        "Authorization": "Bearer " + session.token,
        "X-User-Id": session.uid,
        "X-Domain": session.domain,
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": UA,
    }
    req = urllib.request.Request("https://" + session.domain + path,
                                 data=b"{}", headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as response:
            text = response.read().decode("utf-8", "replace")
            status = response.status
    except urllib.error.HTTPError as exc:
        text = exc.read().decode("utf-8", "replace")
        status = exc.code
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise CheckinError(f"网络请求失败：{exc}",
                           hint=f"请检查网络或代理是否能访问 {session.domain}。") from exc
    try:
        data = json.loads(text)
    except ValueError:
        data = {}
    return status, (data if isinstance(data, dict) else {}), text


def _post(session: Session, path: str) -> tuple[int, dict, str]:
    """POST 到官方接口；遇到 401 时用 refreshToken 换新 token 重试一次。"""
    status, data, text = _raw_post(session, path)
    if status not in (401, 403):
        return status, data, text

    refreshed = _refresh_with_cached(session)
    if not refreshed:
        return status, data, text
    session.token = refreshed
    return _raw_post(session, path)


def _refresh_with_cached(session: Session) -> str:
    """用缓存的 refreshToken 刷新 accessToken，返回新 token（失败返回空串）。"""
    cached = _load_refresh_cache()
    refresh = cached.get("refresh_token", "")
    if not refresh:
        return ""
    headers = {
        "X-Refresh-Token": refresh,
        "X-User-Id": session.uid,
        "X-Domain": session.domain,
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": UA,
    }
    req = urllib.request.Request("https://" + session.domain + _REFRESH_ENDPOINT,
                                 data=b"{}", headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as response:
            payload = json.loads(response.read().decode("utf-8", "replace"))
    except Exception:  # noqa: BLE001
        return ""
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        return ""
    access = _plain(data.get("accessToken")) or _plain(data.get("access_token"))
    new_refresh = (_plain(data.get("refreshToken"))
                   or _plain(data.get("refresh_token")) or refresh)
    if access:
        _remember_refresh_token({}, new_refresh)
    return access


def _int_of(data: dict, *keys: str) -> int | None:
    for key in keys:
        value = data.get(key)
        if isinstance(value, (int, float)):
            return int(value)
    return None


def checkin(dry_run: bool = False) -> Result:
    r = Result()
    try:
        session = read_session()
        status, status_json, status_text = _post(
            session, "/v2/billing/meter/checkin-activity-status")
        if status in (401, 403):
            raise CheckinError("登录态已失效", hint="打开一次 WorkBuddy 重新登录，再回来重试。")
        data = status_json.get("data") if isinstance(status_json.get("data"), dict) else {}
        if status != 200 or status_json.get("code") not in (0, None):
            raise CheckinError(f"查询签到状态失败：HTTP {status} "
                               f"{status_json.get('msg') or status_text[:120]}")
        r.streak = _int_of(data, "streak_days")
        r.total = _int_of(data, "total_credits")

        if data.get("today_checked_in") is True:
            r.state = ST_ALREADY
            r.credits = _int_of(data, "today_credit")
            r.message = (f"本次已领 +{r.credits} 积分，明天再来。"
                         if r.credits else "今天已签过，明天记得再来。")
            r.at = "今日已签"
            return r

        if data.get("active") is False:
            r.state = ST_ALREADY
            r.message = "当前账号暂时没有进行中的签到活动，无需领取。"
            r.at = "暂无活动"
            return r

        if dry_run:
            r.state = ST_READY
            r.message = "今天还没签到，点一次按钮就能领取今天的积分。"
            r.at = "待签到"
            return r

        code, claim_json, claim_text = _post(session, "/v2/billing/meter/daily-checkin")
        if code in (401, 403):
            raise CheckinError("登录态已失效", hint="打开一次 WorkBuddy 重新登录。")
        cval = claim_json.get("code")
        if code == 200 and cval in (0, None):
            claim_data = (claim_json.get("data")
                          if isinstance(claim_json.get("data"), dict) else {})
            r.state = ST_CLAIMED
            r.credits = (_int_of(claim_data, "credit", "credits")
                         or _int_of(data, "daily_credit"))
            r.streak = _int_of(claim_data, "streak_days") or r.streak
            r.message = f"本次 +{r.credits or 0} 积分已到账，领取时间 {datetime.now():%H:%M}。"
            r.at = "签到成功"
            return r
        msg = str(claim_json.get("msg") or claim_text[:150])
        if cval == 10001 and "已签" in msg:
            r.state = ST_ALREADY
            r.message = "已确认今天领过了，明天再来。"
            r.at = "今日已签"
            return r
        raise CheckinError(f"领取失败：HTTP {code} {msg}")
    except CheckinError as exc:
        words = ("没有找到", "未登录", "登录态", "找不到", "已过期", "解密失败",
                 "无法启动", "缺失", "格式无法识别")
        r.state = ST_NOLOGIN if any(w in str(exc) for w in words) else ST_ERROR
        r.message = str(exc)
        r.hint = exc.hint
        r.at = "需要处理"
    except Exception as exc:  # noqa: BLE001
        r.state = ST_ERROR
        r.message = f"签到异常：{exc}"
        r.at = "出错了"
    return r


# --------------------------------------------------------------------------- #
# 计划任务 / 日志
# --------------------------------------------------------------------------- #
def write_log(event: str, **kw: Any) -> None:
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        path = LOG_DIR / "checkin.log"
        if path.exists() and path.stat().st_size > 1048576:
            path.replace(LOG_DIR / "checkin.log.1")
        line = json.dumps({"time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                           "event": event, **kw}, ensure_ascii=False)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except Exception:  # noqa: BLE001
        pass


def _task_target() -> str:
    """计划任务要执行的程序：打包后是自身，源码模式是 python + 脚本。"""
    if FROZEN:
        return sys.executable
    return str(Path(__file__).resolve())


def task_install() -> str:
    if IS_MAC:
        return _task_install_mac()
    return _task_install_win()


def task_uninstall() -> str:
    if IS_MAC:
        return _task_uninstall_mac()
    return _task_uninstall_win()


def task_is_installed() -> bool:
    if IS_MAC:
        return _PLIST_PATH.is_file()
    return _task_is_installed_win()


# ---------------------------- Windows：schtasks ---------------------------- #
def _task_install_win() -> str:
    exe = _task_target()
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    xml_path = STATE_DIR / "task.xml"
    xml = f'''<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>WorkBuddy 签到助手 每日自动签到</Description></RegistrationInfo>
  <Triggers><CalendarTrigger>
    <StartBoundary>2026-01-01T{TASK_TIME}:00</StartBoundary>
    <Enabled>true</Enabled>
    <ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay>
  </CalendarTrigger></Triggers>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <StartWhenAvailable>true</StartWhenAvailable>
    <ExecutionTimeLimit>PT30M</ExecutionTimeLimit>
    <Enabled>true</Enabled>
  </Settings>
  <Actions><Exec><Command>{html.escape(exe, quote=True)}</Command><Arguments>--task</Arguments></Exec></Actions>
  <Principals><Principal id="Author"><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
</Task>'''
    xml_path.write_text(xml, encoding="utf-16")
    proc = subprocess.run(["schtasks", "/Create", "/TN", TASK_NAME, "/XML",
                           str(xml_path), "/F"], capture_output=True,
                          text=True, errors="replace", creationflags=NO_WINDOW)
    if proc.returncode != 0:
        detail = (proc.stdout or proc.stderr or "").strip()
        raise CheckinError(f"注册计划任务失败：{detail}",
                           hint="请用普通用户权限重新打开本程序后再试。")
    return f"已开启每天自动签到（{TASK_TIME}），错过时间会在开机后补跑。"


def _task_uninstall_win() -> str:
    subprocess.run(["schtasks", "/Delete", "/TN", TASK_NAME, "/F"],
                   capture_output=True, text=True, errors="replace",
                   creationflags=NO_WINDOW)
    return "已关闭每天自动签到。"


def _task_is_installed_win() -> bool:
    try:
        proc = subprocess.run(["schtasks", "/Query", "/TN", TASK_NAME],
                              capture_output=True, text=True, errors="replace",
                              creationflags=NO_WINDOW, timeout=10)
        return proc.returncode == 0
    except Exception:  # noqa: BLE001
        return False


# ---------------------------- macOS：launchd ---------------------------- #
_PLIST_PATH = Path.home() / "Library" / "LaunchAgents" / "cn.workbuddy.checkin.plist"
_PLIST_LABEL = "cn.workbuddy.checkin"


def _plist_escape(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def _task_install_mac() -> str:
    """用 launchd LaunchAgent 实现每天定时；不需要管理员权限，也不需要常驻。"""
    _PLIST_PATH.parent.mkdir(parents=True, exist_ok=True)
    hour, minute = TASK_TIME.split(":")
    if FROZEN:
        # .app 包内：走主程序 + --task（静默）
        program_args = (f"<string>{_plist_escape(sys.executable)}</string>\n"
                        f"        <string>--task</string>")
    else:
        program_args = (f"<string>{_plist_escape(sys.executable)}</string>\n"
                        f"        <string>{_plist_escape(_task_target())}</string>\n"
                        f"        <string>--task</string>")
    plist = f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key><string>{_PLIST_LABEL}</string>
    <key>ProgramArguments</key>
    <array>
        {program_args}
    </array>
    <key>StartCalendarInterval</key>
    <dict>
        <key>Hour</key><integer>{int(hour)}</integer>
        <key>Minute</key><integer>{int(minute)}</integer>
    </dict>
    <key>RunAtLoad</key><false/>
    <key>StandardOutPath</key><string>{_plist_escape(str(LOG_DIR / "launchd.out"))}</string>
    <key>StandardErrorPath</key><string>{_plist_escape(str(LOG_DIR / "launchd.err"))}</string>
</dict>
</plist>
'''
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    _PLIST_PATH.write_text(plist, encoding="utf-8")
    # 先卸载再加载，保证改了时间也能生效
    subprocess.run(["launchctl", "unload", str(_PLIST_PATH)],
                   capture_output=True, text=True)
    proc = subprocess.run(["launchctl", "load", str(_PLIST_PATH)],
                          capture_output=True, text=True)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise CheckinError(f"注册自动签到失败：{detail}",
                           hint="可在「系统设置 → 隐私与安全性」里允许终端控制，或重新打开程序再试。")
    return f"已开启每天自动签到（{TASK_TIME}），错过时间会在开机后补跑。"


def _task_uninstall_mac() -> str:
    if _PLIST_PATH.is_file():
        subprocess.run(["launchctl", "unload", str(_PLIST_PATH)],
                       capture_output=True, text=True)
        try:
            _PLIST_PATH.unlink()
        except OSError:
            pass
    return "已关闭每天自动签到。"


def silent_run() -> None:
    r = checkin(dry_run=False)
    write_log("task_run", state=r.state, message=r.message, credits=r.credits)
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        payload = {"at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                   "state": r.state, "message": r.message, "credits": r.credits,
                   "streak": r.streak, "total": r.total}
        (STATE_DIR / "last.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


# --------------------------------------------------------------------------- #
# 界面
# --------------------------------------------------------------------------- #
def enable_dpi() -> None:
    if IS_MAC:
        return  # macOS 由系统统一处理 Retina，无需额外设置
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:  # noqa: BLE001
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:  # noqa: BLE001
        pass


def ui_font(size: int, weight: str = "") -> tuple:
    """按系统挑中文字体：Windows 微软雅黑，macOS 苹方。"""
    family = "PingFang SC" if IS_MAC else "Microsoft YaHei UI"
    return (family, size, weight) if weight else (family, size)


def round_rect(canvas: tk.Canvas, x0: int, y0: int, x1: int, y1: int,
               radius: int = 12, **kw: Any) -> int:
    kw.setdefault("outline", "")
    pts = [
        x0 + radius, y0, x1 - radius, y0,
        x1, y0, x1, y0 + radius,
        x1, y1 - radius, x1, y1,
        x1 - radius, y1, x0 + radius, y1,
        x0, y1, x0, y1 - radius,
        x0, y0 + radius, x0, y0,
    ]
    return canvas.create_polygon(pts, smooth=True, splinesteps=6, **kw)


class App:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title(APP_TITLE)
        if not IS_MAC:
            # macOS 的窗口图标由 .app 包内的 icns 提供，iconbitmap 在 mac 上不支持
            try:
                if ICON_FILE.is_file():
                    self.root.iconbitmap(str(ICON_FILE))
            except tk.TclError:
                pass
        self.root.resizable(False, False)
        self.root.configure(bg=BG)
        self.state = ST_CHECKING
        self.data = Result()
        self.busy = False
        self.auto_on: bool | None = None
        self.queue: queue.Queue = queue.Queue()
        self.spin_item: int | None = None
        self.spin_id: str | None = None

        self.f_title = ui_font(18, "bold")
        self.f_body = ui_font(11)
        self.f_btn = ui_font(13, "bold")
        self.f_small = ui_font(10)
        self.f_stats = ui_font(12)
        self.img_switch_on = tk.PhotoImage(file=str(_asset("switch_on.png")))
        self.img_switch_off = tk.PhotoImage(file=str(_asset("switch_off.png")))
        self.img_icon_ok = tk.PhotoImage(file=str(_asset("icon_ok.png")))
        self.img_icon_warn = tk.PhotoImage(file=str(_asset("icon_warn.png")))

        self.canvas = tk.Canvas(self.root, width=460, height=618, bg=BG,
                                highlightthickness=0, bd=0)
        self.canvas.pack()
        self._center()

        self._draw(ST_CHECKING, Result())
        # 启动后：后台查计划任务 + 后台查今日状态（都不阻塞首屏）
        threading.Thread(target=self._probe_task, daemon=True).start()
        self._start_check(dry_run=True)
        self.root.after(120, self._poll)

    def _center(self) -> None:
        try:
            self.root.update_idletasks()
            w, h = 460, 648
            x = max(0, (self.root.winfo_screenwidth() - w) // 2)
            y = max(0, (self.root.winfo_screenheight() - h) // 2 - 20)
            self.root.geometry(f"{w}x{h}+{x}+{y}")
        except tk.TclError:
            pass

    # -------------------------------------------------------------- 绘制
    def _draw(self, state: str, data: Result) -> None:
        if self.spin_id:
            try:
                self.root.after_cancel(self.spin_id)
            except Exception:  # noqa: BLE001
                pass
            self.spin_id = None
        self.spin_item = None
        self.state, self.data = state, data
        c = self.canvas
        c.delete("all")

        round_rect(c, 24, 8, 436, 420, 14, fill=SURFACE, outline=LINE, width=1)

        if state == ST_CHECKING:
            self._draw_checking(c)
        elif state == ST_READY:
            self._draw_icon(c, "wait")
            self._draw_text(c, "今天还没签到",
                            "不用打开 WorkBuddy，点一次按钮就能领取今天的积分。", data)
            self._draw_button(c, "立即签到", primary=True, tag="primary")
        elif state == ST_ALREADY:
            self._draw_icon(c, "ok")
            self._draw_text(c, "今日已签到" if data.at != "暂无活动" else "暂无签到活动",
                            data.message, data)
            self._draw_button(c, "重新查询", secondary=True, tag="recheck")
        elif state == ST_CLAIMED:
            self._draw_icon(c, "ok")
            self._draw_text(c, "签到成功", data.message, data)
            self._draw_button(c, "重新查询", secondary=True, tag="recheck")
        elif state == ST_NOLOGIN:
            self._draw_icon(c, "warn")
            c.create_text(230, 140, text="还没检测到登录", font=self.f_title,
                          fill=TEXT, anchor="n")
            c.create_text(230, 176, text="本工具使用你已在电脑上登录的账号，不会保存密码。",
                          font=self.f_body, fill=MUTED, anchor="n", width=340,
                          justify="center")
            round_rect(c, 56, 228, 404, 294, 8, fill=HINT_BG,
                       outline=HINT_LINE, width=1)
            c.create_text(70, 240, text=data.message, font=self.f_body,
                          fill=HINT_TEXT, anchor="nw", width=320)
            if data.hint:
                c.create_text(70, 264, text="↳ " + data.hint, font=self.f_small,
                              fill=HINT_TEXT, anchor="nw", width=320)
            self._draw_button(c, "重新查询", primary=True, tag="recheck", top=320)
        else:  # error
            self._draw_icon(c, "warn")
            c.create_text(230, 140, text="这次没签成", font=self.f_title,
                          fill=TEXT, anchor="n")
            c.create_text(230, 176, text=data.message, font=self.f_body,
                          fill=MUTED, anchor="n", width=340, justify="center")
            if data.hint:
                c.create_text(230, 216, text="↳ " + data.hint, font=self.f_small,
                              fill=WARN, anchor="n", width=340, justify="center")
            self._draw_button(c, "重试", primary=True, tag="primary", top=280)

        self._draw_foot()

    def _draw_icon(self, c: tk.Canvas, kind: str) -> None:
        if kind == "ok":
            c.create_image(230, 88, image=self.img_icon_ok)
        elif kind == "warn":
            c.create_image(230, 88, image=self.img_icon_warn)
        else:
            color = PRIMARY
            c.create_oval(202, 60, 258, 116, outline="#dbeafe", width=3)
            c.create_arc(202, 60, 258, 116, start=0, extent=90, style="arc",
                         outline=color, width=3)

    def _draw_text(self, c: tk.Canvas, title: str, sub: str, data: Result) -> None:
        c.create_text(230, 140, text=title, font=self.f_title, fill=TEXT, anchor="n")
        c.create_text(230, 176, text=sub, font=self.f_body, fill=MUTED,
                      anchor="n", width=340, justify="center")
        if data.streak is not None or data.total is not None:
            c.create_line(48, 228, 412, 228, fill=LINE)
            parts = []
            if data.streak is not None:
                parts.append(f"连续 {data.streak} 天")
            if data.total is not None:
                parts.append(f"累计 {data.total} 积分")
            c.create_text(230, 246, text="   |   ".join(parts), font=self.f_stats,
                          fill=MUTED, anchor="n")

    def _draw_button(self, c: tk.Canvas, label: str, *, primary: bool = False,
                     secondary: bool = False, tag: str = "", top: int = 292) -> None:
        if primary:
            fill, fg, hover = PRIMARY, "#ffffff", PRIMARY_DARK
        elif secondary:
            fill, fg, hover = "#f4f4f5", "#3f3f46", "#e4e4e7"
        else:
            fill, fg, hover = "#e4e4e7", "#374151", "#d4d4d8"
        rect = round_rect(c, 76, top, 384, top + 44, 10, fill=fill, outline="")
        c.create_text(230, top + 22, text=label, font=self.f_btn,
                      fill=fg, anchor="center", tags=(tag,) if tag else ())
        if tag:
            c.tag_bind(tag, "<Enter>",
                       lambda _e, r=rect, h=hover: c.itemconfig(r, fill=h))
            c.tag_bind(tag, "<Leave>",
                       lambda _e, r=rect, n=fill: c.itemconfig(r, fill=n))
            c.tag_bind(tag, "<Button-1>", lambda _e, t=tag: self._on_action(t))

    def _draw_link(self, c: tk.Canvas, label: str, tag: str) -> None:
        item = c.create_text(230, 360, text=label, font=self.f_body,
                             fill=PRIMARY, anchor="n", tags=(tag,))
        c.tag_bind(item, "<Enter>", lambda _e: c.itemconfig(item, fill=PRIMARY_DARK))
        c.tag_bind(item, "<Leave>", lambda _e: c.itemconfig(item, fill=PRIMARY))
        c.tag_bind(item, "<Button-1>", lambda _e: self._on_action(tag))

    def _draw_checking(self, c: tk.Canvas) -> None:
        c.create_oval(202, 60, 258, 116, outline="#dbeafe", width=5)
        self.spin_item = c.create_arc(202, 60, 258, 116, start=0, extent=80,
                                      style="arc", outline=PRIMARY, width=5)
        c.create_text(230, 140, text="正在查询今日状态…", font=self.f_title,
                      fill=TEXT, anchor="n")
        c.create_text(230, 176, text="打开后自动查询一次，通常一两秒。",
                      font=self.f_body, fill=MUTED, anchor="n", width=340,
                      justify="center")
        c.create_text(230, 320, text="请稍候…", font=self.f_btn,
                      fill="#a1a1aa", anchor="center")
        self._spin(0)

    def _spin(self, angle: int) -> None:
        if self.state != ST_CHECKING or self.spin_item is None:
            return
        try:
            self.canvas.itemconfig(self.spin_item, start=angle)
        except tk.TclError:
            return
        self.spin_id = self.root.after(80, lambda: self._spin((angle + 30) % 360))

    def _draw_foot(self) -> None:
        c = self.canvas
        notes = (
            "不用打开 WorkBuddy 客户端，签到在后台几秒内完成",
            "不会保存账号密码，登录态过期时打开一次客户端即可",
            "多点几次也不会重复领取，已签到会自动跳过",
        )
        for i, text in enumerate(notes):
            c.create_text(24, 454 + i * 20, text="• " + text, font=self.f_small,
                          fill=MUTED, anchor="nw")
        c.create_line(24, 516, 436, 516, fill=LINE)
        c.create_text(24, 526, text="每天自动签到", font=self.f_body,
                      fill=TEXT, anchor="nw")
        c.create_text(24, 544, text=f"每天 {TASK_TIME} 静默运行，不用守着电脑",
                      font=self.f_small, fill=MUTED, anchor="nw")
        on = bool(self.auto_on)
        c.create_image(410, 537,
                       image=self.img_switch_on if on else self.img_switch_off,
                       tags=("switch",))
        c.tag_bind("switch", "<Button-1>", lambda _e: self._on_toggle())
        c.create_text(24, 562, text=f"版本 {VERSION}", font=self.f_small,
                      fill=MUTED, anchor="nw")

        # 换电脑用：导出 / 导入凭据（放在最底一行，低调不打扰）
        c.create_text(24, 582, text="换电脑？导出凭据  ·  导入凭据",
                      font=self.f_small, fill=PRIMARY, anchor="nw",
                      tags=("transfer",))
        c.tag_bind("transfer", "<Button-1>", lambda _e: self._on_transfer_menu())
        c.create_text(436, 582, text="WorkBuddy 国内版", font=self.f_small,
                      fill=MUTED, anchor="ne")

    def _on_transfer_menu(self) -> None:
        """底部链接点开后选择导出或导入。"""
        win = tk.Toplevel(self.root)
        win.title("换电脑使用")
        win.configure(bg=BG)
        win.resizable(False, False)
        win.transient(self.root)
        try:
            x = self.root.winfo_rootx() + 60
            y = self.root.winfo_rooty() + 120
            win.geometry(f"340x210+{x}+{y}")
        except tk.TclError:
            pass
        tk.Label(win, text="换一台电脑继续签到", bg=BG, fg=TEXT,
                 font=self.f_title, anchor="w").pack(fill="x", padx=20, pady=(18, 6))
        tk.Label(win, text="在已登录的电脑上「导出凭据」，把文件拷到这台电脑「导入」，\n"
                           "之后就能直接签到，不用重新登录。",
                 bg=BG, fg=MUTED, font=self.f_body, anchor="w", justify="left",
                 wraplength=300).pack(fill="x", padx=20, pady=(0, 14))

        def do_export() -> None:
            win.destroy()
            try:
                target = Path.home() / "Desktop" / "workbuddy-credential.json"
                saved = export_credential(target)
                messagebox.showinfo(
                    "导出成功",
                    f"凭据已保存到：\n{saved}\n\n"
                    "把这个文件拷到另一台电脑，用「导入凭据」即可。\n"
                    "文件只含续期用的凭据，不含账号密码，但请勿外传。",
                    parent=self.root)
            except CheckinError as exc:
                messagebox.showerror("导出失败", f"{exc}\n\n{exc.hint}",
                                     parent=self.root)

        def do_import() -> None:
            win.destroy()
            from tkinter import filedialog
            chosen = filedialog.askopenfilename(
                title="选择导出的凭据文件",
                filetypes=[("凭据文件", "*.json"), ("所有文件", "*.*")],
                parent=self.root)
            if not chosen:
                return
            try:
                msg = import_credential(Path(chosen))
                messagebox.showinfo("导入成功", msg, parent=self.root)
                self._start_check(dry_run=True)
            except CheckinError as exc:
                messagebox.showerror("导入失败", f"{exc}\n\n{exc.hint}",
                                     parent=self.root)

        for text, cmd, primary in (("导出凭据（在本机）", do_export, True),
                                   ("导入凭据（从别的电脑）", do_import, False)):
            btn = tk.Button(win, text=text, command=cmd, relief="flat", bd=0,
                            font=self.f_btn, cursor="hand2",
                            bg=PRIMARY if primary else "#e4e4e7",
                            fg="#ffffff" if primary else "#374151",
                            activebackground=PRIMARY_DARK if primary else "#d4d4d8",
                            activeforeground="#ffffff" if primary else "#374151")
            btn.pack(fill="x", padx=20, pady=(0, 8), ipady=6)

    # -------------------------------------------------------------- 交互
    def _on_action(self, tag: str) -> None:
        if self.busy:
            return
        if tag == "recheck":
            self._start_check(dry_run=True)
        else:  # primary：没签就领，失败就重试
            self._start_check(dry_run=False)

    def _start_check(self, dry_run: bool) -> None:
        if self.busy:
            return
        self.busy = True
        self._draw(ST_CHECKING, Result())

        def worker() -> None:
            result = checkin(dry_run=dry_run)
            self.queue.put(("result", result))

        threading.Thread(target=worker, daemon=True).start()

    def _probe_task(self) -> None:
        self.queue.put(("task", task_is_installed()))

    def _on_toggle(self) -> None:
        if self.busy or self.auto_on is None:
            return
        target = not self.auto_on
        self.busy = True

        def worker() -> None:
            try:
                msg = task_install() if target else task_uninstall()
                ok = True
            except CheckinError as exc:
                msg, ok = str(exc), False
            self.queue.put(("taskdone", (ok, msg, target)))

        threading.Thread(target=worker, daemon=True).start()

    def _poll(self) -> None:
        while True:
            try:
                kind, payload = self.queue.get_nowait()
            except queue.Empty:
                break
            try:
                if kind == "result":
                    self.busy = False
                    result: Result = payload
                    write_log("gui_check", state=result.state, message=result.message)
                    self._draw(result.state, result)
                elif kind == "task":
                    self.auto_on = bool(payload)
                    self._draw(self.state, self.data)
                elif kind == "taskdone":
                    self.busy = False
                    ok, msg, target = payload
                    self.auto_on = target if ok else self.auto_on
                    self._draw(self.state, self.data)
                    if ok:
                        messagebox.showinfo("自动签到", msg, parent=self.root)
                    else:
                        messagebox.showerror("设置失败", msg, parent=self.root)
            except Exception as exc:  # noqa: BLE001
                write_log("gui_error", message=repr(exc))
        self.root.after(120, self._poll)


# --------------------------------------------------------------------------- #
# 入口
# --------------------------------------------------------------------------- #
def _setup_console() -> None:
    """windowed 打包版没有控制台，stdout 可能是 None 或 GBK 编码，统一兜住。"""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    # 重定向到文件/管道时用 UTF-8，避免中文与 ✓ 在 GBK 下抛 UnicodeEncodeError
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass


def diagnose() -> None:
    """打印本机环境诊断，方便同学把结果发回来定位问题。不联网、不签到。"""
    _setup_console()
    print(f"WorkBuddy 签到助手 v{VERSION} · 诊断信息")
    print(f"系统：{sys.platform}（{'Windows' if IS_WIN else 'macOS' if IS_MAC else '其他'}）")
    print(f"Python：{sys.version.split()[0]}")
    print(f"打包运行：{'是' if FROZEN else '否（源码模式）'}")
    print(f"资源目录：{RES_DIR}")
    print(f"解密器：{HELPER_JS}（{'存在' if HELPER_JS.is_file() else '缺失'}）")
    print(f"运行时数据：{RUNTIME_DIR}")

    print("\n=== 登录态探测 ===")
    report = scan_report()
    print("已知候选位置：")
    for path, exists in report["known"]:
        print(f"  {'[已找到]' if exists else '[未找到]'} {path}")
    print("模糊搜索结果：")
    if report["discovered"]:
        for path in report["discovered"]:
            try:
                size = path.stat().st_size
            except OSError:
                size = 0
            print(f"  [命中] {path}  ({size} 字节)")
    else:
        print("  （没有找到任何疑似登录态文件）")
        print("  提示：请先打开一次 WorkBuddy 并完成登录，再运行本诊断。")

    if IS_MAC and report["dirs"]:
        print("\n=== 客户端数据目录内容 ===")
        for root, entries in report["dirs"]:
            print(f"{root}/")
            if entries:
                for line in entries:
                    print(f"    {line}")
            else:
                print("    （空目录，或没有读取权限）")

    print("\n=== 客户端程序 ===")
    runtimes = find_runtimes()
    if not runtimes:
        print("  （没有找到；可设环境变量 WORKBUDDY_EXE 指向客户端可执行文件）")
    for path in runtimes:
        print(f"  {path}")

    print("\n=== 凭据形态 ===")
    auth_path = auth_file()
    if auth_path is None:
        print("  （没有可读的登录态文件）")
    else:
        try:
            with open(auth_path, "r", encoding="utf-8") as handle:
                info = json.load(handle)
            auth = info.get("auth") or {}
            field = auth.get("accessToken")
            if isinstance(field, str) and field.strip():
                print("  accessToken：明文 ✅")
            elif isinstance(field, dict):
                print("  accessToken：加密信封（需要客户端运行时解密）")
            else:
                print("  accessToken：缺失")
            has_rt = bool(_plain(auth.get("refreshToken")) or _plain(auth.get("refresh_token")))
            cached = _load_refresh_cache().get("refresh_token")
            if has_rt:
                print("  refreshToken：明文 ✅（可用它换取新 token，不依赖客户端运行时）")
            elif cached:
                print("  refreshToken：无明文，但有上次刷新的缓存 ✅")
            else:
                print("  refreshToken：缺失 ⚠️（无法走兜底刷新）")
        except (OSError, ValueError) as exc:
            print(f"  读取失败：{exc}")

    print("\n=== 签到状态 ===")
    r = checkin(dry_run=True)
    print(f"{r.at} · {r.message}")
    if r.hint:
        print("建议：", r.hint)


def main() -> None:
    enable_dpi()
    args = sys.argv[1:]
    if "--task" in args:
        silent_run()
        return
    if "--diagnose" in args:
        diagnose()
        return
    if "--dry" in args:
        _setup_console()
        r = checkin(dry_run=True)
        print(f"{r.at}：{r.message}")
        return
    if "--export" in args:
        _setup_console()
        target = Path.home() / "Desktop" / "workbuddy-credential.json"
        idx = args.index("--export")
        if idx + 1 < len(args) and not args[idx + 1].startswith("-"):
            target = Path(args[idx + 1]).expanduser()
        try:
            print("已导出：" + export_credential(target))
            print("把这个文件拷到另一台电脑，用 --import 导入即可。")
        except CheckinError as exc:
            print(f"导出失败：{exc}")
            if exc.hint:
                print("建议：" + exc.hint)
            sys.exit(1)
        return
    if "--import" in args:
        _setup_console()
        idx = args.index("--import")
        if idx + 1 >= len(args):
            print("用法：--import <凭据文件路径>")
            sys.exit(2)
        try:
            print(import_credential(Path(args[idx + 1]).expanduser()))
        except CheckinError as exc:
            print(f"导入失败：{exc}")
            if exc.hint:
                print("建议：" + exc.hint)
            sys.exit(1)
        return
    app = App()
    if "--smoke" in args:
        app.root.after(1500, app.root.destroy)
    app.root.mainloop()


if __name__ == "__main__":
    main()
