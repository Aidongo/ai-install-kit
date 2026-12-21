"""Claude maintenance for Windows agents. Preview by default."""

from __future__ import annotations

import argparse
import copy
import csv
import datetime as dt
import hashlib
import io
import json
import os
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path


def native_path(value):
    path = Path(value)
    if not path.is_absolute() or path.drive.startswith("\\\\"):
        raise ValueError("仅支持本机绝对路径")
    if os.name == "nt" and any(
        ":" in name or name.endswith((" ", ".")) for name in path.parts[1:] if name != ".."
    ):
        raise ValueError("路径含特殊 Windows 文件名")
    return Path(os.path.abspath(path))


def is_windows():
    return os.name == "nt"


TELEMETRY = (
    "DO_NOT_TRACK",
    "DISABLE_TELEMETRY",
    "DISABLE_ERROR_REPORTING",
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC",
)
CLI_CACHE = ("cache", "stats-cache.json", "telemetry", "usage.jsonl", "usage.with-fix.jsonl")
DESKTOP_CACHE = ("Cache", "Code Cache", "GPUCache", "DawnCache", "logs", "Crashpad/reports")
MSIX_PACKAGES = ("Claude_pzs8sxrjxfjjc", "AnthropicPBC.Claude_fnn82j28hfe8t")
ACCOUNT_CACHE = {
    "additionalModelCostsCache",
    "additionalModelOptionsCache",
    "autoCompactWindowsCache",
    "cachedChromeExtensionInstalled",
    "cachedExperimentFeatures",
    "cachedExtraUsageDisabledReason",
    "cachedGrowthBookFeatures",
    "cachedGrowthBookFeaturesAt",
    "groveConfigCache",
    "metricsStatusCache",
    "passesEligibilityCache",
    "s1mAccessCache",
    "oauthAccount",
    "anonymousId",
    "cachedDynamicConfigs",
    "cachedExperimentData",
    "cachedStatsigGates",
    "clientDataCache",
    "clientDataCacheSlots",
    "feedbackSurveyState",
    "modelAccessCache",
    "orgModelDefaultCache",
}


