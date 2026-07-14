from __future__ import annotations

import contextlib
import io
import unittest
from pathlib import Path

from hapa_wisdom_studio.desktop_cli import _friendly_paths, _friendly_status, _menu, parser


ROOT = Path(__file__).resolve().parents[1]


class FakeMenuLifecycle:
    def status(self):
        return {
            "installed": True,
            "state": "stopped",
            "releaseId": "0.1.0-example",
            "service": {"url": "http://127.0.0.1:8800/", "healthy": False},
            "port": {"state": "available"},
        }


class DesktopControlCLITests(unittest.TestCase):
    def test_all_nontechnical_lifecycle_paths_are_first_class_commands(self) -> None:
        expected = {
            "start", "stop", "restart", "status", "reload", "repair",
            "upgrade", "rollback", "install", "open", "menu", "paths", "build",
        }
        for command in expected:
            arguments = [command]
            if command in {"install", "upgrade"}:
                arguments.append("release.hwsbundle")
            parsed = parser().parse_args(arguments)
            self.assertEqual(command, parsed.command)

    def test_friendly_status_paths_and_menu_do_not_publish_a_credential_location(self) -> None:
        status = _friendly_status(FakeMenuLifecycle().status())
        self.assertIn("installed but stopped", status)
        paths = _friendly_paths(
            {
                "paths": {
                    "data": "/home/data",
                    "database": "/home/data/studio.sqlite3",
                    "backups": "/home/data/backups",
                    "logs": "/home/logs",
                    "releases": "/home/releases",
                    "desktopControl": "/home/Applications/Hapa Wisdom Studio.command",
                }
            }
        )
        self.assertNotIn("token", paths.lower())
        answers = iter(["5", "9"])
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = _menu(FakeMenuLifecycle(), input_fn=lambda _prompt: next(answers))
        self.assertEqual(0, result)
        rendered = output.getvalue()
        for label in ("Start", "Stop", "Restart", "Status", "Reload", "Repair", "Roll back"):
            self.assertIn(label, rendered)

    def test_console_entry_and_managed_desktop_control_are_packaged(self) -> None:
        project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        command = (ROOT / "desktop_assets" / "Hapa Wisdom Studio.command").read_text(
            encoding="utf-8"
        )
        self.assertIn('hapa-wisdom-desktop = "hapa_wisdom_studio.desktop_cli:main"', project)
        self.assertIn("Managed by Hapa Wisdom Studio desktop lifecycle", command)
        self.assertNotIn("TOKEN", command)
        self.assertNotIn("Authorization", command)


if __name__ == "__main__":
    unittest.main()
