from __future__ import annotations

import fcntl
import hashlib
import json
import os
import plistlib
import re
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

from .desktop_package import (
    DesktopPackageError,
    VerifiedDesktopBundle,
    verify_installed_release,
    verify_release_bundle,
)


SERVICE_CONFIG_SCHEMA = "hapa.wisdom-studio.desktop-service-config.v1"
SERVICE_STATUS_SCHEMA = "hapa.wisdom-studio.desktop-service-status.v1"
LIFECYCLE_EVENT_SCHEMA = "hapa.wisdom-studio.desktop-lifecycle-event.v1"
BACKUP_SCHEMA = "hapa.wisdom-studio.desktop-backup.v1"
LAUNCH_AGENT_LABEL = "ai.hapa.wisdom-studio"
PACKAGE_ID = "hapa-wisdom-studio"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8800
MINIMUM_PYTHON = (3, 9)
CONFIG_FIELDS = {
    "schemaVersion", "label", "host", "port", "dataPath", "databasePath",
    "backupPath", "tokenFile", "currentReleasePath", "releaseId",
    "pythonExecutable", "storyboardTimeoutSeconds", "logPath", "createdAt", "updatedAt",
}
EVENT_FIELDS = {
    "schemaVersion", "sequence", "eventType", "releaseId", "details",
    "createdAt", "previousDigest", "recordDigest",
}
SAFE_EVENT_TYPES = {
    "installed", "started", "stopped", "restarted", "reloaded", "repaired",
    "port-reassigned", "backup-created", "upgrade-activated",
    "upgrade-reverted", "rollback-activated", "rollback-reverted",
}
SENSITIVE_NAME = re.compile(r"(?i)(token|secret|password|credential|authorization)")


class DesktopLifecycleError(Exception):
    def __init__(self, code: str, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.details = details or {}

    def document(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": str(self), "details": self.details}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _digest_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _digest_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _private_directory(path: Path) -> None:
    if path.exists() and path.is_symlink():
        raise DesktopLifecycleError("lifecycle_path_unsafe", "managed directory may not be a symlink")
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path, 0o700)


def _atomic_write(path: Path, content: bytes, mode: int) -> None:
    _private_directory(path.parent)
    if path.exists() and path.is_symlink():
        raise DesktopLifecycleError("lifecycle_path_unsafe", "managed file may not be a symlink")
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as output:
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
        directory_descriptor = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_descriptor)
        finally:
            os.close(directory_descriptor)
    finally:
        temporary.unlink(missing_ok=True)