class Layout:
    def __init__(self, home, appdata, localappdata, config=None, storage=None):
        self.home = native_path(home)
        self.appdata, self.local = native_path(appdata), native_path(localappdata)
        self.config = native_path(config) if config else self.home / ".claude"
        self.storage = native_path(storage) if storage else self.config
        for root in (self.config, self.storage, self.appdata, self.local):
            if self.home / ".codex" in (root, *root.parents):
                raise ValueError("路径指向 Codex 数据，停止")
        default = self.home / ".claude"
        if (
            default in self.config.parents
            or default in self.storage.parents
            and self.storage != self.config
        ):
            raise ValueError("自定义目录嵌套在默认 Claude 配置内，停止")
        self.settings = self.config / "settings.json"
        self.identities = [self.config / ".claude.json"]
        if self.config == self.home / ".claude":
            self.identities.insert(0, self.home / ".claude.json")
        self.batches = self.home / "ClaudeCleanupBackups" / "Windows"
        for p in [self.appdata, self.local, self.config, self.storage]:
            guard(p, self.home)
        if self.config != default and (self.config / ".git").exists():
            raise ValueError("配置目录指向 Git 项目根目录，停止")
        for path in (self.settings, *self.identities, self.batches):
            guard(path, self.home)
        for directory in (self.config, self.storage):
            if (
                directory == self.batches
                or directory in self.batches.parents
                or self.batches in directory.parents
            ):
                raise ValueError("配置与备份路径重叠，已停止")
        if (
            self.config in [self.home, self.appdata, self.local, self.home / "AppData"]
            or self.storage == self.home
        ):
            raise ValueError("配置目录指向过大的用户目录，拒绝操作")

    @classmethod
    def current(cls):
        home = Path.home()
        return cls(
            home,
            os.environ.get("APPDATA", str(home / "AppData/Roaming")),
            os.environ.get("LOCALAPPDATA", str(home / "AppData/Local")),
            os.environ.get("CLAUDE_CONFIG_DIR"),
            os.environ.get("CLAUDE_SECURESTORAGE_CONFIG_DIR"),
        )

    def desktops(self):
        roots = [self.appdata / "Claude", self.local / "Claude-Data", self.local / "Claude"]
        packages = self.local / "Packages"
        guard(packages, self.home)
        for name in MSIX_PACKAGES:
            root = packages / name / "LocalCache/Roaming/Claude"
            guard(root, self.home)
            roots.append(root)
        return list(dict.fromkeys(roots))

    def candidates(self):
        result = {"cli:" + name: self.config / name for name in CLI_CACHE}
        result["cli-node-cache"] = self.local / "claude-cli-nodejs/Cache"
        for root in self.desktops():
            for name in DESKTOP_CACHE:
                root_id = hashlib.sha256(str(root).encode()).hexdigest()[:16]
                result[f"desktop-{root_id}:{name}"] = root / name
        result["cli-credentials"] = self.storage / ".credentials.json"
        for key, p in result.items():
            guard(p, self.home)
            if self.batches == p or p in self.batches.parents or self.batches in p.parents:
                raise ValueError("清理路径与备份目录重叠")
            if (key.startswith("desktop-") or key == "cli-node-cache") and (
                p == self.config or p in self.config.parents or self.config in p.parents
            ):
                raise ValueError("缓存路径与 CLI 配置重叠")
            if key == "cli-credentials" and self.config in p.parents and self.storage != self.config:
                raise ValueError("凭据被重定向到 CLI 子目录，停止")
            if p.is_dir() and (p / ".git").exists():
                raise ValueError("候选缓存路径为项目目录，停止")
            if p.exists():
                isfile = key == "cli-credentials" or (
                    key.startswith("cli:") and key.endswith((".json", ".jsonl"))
                )
                if (isfile and not p.is_file()) or (not isfile and not p.is_dir()):
                    raise ValueError("候选路径类型不符，停止")
        paths = set(result.values())
        for p in paths:
            if any(q in paths for q in p.parents):
                raise ValueError("清理目标互相嵌套，停止")
        return result

    def reinstall_candidates(self):
        """Use fixed per-user data paths. Never take arbitrary folders from the environment."""
        if self.appdata != self.home / "AppData/Roaming" or self.local != self.home / "AppData/Local":
            raise ValueError("AppData 已重定向，需单独核对，不能整目录重置")
        default = self.home / ".claude"
        # Overrides can refer to user documents. Require a dedicated Claude profile.
        if self.config != default and (
            self.config.parent != self.home
            or not self.config.name.lower().startswith(".claude-")
            or (
                self.config.exists()
                and not any(
                    guard(self.config / name, self.home).is_file()
                    for name in (".claude.json", ".credentials.json")
                )
            )
        ):
            raise ValueError("自定义配置目录无法确认为独立 Claude 用户目录，不移动该目录")
        paths = {
            "reset-cli": self.config,
            "reset-node": self.local / "claude-cli-nodejs",
            "reset-node-alt": self.home / ".cache/claude-cli-nodejs",
        }
        file_keys = set()
        if self.config == default:
            for key, name in (
                ("reset-identity", ".claude.json"),
                ("reset-legacy", ".claude.json.backup"),
            ):
                paths[key] = self.home / name
                file_keys.add(key)
        if self.storage != self.config:
            if (
                self.storage.parent != self.home
                or not self.storage.name.lower().startswith(".claude-")
                or (self.storage / ".git").exists()
            ):
                raise ValueError("独立凭据位置不属于可确认的 Claude 专用目录，已停止")
            paths["reset-credentials"] = self.storage / ".credentials.json"
            file_keys.add("reset-credentials")
        # The legacy Local/Claude tree can also hold the app and its updater.
        # Select only known data entries there, never the installation itself.
        roots = [self.appdata / "Claude", self.appdata / "Claude-3p", self.local / "Claude-Data"]
        mixed = [self.local / "Claude"]
        for package in MSIX_PACKAGES:
            cache = self.local / "Packages" / package / "LocalCache"
            roots.extend(
                (cache / "Roaming/Claude", cache / "Roaming/Claude-3p", cache / "Local/Claude-Data")
            )
            mixed.append(cache / "Local/Claude")
        for root in roots:
            key = "reset-desktop-" + root.relative_to(self.home).as_posix()
            paths[key] = root
        for root in mixed:
            for name in (
                "Cache",
                "Code Cache",
                "GPUCache",
                "DawnCache",
                "logs",
                "Crashpad",
                "Network",
                "Local Storage",
                "Session Storage",
                "IndexedDB",
                "Service Worker",
                "WebStorage",
                "blob_storage",
                "databases",
                "Partitions",
                "shared_proto_db",
                "Dictionaries",
                "local-agent-mode-sessions",
                "scratch-workspaces",
                "vm_bundles",
                "Cookies",
                "Cookies-journal",
                "Preferences",
                "Local State",
                "Secure Preferences",
                "claude_desktop_config.json",
                "config.json",
                "TransportSecurity",
                "SharedStorage",
                "DIPS",
                "DIPS-wal",
                "Trust Tokens",
                "Trust Tokens-journal",
            ):
                key = "reset-desktop-" + (root / name).relative_to(self.home).as_posix()
                paths[key] = root / name
                if name in (
                    "Cookies",
                    "Cookies-journal",
                    "Preferences",
                    "Local State",
                    "Secure Preferences",
                    "claude_desktop_config.json",
                    "config.json",
                    "TransportSecurity",
                    "SharedStorage",
                    "DIPS",
                    "DIPS-wal",
                    "Trust Tokens",
                    "Trust Tokens-journal",
                ):
                    file_keys.add(key)
        for key, path in paths.items():
            guard(path, self.home)
            if (
                self.batches in (path, *path.parents)
                or path in self.batches.parents
                or path in (Path.cwd(), *Path.cwd().parents, *Path(__file__).absolute().parents)
            ):
                raise ValueError("重装目录与备份、脚本或当前工作目录重叠，请从独立位置预览")
            if not path.exists():
                continue
            if key in file_keys:
                if not path.is_file():
                    raise ValueError("重装目标应为文件，已停止")
            elif not path.is_dir() or (path / ".git").exists():
                raise ValueError("重装目标类型异常或为 Git 仓库，已停止")
        unique = set(paths.values())
        if len(unique) != len(paths) or any(parent in unique for p in unique for parent in p.parents):
            raise ValueError("重装目标重叠，已停止")
        return paths

    def json_targets(self):
        values = [self.settings] + self.identities
        backups = self.config / "backups"
        guard(backups, self.home)
        if backups.exists():
            values += sorted(backups.glob(".claude.json.backup.*"))
        for path in values:
            guard(path, self.home)
            if path.exists() and not path.is_file():
                raise ValueError("配置文件路径不是普通文件")
        return list(dict.fromkeys(values))


def linked(path):
    st = path.lstat()
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & 0x400)


