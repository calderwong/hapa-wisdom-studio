from __future__ import annotations

import json
import os
import plistlib
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.desktop_lifecycle import (
    DesktopLifecycle,
    DesktopLifecycleError,
    LifecycleLedger,
    LifecyclePaths,
)
from hapa_wisdom_studio.desktop_package import build_release_bundle


ROOT = Path(__file__).resolve().parents[1]
SECRET = "existing-live-token-must-remain-byte-identical-0123456789"


class FakeLaunchCtl:
    def __init__(self) -> None:
        self.loaded = False
        self.running = False
        self.pid = None
        self.calls: list[str] = []

    def status(self):
        return {"loaded": self.loaded, "running": self.running, "pid": self.pid}

    def bootout(self):
        self.calls.append("bootout")
        self.loaded = False
        self.running = False
        self.pid = None

    def bootstrap(self, _path):
        self.calls.append("bootstrap")
        self.loaded = True

    def kickstart(self):
        self.calls.append("kickstart")
        self.loaded = True
        self.running = True
        self.pid = 43210


class DelayedBootoutLaunchCtl(FakeLaunchCtl):
    def __init__(self) -> None:
        super().__init__()
        self.loaded = True
        self.running = True
        self.pid = 43210
        self.remaining_loaded_polls = 2

    def bootout(self):
        self.calls.append("bootout")

    def status(self):
        self.calls.append("status")
        if "bootout" in self.calls and self.remaining_loaded_polls > 0:
            self.remaining_loaded_polls -= 1
        elif "bootout" in self.calls:
            self.loaded = False
            self.running = False
            self.pid = None
        return super().status()


class FakePortEnvironment:
    def __init__(self, launchctl: FakeLaunchCtl) -> None:
        self.launchctl = launchctl
        self.conflicts: set[int] = set()

    def inspect(self, _host: str, port: int):
        if port in self.conflicts:
            return {"state": "occupied-by-another-service", "studioHealth": None}
        if self.launchctl.running:
            return {
                "state": "wisdom-studio",
                "studioHealth": {"ok": True, "nodeId": "hapa-wisdom-studio", "version": "test"},
            }
        return {"state": "available", "studioHealth": None}

    def health(self, _host: str, port: int, _timeout: float):
        if self.launchctl.running and port not in self.conflicts:
            return {"ok": True, "nodeId": "hapa-wisdom-studio", "version": "test"}
        return None


class DesktopLifecycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.package_temp = tempfile.TemporaryDirectory()
        output = Path(cls.package_temp.name)
        cls.first = build_release_bundle(
            output / "first",
            source_root=ROOT,
            version="0.1.0-a",
            created_at="2026-07-13T00:00:00Z",
        )
        cls.second = build_release_bundle(
            output / "second",
            source_root=ROOT,
            version="0.1.0-b",
            created_at="2026-07-13T00:00:01Z",
        )

    @classmethod
    def tearDownClass(cls) -> None:
        cls.package_temp.cleanup()

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.paths = LifecyclePaths.defaults(self.temp.name)
        self.launchctl = FakeLaunchCtl()
        self.ports = FakePortEnvironment(self.launchctl)
        self.lifecycle = DesktopLifecycle(
            self.paths,
            launchctl=self.launchctl,
            python_executable=sys.executable,
            health_probe=self.ports.health,
            port_inspector=self.ports.inspect,
            sleeper=lambda _seconds: None,
        )

    def tearDown(self) -> None:
        self.temp.cleanup()

    def seed_live_token(self) -> None:
        self.paths.data_root.mkdir(parents=True, exist_ok=True)
        self.paths.token_path.write_text(SECRET + "\n", encoding="utf-8")
        os.chmod(self.paths.token_path, 0o600)

    def install_first(self, *, start: bool = False):
        return self.lifecycle.install(
            self.first["artifact"],
            allow_unsigned_local=True,
            start=start,
        )

    def seed_database(self) -> None:
        connection = sqlite3.connect(self.paths.database_path)
        try:
            connection.executescript(
                """
                CREATE TABLE preserved_history(sequence INTEGER PRIMARY KEY, value TEXT NOT NULL);
                CREATE TRIGGER preserved_history_no_update BEFORE UPDATE ON preserved_history
                BEGIN SELECT RAISE(ABORT, 'append only'); END;
                CREATE TRIGGER preserved_history_no_delete BEFORE DELETE ON preserved_history
                BEGIN SELECT RAISE(ABORT, 'append only'); END;
                INSERT INTO preserved_history(sequence,value) VALUES (1,'original');
                """
            )
            connection.commit()
        finally:
            connection.close()

    def read_preserved_rows(self):
        connection = sqlite3.connect(self.paths.database_path)
        try:
            return connection.execute(
                "SELECT sequence,value FROM preserved_history ORDER BY sequence"
            ).fetchall()
        finally:
            connection.close()

    def test_install_is_explicit_about_unsigned_artifact_and_never_rotates_live_token(self) -> None:
        self.seed_live_token()
        with self.assertRaises(DesktopLifecycleError) as caught:
            self.lifecycle.install(self.first["artifact"], start=False)
        self.assertEqual("bundle_signature_untrusted", caught.exception.code)

        status = self.install_first(start=False)
        self.assertEqual("stopped", status["state"])
        self.assertEqual(SECRET + "\n", self.paths.token_path.read_text(encoding="utf-8"))
        self.assertEqual(0o600, self.paths.token_path.stat().st_mode & 0o777)
        self.assertEqual(0o600, self.paths.config_path.stat().st_mode & 0o777)
        self.assertEqual(0o600, self.paths.launch_agent_path.stat().st_mode & 0o777)
        self.assertTrue((self.paths.current_link / "app" / "web" / "index.html").is_file())
        self.assertTrue(self.paths.applications_command_path.is_file())
        self.assertEqual("unsigned-local", status["packageSignatureState"])
        self.assertEqual(300, status["runtimeSettings"]["storyboardTimeoutSeconds"])
        config = json.loads(self.paths.config_path.read_text(encoding="utf-8"))
        self.assertEqual(300, config["storyboardTimeoutSeconds"])
        self.assertTrue(status["releaseIntegrity"]["verified"])
        self.assertTrue(status["credential"]["privatePermissions"])

        plist = plistlib.loads(self.paths.launch_agent_path.read_bytes())
        arguments = plist["ProgramArguments"]
        self.assertEqual(4, len(arguments))
        self.assertEqual("--config", arguments[2])
        self.assertEqual(str(self.paths.config_path), arguments[3])
        serialized = json.dumps(status) + self.paths.launch_agent_path.read_text(encoding="utf-8")
        self.assertNotIn(SECRET, serialized)
        self.assertNotIn("Authorization", serialized)
        self.assertNotIn("HAPA_WISDOM_STUDIO_TOKEN", serialized)
        self.assertNotIn("tokenFile", self.paths.launch_agent_path.read_text(encoding="utf-8"))
        self.assertNotIn("token", json.dumps(status["paths"]).lower())

    def test_start_stop_restart_reload_and_status_share_one_managed_service(self) -> None:
        self.install_first(start=False)
        started = self.lifecycle.start()
        self.assertEqual("healthy", started["state"])
        self.assertTrue(started["service"]["healthy"])
        self.assertEqual(["bootstrap", "kickstart"], self.launchctl.calls[-2:])

        stopped = self.lifecycle.stop()
        self.assertEqual("stopped", stopped["state"])
        self.assertFalse(stopped["service"]["running"])

        restarted = self.lifecycle.restart()
        self.assertEqual("healthy", restarted["state"])
        reloaded = self.lifecycle.reload()
        self.assertEqual("healthy", reloaded["state"])
        events = self.lifecycle.ledger.read()
        self.assertEqual(
            ["installed", "started", "stopped", "restarted", "reloaded"],
            [item["eventType"] for item in events],
        )

    def test_stop_waits_for_managed_launchagent_not_the_reused_port(self) -> None:
        self.install_first(start=False)
        delayed = DelayedBootoutLaunchCtl()
        self.lifecycle.launchctl = delayed
        # A listener can remain on or immediately reuse the port; launchd job
        # ownership is the safe stop signal.
        self.ports.launchctl = delayed
        stopped = self.lifecycle.stop()
        self.assertEqual("stopped", stopped["state"])
        self.assertFalse(stopped["service"]["loaded"])
        self.assertGreaterEqual(delayed.calls.count("status"), 3)

    def test_port_conflict_fails_without_killing_unknown_process_and_repair_can_move(self) -> None:
        self.install_first(start=False)
        self.ports.conflicts.add(8800)
        with self.assertRaises(DesktopLifecycleError) as caught:
            self.lifecycle.start()
        self.assertEqual("port_conflict", caught.exception.code)
        self.assertNotIn("bootout", self.launchctl.calls)

        repaired = self.lifecycle.repair(choose_open_port=True, start=True)
        self.assertEqual(8801, repaired["port"]["number"])
        self.assertEqual("healthy", repaired["state"])
        self.assertIn(8800, self.ports.conflicts)
        config = json.loads(self.paths.config_path.read_text(encoding="utf-8"))
        self.assertEqual(8801, config["port"])
        self.assertEqual("port-reassigned", self.lifecycle.ledger.read()[-2]["eventType"])

    def test_upgrade_and_rollback_preserve_database_and_create_verified_backups(self) -> None:
        self.seed_live_token()
        first_status = self.install_first(start=False)
        first_release = first_status["releaseId"]
        self.seed_database()
        before = self.read_preserved_rows()

        upgraded = self.lifecycle.upgrade(
            self.second["artifact"],
            allow_unsigned_local=True,
            start=False,
        )
        second_release = upgraded["releaseId"]
        self.assertNotEqual(first_release, second_release)
        self.assertEqual(300, upgraded["runtimeSettings"]["storyboardTimeoutSeconds"])
        self.assertEqual(before, self.read_preserved_rows())
        self.assertEqual(SECRET + "\n", self.paths.token_path.read_text(encoding="utf-8"))
        self.assertFalse(upgraded["lifecycleAction"]["databaseRestored"])
        self.assertIsNotNone(upgraded["lifecycleAction"]["backup"])

        rolled_back = self.lifecycle.rollback(start=False)
        self.assertEqual(first_release, rolled_back["releaseId"])
        self.assertEqual(300, rolled_back["runtimeSettings"]["storyboardTimeoutSeconds"])
        self.assertEqual(before, self.read_preserved_rows())
        self.assertFalse(rolled_back["lifecycleAction"]["databaseRestored"])
        self.assertEqual(2, len(list(self.paths.backup_root.glob("*.sqlite3"))))
        self.assertEqual(2, len(list(self.paths.backup_root.glob("*.json"))))
        for sidecar in self.paths.backup_root.glob("*.json"):
            document = json.loads(sidecar.read_text(encoding="utf-8"))
            self.assertFalse(document["automaticRestoreAllowed"])
            backup_file = self.paths.backup_root / document["file"]
            self.assertTrue(backup_file.is_file())
        self.assertEqual(first_release, self.paths.current_link.resolve().name)

    def test_failed_upgrade_health_reactivates_prior_release_without_database_restore(self) -> None:
        first_status = self.install_first(start=True)
        first_release = first_status["releaseId"]
        self.seed_database()
        second_release = self.second["manifest"]["releaseId"]
        original_wait = self.lifecycle._wait_for_health

        def conditional_health(config, timeout=20.0):
            if config["releaseId"] == second_release:
                raise DesktopLifecycleError("health_verification_failed", "synthetic release failure")
            return {"ok": True, "nodeId": "hapa-wisdom-studio", "version": "test"}

        self.lifecycle._wait_for_health = conditional_health
        try:
            with self.assertRaises(DesktopLifecycleError) as caught:
                self.lifecycle.upgrade(
                    self.second["artifact"],
                    allow_unsigned_local=True,
                    start=True,
                )
        finally:
            self.lifecycle._wait_for_health = original_wait
        self.assertEqual("upgrade_health_failed", caught.exception.code)
        config = json.loads(self.paths.config_path.read_text(encoding="utf-8"))
        self.assertEqual(first_release, config["releaseId"])
        self.assertEqual(first_release, self.paths.current_link.resolve().name)
        self.assertTrue(self.launchctl.running)
        self.assertEqual([(1, "original")], self.read_preserved_rows())
        reverted = self.lifecycle.ledger.read()[-2]
        self.assertEqual("upgrade-reverted", reverted["eventType"])
        self.assertFalse(reverted["details"]["databaseRestored"])

    def test_backup_failure_stops_activation_and_restarts_the_existing_release(self) -> None:
        first_status = self.install_first(start=True)
        self.paths.database_path.write_bytes(b"not a sqlite database")
        with self.assertRaises(DesktopLifecycleError) as caught:
            self.lifecycle.upgrade(
                self.second["artifact"],
                allow_unsigned_local=True,
                start=True,
            )
        self.assertEqual("upgrade_backup_failed", caught.exception.code)
        self.assertEqual(first_status["releaseId"], self.paths.current_link.resolve().name)
        self.assertTrue(self.launchctl.running)

    def test_unmanaged_launch_agent_is_not_overwritten(self) -> None:
        self.paths.launch_agent_path.parent.mkdir(parents=True, exist_ok=True)
        unrelated = {"Label": "someone.else", "ProgramArguments": ["/bin/false"]}
        self.paths.launch_agent_path.write_bytes(plistlib.dumps(unrelated))
        with self.assertRaises(DesktopLifecycleError) as caught:
            self.install_first(start=False)
        self.assertEqual("launch_agent_unmanaged", caught.exception.code)
        self.assertEqual(unrelated, plistlib.loads(self.paths.launch_agent_path.read_bytes()))

    def test_config_release_and_ledger_tamper_fail_closed(self) -> None:
        status = self.install_first(start=False)
        release_file = self.paths.current_link / "app" / "web" / "index.html"
        release_file.chmod(0o600)
        release_file.write_text("tampered", encoding="utf-8")
        drifted = self.lifecycle.status()
        self.assertFalse(drifted["releaseIntegrity"]["verified"])
        with self.assertRaises(Exception):
            self.lifecycle.start()

        # Restore by reinstalling in a new home, then prove hash-chain tamper detection.
        other = tempfile.TemporaryDirectory()
        try:
            paths = LifecyclePaths.defaults(other.name)
            fake = FakeLaunchCtl()
            ports = FakePortEnvironment(fake)
            lifecycle = DesktopLifecycle(
                paths,
                launchctl=fake,
                python_executable=sys.executable,
                health_probe=ports.health,
                port_inspector=ports.inspect,
                sleeper=lambda _seconds: None,
            )
            lifecycle.install(self.first["artifact"], allow_unsigned_local=True, start=False)
            lines = paths.lifecycle_log_path.read_text(encoding="utf-8").splitlines()
            record = json.loads(lines[0])
            record["details"]["port"] = 9999
            paths.lifecycle_log_path.write_text(json.dumps(record) + "\n", encoding="utf-8")
            with self.assertRaises(DesktopLifecycleError) as caught:
                LifecycleLedger(paths.lifecycle_log_path).read()
            self.assertEqual("lifecycle_ledger_tampered", caught.exception.code)
        finally:
            other.cleanup()


if __name__ == "__main__":
    unittest.main()