def _atomic_json(path: Path, document: Any, mode: int = 0o600) -> None:
    content = json.dumps(document, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8") + b"\n"
    _atomic_write(path, content, mode)


def _safe_event_details(value: dict[str, Any] | None) -> dict[str, Any]:
    details = dict(value or {})
    for key, item in details.items():
        if SENSITIVE_NAME.search(str(key)):
            raise DesktopLifecycleError(
                "lifecycle_event_sensitive",
                "lifecycle history may not contain credential fields",
            )
        if not isinstance(item, (str, int, float, bool, type(None), list, dict)):
            raise DesktopLifecycleError(
                "lifecycle_event_invalid",
                "lifecycle history contains an unsupported value",
            )
    return details


@dataclass(frozen=True)
class LifecyclePaths:
    support_root: Path
    data_root: Path
    backup_root: Path
    log_root: Path
    launch_agent_path: Path
    applications_command_path: Path

    @classmethod
    def defaults(cls, home: str | Path | None = None) -> "LifecyclePaths":
        owner_home = Path(home or Path.home()).expanduser().resolve()
        return cls(
            support_root=owner_home / "Library" / "Application Support" / "Hapa Wisdom Studio",
            data_root=owner_home / ".hapa-wisdom-studio",
            backup_root=owner_home / ".hapa-wisdom-studio" / "backups",
            log_root=owner_home / "Library" / "Logs" / "Hapa Wisdom Studio",
            launch_agent_path=owner_home / "Library" / "LaunchAgents" / f"{LAUNCH_AGENT_LABEL}.plist",
            applications_command_path=owner_home / "Applications" / "Hapa Wisdom Studio.command",
        )

    @property
    def releases_root(self) -> Path:
        return self.support_root / "releases"

    @property
    def packages_root(self) -> Path:
        return self.support_root / "packages"

    @property
    def runtime_root(self) -> Path:
        return self.support_root / "runtime"

    @property
    def state_root(self) -> Path:
        return self.support_root / "state"

    @property
    def config_root(self) -> Path:
        return self.support_root / "config"

    @property
    def current_link(self) -> Path:
        return self.support_root / "current"

    @property
    def config_path(self) -> Path:
        return self.config_root / "service.json"

    @property
    def lifecycle_log_path(self) -> Path:
        return self.state_root / "lifecycle-events.jsonl"

    @property
    def lifecycle_lock_path(self) -> Path:
        return self.state_root / "lifecycle.lock"

    @property
    def service_runner_path(self) -> Path:
        return self.runtime_root / "service_runner.py"

    @property
    def control_runner_path(self) -> Path:
        return self.runtime_root / "control_runner.py"

    @property
    def database_path(self) -> Path:
        return self.data_root / "wisdom-studio.sqlite3"

    @property
    def token_path(self) -> Path:
        return self.data_root / "node.token"

    @property
    def stdout_log_path(self) -> Path:
        return self.log_root / "service.stdout.log"

    @property
    def stderr_log_path(self) -> Path:
        return self.log_root / "service.stderr.log"

    def ensure(self) -> None:
        for directory in (
            self.support_root, self.releases_root, self.packages_root,
            self.runtime_root, self.state_root, self.config_root, self.data_root,
            self.backup_root, self.log_root, self.launch_agent_path.parent,
            self.applications_command_path.parent,
        ):
            _private_directory(directory)

    def public_document(self) -> dict[str, str]:
        # Deliberately excludes the credential file path.
        return {
            "support": str(self.support_root),
            "data": str(self.data_root),
            "database": str(self.database_path),
            "backups": str(self.backup_root),
            "logs": str(self.log_root),
            "releases": str(self.releases_root),
            "currentRelease": str(self.current_link),
            "launchAgent": str(self.launch_agent_path),
            "desktopControl": str(self.applications_command_path),
        }


class LifecycleLedger:
    def __init__(self, path: Path) -> None:
        self.path = path

    def read(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        if self.path.is_symlink():
            raise DesktopLifecycleError("lifecycle_ledger_unsafe", "lifecycle ledger may not be a symlink")
        records: list[dict[str, Any]] = []
        previous: str | None = None
        for expected, line in enumerate(self.path.read_text(encoding="utf-8").splitlines(), 1):
            try:
                record = json.loads(line)
            except json.JSONDecodeError as error:
                raise DesktopLifecycleError("lifecycle_ledger_tampered", "lifecycle ledger is invalid") from error
            if not isinstance(record, dict) or set(record) != EVENT_FIELDS:
                raise DesktopLifecycleError("lifecycle_ledger_tampered", "lifecycle ledger record is not closed")
            supplied = record["recordDigest"]
            material = {key: value for key, value in record.items() if key != "recordDigest"}
            if (
                record["schemaVersion"] != LIFECYCLE_EVENT_SCHEMA
                or record["sequence"] != expected
                or record["previousDigest"] != previous
                or record["eventType"] not in SAFE_EVENT_TYPES
                or supplied != _digest_bytes(_canonical_bytes(material))
            ):
                raise DesktopLifecycleError("lifecycle_ledger_tampered", "lifecycle ledger does not replay")
            previous = supplied
            records.append(record)
        return records

    def append(
        self,
        event_type: str,
        release_id: str | None,
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if event_type not in SAFE_EVENT_TYPES:
            raise DesktopLifecycleError("lifecycle_event_invalid", "lifecycle event type is unsupported")
        history = self.read()
        material = {
            "schemaVersion": LIFECYCLE_EVENT_SCHEMA,
            "sequence": len(history) + 1,
            "eventType": event_type,
            "releaseId": release_id,
            "details": _safe_event_details(details),
            "createdAt": _utc_now(),
            "previousDigest": history[-1]["recordDigest"] if history else None,
        }
        record = {**material, "recordDigest": _digest_bytes(_canonical_bytes(material))}
        _private_directory(self.path.parent)
        if self.path.exists() and self.path.is_symlink():
            raise DesktopLifecycleError("lifecycle_ledger_unsafe", "lifecycle ledger may not be a symlink")
        descriptor = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.write(descriptor, _canonical_bytes(record) + b"\n")
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        os.chmod(self.path, 0o600)
        return record


class LaunchCtl:
    """Minimal user-domain launchctl adapter with bounded, credential-free output."""

    def __init__(self, label: str = LAUNCH_AGENT_LABEL, uid: int | None = None) -> None:
        self.label = label
        self.uid = os.getuid() if uid is None else uid
        self.domain = f"gui/{self.uid}"
        self.service = f"{self.domain}/{self.label}"

    @staticmethod
    def _run(arguments: list[str], *, tolerate: bool = False) -> subprocess.CompletedProcess[str]:
        try:
            completed = subprocess.run(
                ["/bin/launchctl", *arguments], check=False, capture_output=True,
                text=True, timeout=20, env={"PATH": "/usr/bin:/bin:/usr/sbin:/sbin"},
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise DesktopLifecycleError("launchctl_unavailable", "macOS service control is unavailable") from error
        if completed.returncode != 0 and not tolerate:
            raise DesktopLifecycleError(
                "launchctl_failed", "macOS service control failed",
                details={"exitCode": completed.returncode},
            )
        return completed

    def status(self) -> dict[str, Any]:
        completed = self._run(["print", self.service], tolerate=True)
        if completed.returncode != 0:
            return {"loaded": False, "running": False, "pid": None}
        state = re.search(r"\bstate\s*=\s*([^\n]+)", completed.stdout)
        pid = re.search(r"\bpid\s*=\s*(\d+)", completed.stdout)
        state_value = state.group(1).strip() if state else "loaded"
        return {
            "loaded": True,
            "running": state_value == "running" or pid is not None,
            "pid": int(pid.group(1)) if pid else None,
        }

    def bootout(self) -> None:
        self._run(["bootout", self.service], tolerate=True)

    def bootstrap(self, plist_path: Path) -> None:
        self._run(["bootstrap", self.domain, str(plist_path)])

    def kickstart(self) -> None:
        self._run(["kickstart", "-k", self.service])


def _health_probe(host: str, port: int, timeout: float = 1.0) -> dict[str, Any] | None:
    request = urllib.request.Request(f"http://{host}:{port}/health", method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if response.status != 200 or "json" not in response.headers.get("Content-Type", ""):
                return None
            document = json.loads(response.read())
    except (OSError, urllib.error.URLError, ValueError, json.JSONDecodeError):
        return None
    return document if isinstance(document, dict) else None


def inspect_port(
    host: str,
    port: int,
    *,
    health_probe: Callable[[str, int, float], dict[str, Any] | None] = _health_probe,
) -> dict[str, Any]:
    try:
        with socket.create_connection((host, port), timeout=0.25):
            pass
    except OSError:
        return {"state": "available", "studioHealth": None}
    health = health_probe(host, port, 0.75)
    if health and health.get("ok") is True and health.get("nodeId") == PACKAGE_ID:
        return {
            "state": "wisdom-studio",
            "studioHealth": {"ok": True, "nodeId": PACKAGE_ID, "version": health.get("version")},
        }
    return {"state": "occupied-by-another-service", "studioHealth": None}


def _validate_python(executable: str | Path) -> Path:
    path = Path(executable).expanduser().resolve()
    if not path.is_file() or not os.access(path, os.X_OK):
        raise DesktopLifecycleError("python_runtime_missing", "a usable Python runtime was not found")
    try:
        completed = subprocess.run(
            [str(path), "-c", "import sys; print('%s.%s' % sys.version_info[:2])"],
            check=False, capture_output=True, text=True, timeout=10,
        )
        version = tuple(int(item) for item in completed.stdout.strip().split(".", 1))
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        raise DesktopLifecycleError("python_runtime_invalid", "Python runtime could not be verified") from error
    if completed.returncode != 0 or version < MINIMUM_PYTHON:
        raise DesktopLifecycleError(
            "python_runtime_unsupported",
            f"Python {MINIMUM_PYTHON[0]}.{MINIMUM_PYTHON[1]} or newer is required",
        )
    return path


def _validate_config(document: Any) -> dict[str, Any]:
    if not isinstance(document, dict) or set(document) != CONFIG_FIELDS:
        raise DesktopLifecycleError("service_config_invalid", "desktop service configuration is not closed")
    if document["schemaVersion"] != SERVICE_CONFIG_SCHEMA or document["label"] != LAUNCH_AGENT_LABEL:
        raise DesktopLifecycleError("service_config_invalid", "desktop service configuration identity is invalid")
    if document["host"] != DEFAULT_HOST:
        raise DesktopLifecycleError("service_config_invalid", "desktop service must remain loopback-only")
    port = document["port"]
    if isinstance(port, bool) or not isinstance(port, int) or not 1024 <= port <= 65535:
        raise DesktopLifecycleError("service_config_invalid", "desktop service port is invalid")
    storyboard_timeout = document["storyboardTimeoutSeconds"]
    if isinstance(storyboard_timeout, bool) or storyboard_timeout != 300:
        raise DesktopLifecycleError("service_config_invalid", "desktop Storyboard timeout is invalid")
    for field in (
        "dataPath", "databasePath", "backupPath", "tokenFile", "currentReleasePath",
        "pythonExecutable", "logPath",
    ):
        if not isinstance(document[field], str) or not Path(document[field]).is_absolute():
            raise DesktopLifecycleError("service_config_invalid", f"{field} must be an absolute path")
    return document


def _ensure_token_without_reading(path: Path) -> bool:
    _private_directory(path.parent)
    if path.exists():
        if path.is_symlink() or not path.is_file():
            raise DesktopLifecycleError("token_file_unsafe", "credential file must be a regular file")
        os.chmod(path, 0o600)
        return False
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(descriptor, (secrets.token_urlsafe(36) + "\n").encode("utf-8"))
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    return True


def _launch_agent_document(config: dict[str, Any], paths: LifecyclePaths) -> dict[str, Any]:
    return {
        "Label": LAUNCH_AGENT_LABEL,
        "ProgramArguments": [
            config["pythonExecutable"], str(paths.service_runner_path),
            "--config", str(paths.config_path),
        ],
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "ProcessType": "Interactive",
        "ThrottleInterval": 10,
        "Umask": 0o077,
        "WorkingDirectory": str(paths.support_root),
        "StandardOutPath": str(paths.stdout_log_path),
        "StandardErrorPath": str(paths.stderr_log_path),
    }


def _validate_managed_launch_agent(existing: Any, paths: LifecyclePaths) -> None:
    arguments = existing.get("ProgramArguments") if isinstance(existing, dict) else None
    if (
        not isinstance(existing, dict)
        or existing.get("Label") != LAUNCH_AGENT_LABEL
        or not isinstance(arguments, list)
        or len(arguments) != 4
        or arguments[1:] != [str(paths.service_runner_path), "--config", str(paths.config_path)]
    ):
        raise DesktopLifecycleError(
            "launch_agent_unmanaged",
            "an unrelated LaunchAgent already occupies the Wisdom Studio service path",
        )


def _switch_current_link(link: Path, release: Path) -> None:
    if not release.is_dir():
        raise DesktopLifecycleError("release_missing", "release directory does not exist")
    _private_directory(link.parent)
    if link.exists() and not link.is_symlink():
        raise DesktopLifecycleError("current_release_unsafe", "current release path is not a managed link")
    temporary = link.with_name(f".{link.name}.{os.getpid()}.tmp")
    temporary.unlink(missing_ok=True)
    temporary.symlink_to(release)
    os.replace(temporary, link)


class DesktopLifecycle:
    def __init__(
        self,
        paths: LifecyclePaths | None = None,
        *,
        launchctl: LaunchCtl | None = None,
        python_executable: str | Path | None = None,
        health_probe: Callable[[str, int, float], dict[str, Any] | None] = _health_probe,
        sleeper: Callable[[float], None] = time.sleep,
        port_inspector: Callable[[str, int], dict[str, Any]] | None = None,
    ) -> None:
        self.paths = paths or LifecyclePaths.defaults()
        self.launchctl = launchctl or LaunchCtl()
        self.python_executable = _validate_python(python_executable or sys.executable)
        self.health_probe = health_probe
        self.sleeper = sleeper
        self.port_inspector = port_inspector
        self.ledger = LifecycleLedger(self.paths.lifecycle_log_path)

    @contextmanager
    def _locked(self) -> Iterator[None]:
        self.paths.ensure()
        descriptor = os.open(self.paths.lifecycle_lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            yield
        finally:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
            os.close(descriptor)

    def _load_config(self, *, required: bool = True) -> dict[str, Any] | None:
        if not self.paths.config_path.exists():
            if required:
                raise DesktopLifecycleError("service_not_installed", "Hapa Wisdom Studio is not installed")
            return None
        if self.paths.config_path.is_symlink():
            raise DesktopLifecycleError("service_config_unsafe", "desktop service configuration may not be a symlink")
        try:
            document = json.loads(self.paths.config_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise DesktopLifecycleError("service_config_invalid", "desktop service configuration is unreadable") from error
        config = _validate_config(document)
        expected_paths = {
            "dataPath": self.paths.data_root,
            "databasePath": self.paths.database_path,
            "backupPath": self.paths.backup_root,
            "tokenFile": self.paths.token_path,
            "currentReleasePath": self.paths.current_link,
            "logPath": self.paths.log_root,
        }
        drifted = [
            field
            for field, expected in expected_paths.items()
            if Path(config[field]).expanduser() != expected
        ]
        if Path(config["pythonExecutable"]).expanduser() != self.python_executable:
            drifted.append("pythonExecutable")
        if drifted:
            raise DesktopLifecycleError(
                "service_config_path_drift",
                "desktop service configuration contains unexpected managed paths",
                details={"fields": sorted(drifted)},
            )
        return config

    def _write_config(self, config: dict[str, Any]) -> None:
        _validate_config(config)
        _atomic_json(self.paths.config_path, config)

    def _new_config(self, release_id: str, port: int) -> dict[str, Any]:
        now = _utc_now()
        return _validate_config({
            "schemaVersion": SERVICE_CONFIG_SCHEMA,
            "label": LAUNCH_AGENT_LABEL,
            "host": DEFAULT_HOST,
            "port": port,
            "dataPath": str(self.paths.data_root),
            "databasePath": str(self.paths.database_path),
            "backupPath": str(self.paths.backup_root),
            "tokenFile": str(self.paths.token_path),
            "currentReleasePath": str(self.paths.current_link),
            "releaseId": release_id,
            "pythonExecutable": str(self.python_executable),
            "storyboardTimeoutSeconds": 300,
            "logPath": str(self.paths.log_root),
            "createdAt": now,
            "updatedAt": now,
        })

    def _write_launch_agent(self, config: dict[str, Any]) -> dict[str, Any]:
        expected = _launch_agent_document(config, self.paths)
        self._assert_launch_agent_managed_or_absent()
        _atomic_write(
            self.paths.launch_agent_path,
            plistlib.dumps(expected, fmt=plistlib.FMT_XML, sort_keys=True),
            0o600,
        )
        return expected

    def _assert_launch_agent_managed_or_absent(self) -> None:
        if self.paths.launch_agent_path.exists():
            if self.paths.launch_agent_path.is_symlink():
                raise DesktopLifecycleError("launch_agent_unsafe", "LaunchAgent may not be a symlink")
            try:
                existing = plistlib.loads(self.paths.launch_agent_path.read_bytes())
            except Exception as error:
                raise DesktopLifecycleError("launch_agent_unmanaged", "existing LaunchAgent is unreadable") from error
            _validate_managed_launch_agent(existing, self.paths)

    def _cache_bundle(self, bundle: VerifiedDesktopBundle) -> Path:
        destination = self.paths.packages_root / bundle.path.name
        if destination.exists():
            if destination.is_symlink() or _digest_file(destination) != _digest_file(bundle.path):
                raise DesktopLifecycleError("package_cache_conflict", "cached release bundle differs")
            return destination
        temporary = destination.with_name(f".{destination.name}.{os.getpid()}.tmp")
        shutil.copyfile(bundle.path, temporary)
        os.chmod(temporary, 0o600)
        os.replace(temporary, destination)
        return destination

    def _install_runtime_assets(self, bundle: VerifiedDesktopBundle) -> None:
        expected = {
            self.paths.service_runner_path: ("runtime/service_runner.py", 0o700),
            self.paths.control_runner_path: ("runtime/control_runner.py", 0o700),
            self.paths.applications_command_path: ("control/Hapa Wisdom Studio.command", 0o700),
        }
        for destination, (archive_path, mode) in expected.items():
            if destination.exists() and destination.is_symlink():
                raise DesktopLifecycleError("runtime_asset_unsafe", "desktop runtime asset may not be a symlink")
            if destination == self.paths.applications_command_path and destination.exists():
                current = destination.read_text(encoding="utf-8", errors="replace")
                if "Managed by Hapa Wisdom Studio desktop lifecycle" not in current:
                    raise DesktopLifecycleError(
                        "desktop_control_unmanaged",
                        "an unrelated file already occupies the desktop control path",
                    )
            _atomic_write(destination, bundle.read(archive_path), mode)

    def _install_release(self, bundle: VerifiedDesktopBundle) -> Path:
        destination = self.paths.releases_root / bundle.release_id
        if destination.exists():
            manifest = verify_installed_release(destination)
            if manifest["releaseId"] != bundle.release_id:
                raise DesktopLifecycleError("installed_release_conflict", "installed release identity differs")
            return destination
        return bundle.extract_release(destination)

    def _bundle_for_release(self, release_id: str) -> VerifiedDesktopBundle | None:
        for artifact in sorted(self.paths.packages_root.glob("*.hwsbundle")):
            try:
                bundle = verify_release_bundle(artifact, allow_unsigned_local=True)
            except DesktopPackageError:
                continue
            if bundle.release_id == release_id:
                return bundle
        return None

    def _release_path(self, release_id: str) -> Path:
        if not release_id or "/" in release_id or release_id in {".", ".."}:
            raise DesktopLifecycleError("release_id_invalid", "release identifier is invalid")
        path = self.paths.releases_root / release_id
        manifest = verify_installed_release(path)
        if manifest["releaseId"] != release_id:
            raise DesktopLifecycleError("release_id_invalid", "installed release identity does not match")
        return path

    def install(
        self,
        artifact: str | Path,
        *,
        port: int = DEFAULT_PORT,
        allow_unsigned_local: bool = False,
        start: bool = True,
    ) -> dict[str, Any]:
        if isinstance(port, bool) or not isinstance(port, int) or not 1024 <= port <= 65535:
            raise DesktopLifecycleError("port_invalid", "port must be from 1024 through 65535")
        try:
            bundle = verify_release_bundle(artifact, allow_unsigned_local=allow_unsigned_local)
        except DesktopPackageError as error:
            raise DesktopLifecycleError(error.code, str(error)) from error
        with self._locked():
            self._assert_launch_agent_managed_or_absent()
            existing = self._load_config(required=False)
            if existing and existing["releaseId"] != bundle.release_id:
                raise DesktopLifecycleError("service_already_installed", "use upgrade to activate a different release")
            release = self._install_release(bundle)
            self._cache_bundle(bundle)
            self._install_runtime_assets(bundle)
            token_created = _ensure_token_without_reading(self.paths.token_path)
            config = existing or self._new_config(bundle.release_id, port)
            if existing and port != existing["port"]:
                raise DesktopLifecycleError("port_change_requires_repair", "use repair to change an installed port")
            _switch_current_link(self.paths.current_link, release)
            self._write_config(config)
            self._write_launch_agent(config)
            self.ledger.append(
                "installed", bundle.release_id,
                {
                    "artifactDigest": _digest_file(bundle.path),
                    "webBundleDigest": bundle.manifest["webBundle"]["digest"],
                    "authFileCreated": token_created,
                    "port": config["port"],
                },
            )
            if start:
                self._start_unlocked(config)
            return self._status_unlocked(config)

    def _port_document(self, config: dict[str, Any]) -> dict[str, Any]:
        if self.port_inspector is not None:
            return self.port_inspector(config["host"], config["port"])
        return inspect_port(config["host"], config["port"], health_probe=self.health_probe)

    def _wait_for_health(self, config: dict[str, Any], timeout: float = 20.0) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            health = self.health_probe(config["host"], config["port"], 1.0)
            if health and health.get("ok") is True and health.get("nodeId") == PACKAGE_ID:
                return health
            self.sleeper(0.2)
        raise DesktopLifecycleError(
            "health_verification_failed",
            "Hapa Wisdom Studio did not become healthy after launch",
            details={"port": config["port"]},
        )

    def _start_unlocked(self, config: dict[str, Any], *, event_type: str = "started") -> dict[str, Any]:
        release = self._release_path(config["releaseId"])
        if self.paths.current_link.resolve() != release.resolve():
            raise DesktopLifecycleError("current_release_drift", "current release link does not match configuration")
        self._write_launch_agent(config)
        launch_state = self.launchctl.status()
        port = self._port_document(config)
        if port["state"] == "occupied-by-another-service":
            raise DesktopLifecycleError(
                "port_conflict",
                "the configured Studio port is already used by another service; repair can choose an open port",
                details={"port": config["port"], "safeAction": "repair-with-open-port"},
            )
        if port["state"] == "wisdom-studio":
            if launch_state.get("running"):
                return port["studioHealth"] or {"ok": True, "nodeId": PACKAGE_ID}
            raise DesktopLifecycleError(
                "unmanaged_studio_conflict",
                "a Studio is already listening outside this managed LaunchAgent; it was not stopped or adopted",
                details={"port": config["port"]},
            )
        if launch_state.get("loaded"):
            self.launchctl.bootout()
        self.launchctl.bootstrap(self.paths.launch_agent_path)
        self.launchctl.kickstart()
        try:
            health = self._wait_for_health(config)
        except Exception:
            self.launchctl.bootout()
            raise
        self.ledger.append(event_type, config["releaseId"], {"port": config["port"], "healthy": True})
        return health

    def start(self) -> dict[str, Any]:
        with self._locked():
            config = self._load_config()
            assert config is not None
            self._start_unlocked(config)
            return self._status_unlocked(config)

    def _stop_unlocked(self, config: dict[str, Any], *, record: bool = True) -> None:
        state = self.launchctl.status()
        if state.get("loaded"):
            self.launchctl.bootout()
            deadline = time.monotonic() + 8.0
            while time.monotonic() < deadline:
                # launchd ownership, not whatever happens to answer on the old
                # port, is authoritative for whether our managed job stopped.
                if not self.launchctl.status().get("loaded"):
                    break
                self.sleeper(0.1)
            else:
                raise DesktopLifecycleError("service_stop_timeout", "managed Studio did not stop cleanly")
        if record:
            self.ledger.append("stopped", config["releaseId"], {"wasLoaded": bool(state.get("loaded"))})

    def stop(self) -> dict[str, Any]:
        with self._locked():
            config = self._load_config()
            assert config is not None
            self._stop_unlocked(config)
            return self._status_unlocked(config)

    def restart(self) -> dict[str, Any]:
        with self._locked():
            config = self._load_config()
            assert config is not None
            self._stop_unlocked(config, record=False)
            self._start_unlocked(config, event_type="restarted")
            return self._status_unlocked(config)

    def reload(self) -> dict[str, Any]:
        with self._locked():
            self._assert_launch_agent_managed_or_absent()
            config = self._load_config()
            assert config is not None
            self._release_path(config["releaseId"])
            bundle = self._bundle_for_release(config["releaseId"])
            if bundle is not None:
                self._install_runtime_assets(bundle)
            self._write_launch_agent(config)
            self._stop_unlocked(config, record=False)
            self._start_unlocked(config, event_type="reloaded")
            return self._status_unlocked(config)

    def _choose_open_port(self, start: int) -> int:
        for candidate in range(max(1024, start), min(65535, start + 200) + 1):
            document = (
                self.port_inspector(DEFAULT_HOST, candidate)
                if self.port_inspector is not None
                else inspect_port(DEFAULT_HOST, candidate, health_probe=self.health_probe)
            )
            if document["state"] == "available":
                return candidate
        raise DesktopLifecycleError("no_open_port", "no open loopback port was found in the repair range")

    def repair(self, *, choose_open_port: bool = False, start: bool = True) -> dict[str, Any]:
        with self._locked():
            self._assert_launch_agent_managed_or_absent()
            config = self._load_config()
            assert config is not None
            release = self._release_path(config["releaseId"])
            _switch_current_link(self.paths.current_link, release)
            auth_file_created = _ensure_token_without_reading(Path(config["tokenFile"]))
            bundle = self._bundle_for_release(config["releaseId"])
            if bundle is None:
                raise DesktopLifecycleError("package_cache_missing", "active release package cache is missing")
            self._install_runtime_assets(bundle)
            port_state = self._port_document(config)
            old_port: int | None = None
            if port_state["state"] == "occupied-by-another-service":
                if not choose_open_port:
                    raise DesktopLifecycleError(
                        "port_conflict",
                        "another service owns the configured port; choose open-port repair to move safely",
                        details={"port": config["port"], "safeAction": "repair-with-open-port"},
                    )
                old_port = config["port"]
                config = {**config, "port": self._choose_open_port(old_port + 1), "updatedAt": _utc_now()}
                self._write_config(config)
                self.ledger.append(
                    "port-reassigned", config["releaseId"],
                    {"fromPort": old_port, "toPort": config["port"], "reason": "occupied-by-another-service"},
                )
            self._write_launch_agent(config)
            if start:
                self._stop_unlocked(config, record=False)
                self._start_unlocked(config, event_type="repaired")
            else:
                self.ledger.append(
                    "repaired", config["releaseId"],
                    {
                        "started": False,
                        "authFileCreated": auth_file_created,
                        "portChanged": old_port is not None,
                    },
                )
            return self._status_unlocked(config)

    def _create_backup(self, config: dict[str, Any], reason: str) -> dict[str, Any] | None:
        database = Path(config["databasePath"])
        if not database.exists():
            return None
        if database.is_symlink() or not database.is_file():
            raise DesktopLifecycleError("database_path_unsafe", "Studio database must be a regular file")
        _private_directory(self.paths.backup_root)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        safe_reason = re.sub(r"[^a-z0-9-]+", "-", reason.lower()).strip("-") or "lifecycle"
        destination = self.paths.backup_root / f"{stamp}-{safe_reason}.sqlite3"
        temporary = destination.with_name(f".{destination.name}.{os.getpid()}.tmp")
        source_uri = "file:" + urllib.parse.quote(str(database)) + "?mode=ro"
        try:
            source = sqlite3.connect(source_uri, uri=True, timeout=30)
            target = sqlite3.connect(temporary, timeout=30)
            try:
                source.backup(target)
                integrity = target.execute("PRAGMA integrity_check").fetchone()
                if not integrity or integrity[0] != "ok":
                    raise DesktopLifecycleError("backup_integrity_failed", "lifecycle database backup failed integrity check")
            finally:
                target.close()
                source.close()
            os.chmod(temporary, 0o600)
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)
        backup = {
            "schemaVersion": BACKUP_SCHEMA,
            "file": destination.name,
            "databaseDigest": _digest_file(destination),
            "byteCount": destination.stat().st_size,
            "reason": safe_reason,
            "releaseId": config["releaseId"],
            "createdAt": _utc_now(),
            "automaticRestoreAllowed": False,
        }
        _atomic_json(destination.with_suffix(".json"), backup)
        self.ledger.append(
            "backup-created", config["releaseId"],
            {"file": destination.name, "databaseDigest": backup["databaseDigest"], "reason": safe_reason},
        )
        return backup

    def upgrade(
        self,
        artifact: str | Path,
        *,
        allow_unsigned_local: bool = False,
        start: bool = True,
    ) -> dict[str, Any]:
        try:
            bundle = verify_release_bundle(artifact, allow_unsigned_local=allow_unsigned_local)
        except DesktopPackageError as error:
            raise DesktopLifecycleError(error.code, str(error)) from error
        with self._locked():
            self._assert_launch_agent_managed_or_absent()
            config = self._load_config()
            assert config is not None
            old_release_id = config["releaseId"]
            old_release = self._release_path(old_release_id)
            new_release = self._install_release(bundle)
            self._cache_bundle(bundle)
            self._stop_unlocked(config, record=False)
            try:
                backup = self._create_backup(config, "before-upgrade")
            except Exception as error:
                if start:
                    self._start_unlocked(config)
                raise DesktopLifecycleError(
                    "upgrade_backup_failed",
                    "upgrade stopped before activation because a verified database backup could not be created",
                ) from error
            old_config = dict(config)
            try:
                self._install_runtime_assets(bundle)
                _switch_current_link(self.paths.current_link, new_release)
                config = {**config, "releaseId": bundle.release_id, "updatedAt": _utc_now()}
                self._write_config(config)
                self._write_launch_agent(config)
                if start:
                    self._start_unlocked(config, event_type="upgrade-activated")
                else:
                    self.ledger.append(
                        "upgrade-activated", bundle.release_id,
                        {"previousReleaseId": old_release_id, "started": False},
                    )
            except Exception as error:
                _switch_current_link(self.paths.current_link, old_release)
                self._write_config(old_config)
                old_bundle = self._bundle_for_release(old_release_id)
                if old_bundle:
                    self._install_runtime_assets(old_bundle)
                self._write_launch_agent(old_config)
                self.ledger.append(
                    "upgrade-reverted", old_release_id,
                    {"failedReleaseId": bundle.release_id, "databaseRestored": False},
                )
                if start:
                    self._start_unlocked(old_config)
                raise DesktopLifecycleError(
                    "upgrade_health_failed",
                    "new release failed health verification and the prior release was reactivated without restoring the database",
                    details={"activeReleaseId": old_release_id, "failedReleaseId": bundle.release_id},
                ) from error
            status = self._status_unlocked(config)
            status["lifecycleAction"] = {
                "kind": "upgrade", "previousReleaseId": old_release_id,
                "backup": backup, "databaseRestored": False,
            }
            return status

    def _previous_release_id(self, active: str) -> str:
        activated = [
            record["releaseId"]
            for record in self.ledger.read()
            if record["eventType"] in {"installed", "upgrade-activated", "rollback-activated"}
            and record["releaseId"] and record["releaseId"] != active
        ]
        for release_id in reversed(activated):
            try:
                self._release_path(release_id)
            except (DesktopLifecycleError, DesktopPackageError):
                continue
            return release_id
        raise DesktopLifecycleError("rollback_release_missing", "no earlier verified release is available")

    def rollback(self, release_id: str | None = None, *, start: bool = True) -> dict[str, Any]:
        with self._locked():
            self._assert_launch_agent_managed_or_absent()
            config = self._load_config()
            assert config is not None
            active_id = config["releaseId"]
            target_id = release_id or self._previous_release_id(active_id)
            if target_id == active_id:
                raise DesktopLifecycleError("rollback_same_release", "rollback target is already active")
            active_release = self._release_path(active_id)
            target_release = self._release_path(target_id)
            target_bundle = self._bundle_for_release(target_id)
            if target_bundle is None:
                raise DesktopLifecycleError("package_cache_missing", "rollback package cache is missing")
            self._stop_unlocked(config, record=False)
            try:
                backup = self._create_backup(config, "before-rollback")
            except Exception as error:
                if start:
                    self._start_unlocked(config)
                raise DesktopLifecycleError(
                    "rollback_backup_failed",
                    "rollback stopped before activation because a verified database backup could not be created",
                ) from error
            old_config = dict(config)
            try:
                self._install_runtime_assets(target_bundle)
                _switch_current_link(self.paths.current_link, target_release)
                config = {**config, "releaseId": target_id, "updatedAt": _utc_now()}
                self._write_config(config)
                self._write_launch_agent(config)
                if start:
                    self._start_unlocked(config, event_type="rollback-activated")
                else:
                    self.ledger.append(
                        "rollback-activated", target_id,
                        {"previousReleaseId": active_id, "started": False},
                    )
            except Exception as error:
                _switch_current_link(self.paths.current_link, active_release)
                self._write_config(old_config)
                active_bundle = self._bundle_for_release(active_id)
                if active_bundle:
                    self._install_runtime_assets(active_bundle)
                self._write_launch_agent(old_config)
                self.ledger.append(
                    "rollback-reverted", active_id,
                    {"failedReleaseId": target_id, "databaseRestored": False},
                )
                if start:
                    self._start_unlocked(old_config)
                raise DesktopLifecycleError(
                    "rollback_health_failed",
                    "rollback release failed health verification and the prior release was reactivated without restoring the database",
                    details={"activeReleaseId": active_id, "failedReleaseId": target_id},
                ) from error
            status = self._status_unlocked(config)
            status["lifecycleAction"] = {
                "kind": "rollback", "previousReleaseId": active_id,
                "backup": backup, "databaseRestored": False,
            }
            return status

    def _status_unlocked(self, config: dict[str, Any] | None) -> dict[str, Any]:
        launch_state = self.launchctl.status() if config else {"loaded": False, "running": False, "pid": None}
        port = self._port_document(config) if config else {"state": "not-configured", "studioHealth": None}
        integrity = {"verified": False, "errorCode": None}
        signature_state: str | None = None
        if config:
            try:
                manifest = verify_installed_release(self._release_path(config["releaseId"]))
                integrity = {"verified": True, "errorCode": None}
                signature_state = manifest["signature"]["state"]
            except (DesktopPackageError, DesktopLifecycleError) as error:
                integrity = {"verified": False, "errorCode": getattr(error, "code", "release_invalid")}
        history = self.ledger.read()
        token_private = False
        if self.paths.token_path.is_file() and not self.paths.token_path.is_symlink():
            token_private = (self.paths.token_path.stat().st_mode & 0o077) == 0
        healthy = bool(
            config and launch_state.get("running")
            and port["state"] == "wisdom-studio" and integrity["verified"]
        )
        return {
            "schemaVersion": SERVICE_STATUS_SCHEMA,
            "ok": True,
            "installed": config is not None,
            "state": "healthy" if healthy else ("stopped" if config and not launch_state.get("running") else "needs-attention"),
            "releaseId": config["releaseId"] if config else None,
            "service": {
                "loaded": bool(launch_state.get("loaded")),
                "running": bool(launch_state.get("running")),
                "pid": launch_state.get("pid"),
                "healthy": healthy,
                "url": f"http://{config['host']}:{config['port']}/" if config else None,
            },
            "port": {"number": config["port"] if config else None, "state": port["state"]},
            "runtimeSettings": {
                "storyboardTimeoutSeconds": config["storyboardTimeoutSeconds"] if config else 300,
                "storyboardTimeoutEnvironment": "HAPA_WISDOM_STUDIO_STORYBOARD_TIMEOUT_SECONDS",
                "credentialValue": False,
            },
            "releaseIntegrity": integrity,
            "packageSignatureState": signature_state,
            "credential": {
                "configured": self.paths.token_path.is_file(),
                "privatePermissions": token_private,
                "valueExposed": False,
                "presentInProcessArguments": False,
                "presentInLaunchAgent": False,
            },
            "paths": self.paths.public_document(),
            "dataPolicy": {
                "databaseBundled": False,
                "databaseReplacedByLifecycle": False,
                "automaticBackupRestore": False,
                "appendOnlyStoresPreserved": True,
            },
            "lastLifecycleEvent": history[-1] if history else None,
        }

    def status(self) -> dict[str, Any]:
        return self._status_unlocked(self._load_config(required=False))

    def paths_document(self) -> dict[str, Any]:
        return {
            "schemaVersion": "hapa.wisdom-studio.desktop-paths.v1",
            "paths": self.paths.public_document(),
            "credentialPathPublished": False,
        }