def guard(path, home):
    path, home = native_path(path), native_path(home)
    if path != home and home not in path.parents:
        raise ValueError("发现用户目录外路径，需单独审计，脚本停止")
    current = home
    for component in ("", *path.relative_to(home).parts):
        current = current / component
        try:
            unsafe = linked(current)
        except FileNotFoundError:
            unsafe = False
        if unsafe:
            raise ValueError("发现符号链接或 Windows junction/reparse point，脚本停止")

    return path


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def raise_walk_error(error):
    raise error


def snapshot(path):
    path = Path(path)
    if not path.exists():
        return None
    if linked(path):
        raise ValueError("备份树包含链接，拒绝跟随")
    if path.is_file():
        return {"file": digest(path)}
    if not path.is_dir():
        raise ValueError("拒绝处理非常规路径")
    result = {".": "dir"}
    for base, dirs, files in os.walk(path, followlinks=False, onerror=raise_walk_error):
        for name in dirs + files:
            p = Path(base) / name
            if linked(p):
                raise ValueError("备份树包含 junction/链接，停止")
            if not (p.is_file() or p.is_dir()):
                raise ValueError("遇到非常规文件，停止")
            result[p.relative_to(path).as_posix()] = "dir" if p.is_dir() else digest(p)
    return result


def strict_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("配置含重复 JSON 键，拒绝重写")
    return result


def read_json(path, default=None):
    path = Path(path)
    if not path.exists():
        return copy.deepcopy(default)
    value = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=strict_object)
    if not isinstance(value, dict):
        raise TypeError("JSON 顶层不是对象，停止")
    return value


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".claude-cleanup-", dir=path.parent)
    tmp = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def telemetry(value):
    env = value.get("env", {})
    if not isinstance(env, dict):
        raise TypeError("settings.env 不是对象，停止")
    return {k: {"present": k in env, "value": env.get(k)} for k in TELEMETRY}


def prepare_changes(layout, rotate=False, simple=0):
    changes = {}
    if rotate:
        ids = {"userID": secrets.token_hex(32), "machineID": secrets.token_hex(32)}
        identities = [p for p in layout.json_targets() if p != layout.settings and p.exists()]
        if not any(p in layout.identities for p in identities):
            raise ValueError("未找到当前身份配置，保留内部备份")
        for p in dict.fromkeys(identities):
            guard(p, layout.home)
            value = read_json(p)
            # Don't invent unsupported fields in installations without these identifiers.
            updated = copy.deepcopy(value)
            for k, identifier in ids.items():
                if k in updated:
                    updated[k] = identifier
            for k in ACCOUNT_CACHE:
                updated.pop(k, None)
            if updated != value:
                changes[p] = updated
    if simple:
        guard(layout.settings, layout.home)
        value = read_json(layout.settings, {})
        before = telemetry(value)
        if simple == 2 and "CLAUDE_CODE_SIMPLE" not in value.get("env", {}):
            return changes
        updated = copy.deepcopy(value)
        env = updated.setdefault("env", {})
        if simple == 1:
            env["CLAUDE_CODE_SIMPLE"] = "1"
        elif simple == 2:
            env.pop("CLAUDE_CODE_SIMPLE", None)
        else:
            raise ValueError("精简模式选择无效")
        if telemetry(updated) != before:
            raise ValueError("遥测设置变化，停止")
        if updated != value:
            changes[layout.settings] = updated
    return changes


def system_exe(name):
    if os.name != "nt":
        return name
    base = Path(os.environ["SystemRoot"]) / "System32"
    if name == "powershell.exe":
        base = base / "WindowsPowerShell" / "v1.0"
    return str(base / name)


def process_state():
    # Keep full command lines inside CIM's PowerShell pipeline.
    code = r"""
    $ErrorActionPreference='Stop'
    [Console]::OutputEncoding=[System.Text.UTF8Encoding]::new()
    Get-CimInstance Win32_Process | ForEach-Object {
      $matchClaude = ($_.Name -in 'claude.exe','claude-code.exe','claudedesktop.exe') -or
        ($_.ExecutablePath -match '[\\/](claude[\\/]versions|anthropicclaude|windowsapps[\\/](AnthropicPBC\.)?Claude_[^\\/]+)[\\/]') -or
        ($_.Name -eq 'node.exe' -and $_.CommandLine -match '[\\/]claude-code[\\/]cli\.js')
      [pscustomobject]@{ProcessId=$_.ProcessId; ParentProcessId=$_.ParentProcessId; IsClaude=$matchClaude}
    } | ConvertTo-Json -Compress
    """
    result = subprocess.run(
        [system_exe("powershell.exe"), "-NoProfile", "-NonInteractive", "-Command", code],
        check=False,
        capture_output=True,
        encoding="utf-8-sig",
        timeout=45,
    )
    if result.returncode or not result.stdout.strip():
        raise RuntimeError("进程检查失败，未执行清理")
    rows = json.loads(result.stdout)
    rows = [rows] if isinstance(rows, dict) else rows

    def is_claude(p):
        return p["IsClaude"] is True

    index = {int(p["ProcessId"]): p for p in rows}
    if os.getpid() not in index:
        raise RuntimeError("无法核实当前进程，停止")
    current = os.getppid()
    under = os.environ.get("CLAUDECODE") == "1"
    for _ in range(32):
        p = index.get(current)
        if not p:
            break
        under = under or is_claude(p)
        parent = int(p.get("ParentProcessId") or 0)
        if parent == current:
            break
        current = parent
    active = [int(p["ProcessId"]) for p in rows if is_claude(p)]
    return under, active


def timezone():
    r = subprocess.run(
        [system_exe("tzutil.exe"), "/g"], check=False, capture_output=True, text=True, errors="replace"
    )
    if r.returncode:
        raise RuntimeError("无法读取 Windows 时区")
    return r.stdout.strip()


def secure_directory(path):
    path.mkdir(parents=True, exist_ok=False)
    if os.name == "nt":
        r = subprocess.run(
            [system_exe("whoami.exe"), "/user", "/fo", "csv", "/nh"],
            check=False,
            capture_output=True,
            text=True,
            errors="replace",
        )
        rows = list(csv.reader(io.StringIO(r.stdout)))
        if r.returncode or not rows or len(rows[0]) < 2 or not rows[0][1].startswith("S-1-"):
            raise RuntimeError("无法识别当前用户 SID，停止备份")
        sid = rows[0][1]
        r = subprocess.run(
            [system_exe("icacls.exe"), str(path), "/inheritance:r", "/grant:r", "*" + sid + ":(OI)(CI)F"],
            check=False,
            capture_output=True,
        )
        if r.returncode:
            raise RuntimeError("备份目录 ACL 设置失败，停止")
    else:
        path.chmod(0o700)  # Used only for isolated portable tests.


def create_backup(layout, targets, changes, old_timezone, *, reinstall=False):
    # Complete hash verification happens before any target is changed/moved.
    sources = {} if reinstall else {"config": layout.config}
    for path in [layout.config, *layout.identities, *targets.values(), *changes]:
        guard(path, layout.home)
    if not reinstall:
        sources.update({"identity-" + str(i): p for i, p in enumerate(layout.identities) if p.exists()})
    for i, p in enumerate(list(targets.values()) + list(changes)):
        if layout.config not in p.parents and p not in sources.values() and p.exists():
            sources["extra-" + str(i)] = p
    sources = {k: p for k, p in sources.items() if p.exists()}
    if not sources:
        raise ValueError("没有可备份的 Claude 数据，不执行空清理")
    inventories = {k: snapshot(p) for k, p in sources.items()}
    if reinstall and (len(sources) != len(targets) or any(i is None for i in inventories.values())):
        raise ValueError("备份目标变化，停止")
    size = sum(
        p.stat().st_size
        for src in sources.values()
        for p in ([src] if src.is_file() else src.rglob("*"))
        if p.is_file()
    )
    if shutil.disk_usage(layout.home).free < size + max(size // 10, 1024 * 1024):
        raise RuntimeError("备份空间不足，未清理")
    batch = layout.batches / ("batch-" + dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    guard(batch, layout.home)
    secure_directory(batch)
    try:
        for key, src in sources.items():
            dest = batch / "backup" / key
            dest.parent.mkdir(parents=True, exist_ok=True)
            if src.is_dir():
                shutil.copytree(src, dest)
            else:
                shutil.copy2(src, dest)
            if inventories[key] != snapshot(src) or inventories[key] != snapshot(dest):
                raise RuntimeError("备份内容校验不一致，未清理")
        manifest = {
            "version": 1,
            "mode": "reinstall" if reinstall else "maintenance",
            "state": "backed-up",
            "timezone_before": old_timezone,
            "timezone_changed": False,
            "moves": [],
            "changes": [],
        }
        for i, (key, p) in enumerate(targets.items()):
            manifest["moves"].append(
                {
                    "id": key,
                    "original": str(p),
                    "stored": f"quarantine/{i:03d}",
                    "before": snapshot(p),
                    "status": "planned",
                }
            )
        for i, (p, value) in enumerate(changes.items()):
            guard(p, layout.home)
            backup = batch / "json-before" / f"{i:03d}"
            if p.exists():
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, backup)
            if p.exists() and digest(backup) != digest(p):
                raise RuntimeError("修改前副本校验失败")
            manifest["changes"].append(
                {
                    "target": str(p),
                    "backup": f"json-before/{i:03d}",
                    "before": digest(p) if p.exists() else None,
                    "after": None,
                }
            )
        if reinstall:
            manifest["profile"] = [str(layout.config), str(layout.storage)]
        manifest["backup_inventory"] = inventories
        manifest["backup_paths"] = {key: str(path) for key, path in sources.items()}
        write_json(batch / "manifest.json", manifest)
        return batch, manifest
    except (OSError, RuntimeError, ValueError, TypeError, KeyboardInterrupt, subprocess.SubprocessError):
        # Preserve partial backup for diagnosis; no cleanup has occurred.
        raise RuntimeError("备份未完成；已停止，未清理。保留备份目录：" + str(batch))


def protected_snapshot(layout, excluded):
    value = snapshot(layout.config) or {}
    if "file" in value and "." not in value:
        raise ValueError("配置根目录不是目录")
    prefixes = []
    for p in excluded:
        if layout.config in p.parents:
            prefixes.append(p.relative_to(layout.config).as_posix())
    return {
        k: v
        for k, v in value.items()
        if k != "." and not any(k == x or k.startswith(x + "/") for x in prefixes)
    }


def fingerprints(paths):
    return {p: snapshot(p) for p in paths}


def execute(layout, targets, changes, set_taipei, old_timezone, confirmed=None, *, reinstall=False):
    allowed = layout.reinstall_candidates() if reinstall else layout.candidates()
    if reinstall:
        if changes or set_taipei or confirmed is None:
            raise ValueError("整套重装不能附带其他操作")
        if (
            targets != {k: p for k, p in allowed.items() if p.exists()}
            or not targets
            or set(confirmed) != set(targets.values())
        ):
            raise ValueError("重装清单不完整或已变化，停止")
    if any(k not in allowed or p != allowed[k] for k, p in targets.items()):
        raise ValueError("目标不在窄白名单")
    json_allowed = [] if reinstall else layout.json_targets()
    if any(p not in json_allowed for p in changes):
        raise ValueError("JSON 修改目标不在白名单")
    if confirmed is not None and confirmed != fingerprints(confirmed):
        raise ValueError("清单生成后数据已变化，请重新审计")
    if not reinstall:
        settings_before = telemetry(read_json(layout.settings, {}))
        config_existed = layout.config.exists()
        protected_before = protected_snapshot(layout, list(targets.values()) + list(changes))
    batch, manifest = create_backup(layout, targets, changes, old_timezone, reinstall=reinstall)
    try:
        if confirmed is not None:
            under, active = process_state()
            if under or active or confirmed != fingerprints(confirmed):
                raise RuntimeError("备份期间进程或文件发生变化，停止")
        if reinstall and targets != {
            k: p for k, p in layout.reinstall_candidates().items() if p.exists()
        }:
            raise RuntimeError("备份期间发现新数据，停止")
        for move in manifest["moves"]:
            p = targets[move["id"]]
            guard(p, layout.home)
            if snapshot(p) != move["before"]:
                raise RuntimeError("目标在确认后发生变化，停止")
            dest = batch / move["stored"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            os.replace(p, dest)
            move["status"] = "moved"
            write_json(batch / "manifest.json", manifest)
        for item in manifest["changes"]:
            p = Path(item["target"])
            guard(p, layout.home)
            if (digest(p) if p.exists() else None) != item["before"]:
                raise RuntimeError("JSON 在备份后变化，停止")
            write_json(p, changes[p])
            item["after"] = digest(p)
            write_json(batch / "manifest.json", manifest)
        if set_taipei:
            manifest["timezone_change_requested"] = True
            write_json(batch / "manifest.json", manifest)
            r = subprocess.run(
                [system_exe("tzutil.exe"), "/s", "Taipei Standard Time"], check=False, capture_output=True
            )
            if r.returncode or timezone() != "Taipei Standard Time":
                raise RuntimeError("时区修改失败，可能缺少系统权限；不自动提权")
            manifest["timezone_changed"] = True
        if reinstall:
            require_idle()
            if any(p.exists() for p in layout.reinstall_candidates().values()):
                raise RuntimeError("原位置又出现了数据，请重新预览")
            for move in manifest["moves"]:
                if snapshot(batch / move["stored"]) != move["before"]:
                    raise RuntimeError("移出后内容不一致，保留备份并停止")
        else:
            if telemetry(read_json(layout.settings, {})) != settings_before:
                raise RuntimeError("遥测设置变化，停止")
            if config_existed and not layout.config.is_dir():
                raise RuntimeError("受保护配置根目录丢失，停止")
            if protected_snapshot(layout, list(targets.values()) + list(changes)) != protected_before:
                raise RuntimeError("受保护数据变化，停止")
        manifest["state"] = "complete"
        write_json(batch / "manifest.json", manifest)
    except (OSError, RuntimeError, ValueError, TypeError, KeyboardInterrupt, subprocess.SubprocessError):
        manifest["state"] = "partial"
        write_json(batch / "manifest.json", manifest)
        raise RuntimeError("部分完成，停止后续操作；备份/恢复清单：" + str(batch))
    return batch


def prepare_restore(layout, batch):
    batch = native_path(batch)
    guard(batch, layout.home)
    if batch.parent != layout.batches or not batch.name.startswith("batch-"):
        raise ValueError("不是本脚本的备份批次")
    guard(batch / "manifest.json", layout.home)
    manifest = read_json(batch / "manifest.json")
    if (
        not manifest
        or manifest.get("version") != 1
        or manifest.get("state") not in ("complete", "partial", "backed-up", "restoring")
    ):
        raise ValueError("批次不存在、版本不支持或已恢复")
    reinstall = manifest.get("mode") == "reinstall"
    if reinstall and (manifest.get("changes") or manifest.get("timezone_changed")):
        raise ValueError("重装备份不应包含单项修改，停止")
    allowed = layout.reinstall_candidates() if reinstall else layout.candidates()
    if reinstall:
        if manifest.get("profile") != [str(layout.config), str(layout.storage)]:
            raise ValueError("当前用户配置与备份时不同，停止恢复")
        original_keys = {item["id"] for item in manifest["moves"]}
        if any(p.exists() and key not in original_keys for key, p in allowed.items()):
            raise ValueError("发现备份时不存在的新安装数据，避免新旧数据混用，停止恢复")
    json_allowed = [] if reinstall else layout.json_targets()
    planned = []
    for item in manifest.get("moves", []):
        p = allowed.get(item["id"])
        stored = Path(item["stored"])
        if (
            p is None
            or str(p) != item["original"]
            or stored.parent != Path("quarantine")
            or not stored.name.isdigit()
        ):
            raise ValueError("恢复清单路径不合法")
        guard(p, layout.home)
        src = batch / stored
        guard(src, layout.home)
        if (
            item.get("restore") in ("pending", "done")
            and not src.exists()
            and snapshot(p) == item["before"]
        ):
            continue
        if not src.exists() and (item.get("status") == "moved" or snapshot(p) != item["before"]):
            raise ValueError("隔离副本缺失，无法自动恢复")
        if src.exists():
            if p.exists() or p.is_symlink():
                raise ValueError("原路径已有新数据，拒绝覆盖；请人工对比")
            if snapshot(src) != item["before"]:
                raise ValueError("隔离数据已变化，停止恢复")
            planned.append((src, p, item))
    json_restore = []
    for item in manifest.get("changes", []):
        p = Path(item["target"])
        guard(p, layout.home)
        if p not in json_allowed:
            raise ValueError("JSON 恢复目标不在白名单")
        expected = item.get("after")
        if (
            item.get("restore") in ("pending", "done")
            and (digest(p) if p.exists() else None) == item["before"]
        ):
            continue
        if expected is None:
            if (digest(p) if p.exists() else None) != item["before"]:
                raise ValueError("变更中断在未记录阶段，请按完整备份人工恢复")
            continue
        if not p.exists() or digest(p) != expected:
            raise ValueError("JSON 出现新变更，拒绝覆盖")
        rel = Path(item["backup"])
        if rel.parent != Path("json-before") or not rel.name.isdigit():
            raise ValueError("JSON 备份路径不合法")
        src = batch / rel
        guard(src, layout.home)
        if item["before"] is not None and (not src.is_file() or digest(src) != item["before"]):
            raise ValueError("JSON 备份校验失败")
        json_restore.append((src, p, item["before"], expected, item))
    restore_zone = manifest.get("timezone_changed")
    if restore_zone:
        current_zone = timezone()
        if manifest["state"] == "restoring" and current_zone == manifest["timezone_before"]:
            restore_zone = False
        elif current_zone != "Taipei Standard Time":
            raise ValueError("时区已有新变化，拒绝覆盖")
    if (
        manifest.get("timezone_change_requested")
        and not manifest.get("timezone_changed")
        and timezone() != manifest["timezone_before"]
    ):
        raise ValueError("时区操作中断，请先核对时区")
    return batch, manifest, planned, json_restore, restore_zone


def restore(layout, batch, *, reviewed=None):
    batch, manifest, planned, json_restore, restore_zone = prepare_restore(layout, batch)
    if reviewed is not None:
        if reviewed != restore_preview(batch, manifest, planned, json_restore, restore_zone):
            raise ValueError("恢复内容已变化，请重新预览")
        require_idle()
    manifest["state"] = "restoring"

    def checkpoint(item, status):
        item["restore"] = status
        write_json(batch / "manifest.json", manifest)

    write_json(batch / "manifest.json", manifest)
    for src, p, item in planned:
        checkpoint(item, "pending")
        guard(src, layout.home)
        if snapshot(src) != item["before"]:
            raise ValueError("隔离文件已变化，停止")
        guard(p, layout.home)
        p.parent.mkdir(parents=True, exist_ok=True)
        guard(p, layout.home)
        if p.exists():
            raise ValueError("恢复路径已有新数据，停止")
        src.rename(p)
        checkpoint(item, "done")
    for src, p, before, expected, item in json_restore:
        checkpoint(item, "pending")
        guard(p, layout.home)
        if digest(p) != expected:
            raise ValueError("恢复期间配置已变化，停止")
        if before is None:
            dest = batch / "restore-created-settings.json"
            if dest.exists():
                raise ValueError("恢复暂存文件已存在")
            p.rename(dest)
        else:
            # Quarantine the modified file rather than permanently delete it.
            dest = batch / ("restore-modified-" + str(len(list(batch.glob("restore-modified-*")))))
            if dest.exists():
                raise ValueError("恢复暂存文件已存在")
            shutil.copy2(p, dest)
            with tempfile.NamedTemporaryFile(dir=p.parent, delete=False) as f:
                tmp = Path(f.name)
            try:
                shutil.copy2(src, tmp)
                if digest(tmp) != before or digest(p) != expected:
                    raise ValueError("恢复期间文件发生变化，停止")
                os.replace(tmp, p)
            finally:
                tmp.unlink(missing_ok=True)
        checkpoint(item, "done")
    if restore_zone:
        r = subprocess.run(
            [system_exe("tzutil.exe"), "/s", manifest["timezone_before"]],
            check=False,
            capture_output=True,
        )
        if r.returncode or timezone() != manifest["timezone_before"]:
            raise RuntimeError("数据已恢复，但时区恢复失败，请手动设置")
    manifest["state"] = "restored"
    write_json(batch / "manifest.json", manifest)
    return len(planned) + len(json_restore)


SCOPE_GROUPS = ("cli-cache", "cli-logs", "desktop-cache", "desktop-logs")


def group(key):
    if key.startswith("reset-desktop-"):
        return "desktop-profile"
    if key.startswith("reset-"):
        return {
            "reset-cli": "cli-profile",
            "reset-identity": "cli-identity",
            "reset-legacy": "cli-identity",
            "reset-credentials": "credentials",
        }.get(key, "cli-cache")
    if key == "cli-credentials":
        return "credentials"
    if key.startswith("desktop-"):
        return "desktop-logs" if key.endswith((":logs", ":Crashpad/reports")) else "desktop-cache"
    if key in ("cli:usage.jsonl", "cli:usage.with-fix.jsonl", "cli:telemetry"):
        return "cli-logs"
    return "cli-cache"


def require_idle():
    under, active = process_state()
    if under or active:
        raise ValueError("Claude 正在运行或当前 Agent 由 Claude 启动，已停止。退出后重新预览。")


def audit(layout, under, active, old):
    files = layout.json_targets()
    telemetry(read_json(layout.settings, {}))
    history = guard(layout.config / "history.jsonl", layout.home)
    identity = []
    for p in layout.identities:
        if p.is_file():
            data = read_json(p)
            identity.append(
                {
                    "path": str(p),
                    "userID": "userID" in data,
                    "machineID": "machineID" in data,
                    "account_cache_fields": len(ACCOUNT_CACHE.intersection(data)),
                }
            )
    return {
        "config": str(layout.config),
        "process_count": len(active),
        "inside_claude": under,
        "timezone": old,
        "identity": identity,
        "history_exists": history.is_file(),
        "internal_backups": sum(p.parent == layout.config / "backups" for p in files),
        "credential_file": (layout.storage / ".credentials.json").is_file(),
    }


def measure(path, inventory):
    if inventory is None:
        return {"files": 0, "bytes": 0}
    if "." not in inventory:
        return {"files": 1, "bytes": path.stat().st_size}
    files = [path / rel for rel, kind in inventory.items() if kind != "dir"]
    return {"files": len(files), "bytes": sum(p.stat().st_size for p in files)}


def move_summary(entries):
    groups = {}
    for entry in entries:
        total = groups.setdefault(entry["group"], {"items": 0, "files": 0, "bytes": 0})
        total["items"] += 1
        total["files"] += entry["files"]
        total["bytes"] += entry["bytes"]
    return groups


def plan_id(public, private):
    # A stable snapshot check. The calling agent obtains approval in chat.
    data = json.dumps([public, private], sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(data.encode("ascii")).hexdigest()


def reinstall_preview(layout, under, active, old):
    allowed = layout.reinstall_candidates()
    targets = {k: p for k, p in allowed.items() if p.exists()}
    before = fingerprints(targets.values())
    moves = []
    for k, p in targets.items():
        tree = before[p]
        if tree is None:
            raise ValueError("预览期间目录变化，请重新预览")
        if any(
            filename.lower().split("/")[-1] == ".git"
            and not (
                k == "reset-cli"
                and filename.lower().startswith(("plugins/marketplaces/", "plugins/cache/"))
            )
            for filename in tree
        ):
            raise ValueError("配置目录内含 Git 仓库，先独立保管该仓库再重试")
        moves.append({"group": group(k), "path": str(p), **measure(p, tree)})
    inventory = before.get(layout.config, {})
    top = {name.split("/", 1)[0] for name in inventory}
    ids = []
    for p in layout.identities:
        if p.is_file():
            try:
                record = read_json(p)
                fields = {key: key in record for key in ("userID", "machineID")}
            except (TypeError, ValueError):
                fields = {"unreadable_json": True}
            ids.append({"path": str(p), **fields})
    report = {
        "config": str(layout.config),
        "process_count": len(active),
        "inside_claude": under,
        "timezone": old,
        "identity": ids,
        "profile_override": layout.config != layout.home / ".claude",
        "storage": str(layout.storage),
        "history_exists": "history.jsonl" in top,
        "credential_file": ".credentials.json" in top or "reset-credentials" in targets,
        "internal_backups": sum(x.startswith("backups/.claude.json.backup.") for x in inventory),
        "included": sorted(
            top.intersection(
                {
                    "sessions",
                    "projects",
                    "file-history",
                    "history.jsonl",
                    "skills",
                    "agents",
                    "plugins",
                    "hooks",
                    "commands",
                    "settings.json",
                    "settings.local.json",
                    "CLAUDE.md",
                    "backups",
                    "mcp-servers",
                    "usage-data",
                    "debug",
                    "tasks",
                    "scheduled-tasks",
                    "plans",
                }
            )
        ),
    }
    report["desktop_workspaces"] = sorted(
        {
            part
            for p, tree in before.items()
            if p != layout.config
            for part in ("scratch-workspaces", "local-agent-mode-sessions", "vm_bundles")
            if part in tree or p.name == part
        }
    )
    view = {
        "operation": "reinstall",
        "scope": ["reinstall"],
        "audit": report,
        "backup_root": str(layout.batches),
        "move": moves,
        "summary": move_summary(moves),
        "edit": [],
        "timezone_to": None,
        "backup_bytes": sum(item["bytes"] for item in moves),
        "outside_scope": [
            "project_files",
            "cloud_history",
            "browser",
            "environment",
            "other_profiles",
            "installed_programs",
            "existing_backups",
        ],
    }
    if targets:
        previous = sorted(p.name for p in layout.batches.glob("batch-*"))
        view["plan_id"] = plan_id(view, [previous, {str(p): v for p, v in before.items()}])
    return view, targets, {}, False, before


def cleanup_preview(layout, args, report, existing):
    scopes = set(args.scope or ())
    targets = {
        k: p
        for k, p in existing.items()
        if group(k) in scopes or (args.credentials and k == "cli-credentials")
    }
    simple = {None: 0, "on": 1, "off": 2}[args.simple]
    old = report["timezone"]
    zone = args.taipei and old != "Taipei Standard Time"
    watched = list(targets.values())
    if args.rotate:
        watched.extend(layout.json_targets())
    elif simple:
        watched.append(layout.settings)
    before = fingerprints(watched)
    changes = prepare_changes(layout, args.rotate, simple)
    moves = [{"group": group(k), "path": str(p), **measure(p, before[p])} for k, p in targets.items()]
    edits = []
    for path in changes:
        if path == layout.settings:
            edits.append({"path": str(path), "simple": args.simple})
        else:
            original = read_json(path)
            edits.append(
                {
                    "path": str(path),
                    "internal_backup": path.parent == layout.config / "backups",
                    "rotate": [key for key in ("userID", "machineID") if key in original],
                    "remove_account_fields": len(ACCOUNT_CACHE.intersection(original)),
                }
            )
    view = {
        "operation": "cleanup",
        "audit": report,
        "backup_root": str(layout.batches),
        "scope": sorted(scopes),
        "move": moves,
        "summary": move_summary(moves),
        "edit": edits,
        "timezone_to": "Taipei Standard Time" if zone else None,
        "options": {
            "credentials": args.credentials,
            "rotate": args.rotate,
            "simple": args.simple,
            "taipei": args.taipei,
        },
    }
    if targets or changes or zone:
        # A new batch invalidates older previews even if a restore brought all files back.
        previous = sorted(p.name for p in layout.batches.glob("batch-*"))
        view["plan_id"] = plan_id(
            view, [previous, {str(p): snapshot_data for p, snapshot_data in before.items()}]
        )
    return view, targets, changes, zone, before


def restore_preview(batch, manifest, planned, json_restore, restore_zone):
    view = {
        "operation": "restore",
        "mode": manifest.get("mode", "maintenance"),
        "batch": str(batch),
        "state": manifest["state"],
        "move": [
            {"path": str(p), "group": group(item["id"]), **measure(src, item["before"])}
            for src, p, item in planned
        ],
        "edit": [
            {"path": str(p), "action": "restore_original" if before is not None else "undo_creation"}
            for _, p, before, _, _ in json_restore
        ],
        "timezone_to": manifest["timezone_before"] if restore_zone else None,
    }
    view["summary"] = move_summary(view["move"])
    view["plan_id"] = plan_id(view, manifest)
    return view


def batches(layout):
    result = []
    for path in sorted(layout.batches.glob("batch-*"), reverse=True):
        manifest = guard(path / "manifest.json", layout.home)
        if manifest.is_file():
            data = read_json(manifest)
            if data.get("version") == 1 and data.get("state") in (
                "complete",
                "partial",
                "backed-up",
                "restoring",
            ):
                result.append(
                    {
                        "batch": str(path),
                        "state": data["state"],
                        "mode": data.get("mode", "maintenance"),
                        "moves": len(data["moves"]),
                        "edits": len(data["changes"]),
                        "timezone_changed": bool(data.get("timezone_changed")),
                    }
                )
    return result


def emit(value):
    print(json.dumps(value, ensure_ascii=False))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    modes = ap.add_mutually_exclusive_group()
    modes.add_argument("--reinstall", action="store_true")
    modes.add_argument("--audit", action="store_true")
    modes.add_argument("--list-batches", action="store_true")
    modes.add_argument("--restore", metavar="BATCH")
    ap.add_argument("--scope", action="append", choices=SCOPE_GROUPS)
    ap.add_argument("--rotate", action="store_true")
    ap.add_argument("--credentials", action="store_true")
    ap.add_argument("--simple", choices=("on", "off"))
    ap.add_argument("--taipei", action="store_true")
    ap.add_argument("--apply", metavar="PLAN_ID")
    args = ap.parse_args(argv)
    try:
        if sys.version_info < (3, 10):  # noqa: UP036 - launcher may invoke an older interpreter
            raise ValueError("需要 Python 3.10 或更高版本")
        if not is_windows():
            raise ValueError("需要原生 Windows 环境，当前环境未执行任何修改")
        if (args.reinstall or args.audit or args.list_batches or args.restore is not None) and (
            args.scope or args.rotate or args.credentials or args.simple or args.taipei
        ):
            raise ValueError("重装、只读检查、列批次、恢复均不能附带其他选项")
        applying = args.apply is not None
        if applying and (args.audit or args.list_batches or len(args.apply) != 64):
            raise ValueError("缺少相符的清单，请重新预览")
        layout = Layout.current()
        if args.list_batches:
            emit({"status": "read_only", "batches": batches(layout)})
            return 0
        under, active = process_state()
        if applying and (under or active):
            raise ValueError("Claude 正在运行或当前 Agent 由 Claude 启动，已停止。退出后重新预览。")
        if args.restore is not None:
            if not args.restore.strip():
                raise ValueError("请指定要恢复的批次")
            view = restore_preview(*prepare_restore(layout, args.restore))
        elif not (
            args.scope or args.rotate or args.credentials or args.simple or args.taipei or args.audit
        ):
            view, targets, changes, zone, before = reinstall_preview(layout, under, active, timezone())
            report = view["audit"]
        else:
            existing = {k: p for k, p in layout.candidates().items() if p.exists()}
            report = audit(layout, under, active, timezone())
            if args.audit:
                emit(
                    {
                        "status": "read_only",
                        "audit": report,
                        "available": [{"group": group(k), "path": str(p)} for k, p in existing.items()],
                    }
                )
                return 0
            view, targets, changes, zone, before = cleanup_preview(layout, args, report, existing)
        if not applying:
            status = "awaiting_chat" if "plan_id" in view else "nothing_to_do"
            if under or active:
                view.pop("plan_id", None)
                status = "blocked_by_claude"
            emit({"status": status, **view})
            return 0
        if args.apply != view.get("plan_id"):
            raise ValueError("范围、文件或批次与预览不符，未执行。请重新展示清单并在对话中确认")
        if args.restore is not None:
            count = restore(layout, args.restore, reviewed=view)
            emit(
                {
                    "status": "restored",
                    "items": count,
                    "batch": view["batch"],
                    "timezone_to": view["timezone_to"],
                }
            )
        else:
            require_idle()
            if zone and timezone() != report["timezone"]:
                raise ValueError("时区已变化，请重新预览")
            batch = execute(
                layout,
                targets,
                changes,
                zone,
                report["timezone"],
                before,
                reinstall=view["operation"] == "reinstall",
            )
            emit(
                {
                    "status": "complete",
                    "operation": view["operation"],
                    "batch": str(batch),
                    "moved": len(targets),
                    "edited": len(changes),
                    "timezone_to": view["timezone_to"],
                }
            )
        return 0
    except (
        OSError,
        ValueError,
        RuntimeError,
        subprocess.SubprocessError,
        KeyError,
        TypeError,
        AttributeError,
        KeyboardInterrupt,
    ) as exc:
        reason = str(exc) if type(exc) in (ValueError, RuntimeError) else type(exc).__name__
        emit({"status": "stopped", "reason": reason, "restore_batch": args.restore})
        return 2


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
