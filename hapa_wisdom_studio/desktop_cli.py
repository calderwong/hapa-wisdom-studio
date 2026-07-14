from __future__ import annotations

import argparse
import json
import os
import sys
import webbrowser
from pathlib import Path
from typing import Any, Callable

from .desktop_lifecycle import (
    DEFAULT_PORT,
    DesktopLifecycle,
    DesktopLifecycleError,
    LifecyclePaths,
)
from .desktop_package import DesktopPackageError, build_release_bundle, verify_release_bundle


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        prog="hapa-wisdom-desktop",
        description="Install and control Hapa Wisdom Studio as a private Mac desktop service.",
    )
    root.add_argument("--json", action="store_true", help="Return a machine-readable result")
    commands = root.add_subparsers(dest="command", required=True)

    build = commands.add_parser("build", help="Build the single installable Studio release")
    build.add_argument("output_directory", nargs="?", default="dist")

    install = commands.add_parser("install", help="Install the Studio on this Mac")
    install.add_argument("artifact")
    install.add_argument("--port", type=int, default=DEFAULT_PORT)
    install.add_argument("--allow-unsigned-local", action="store_true")
    install.add_argument("--no-start", action="store_true")

    upgrade = commands.add_parser("upgrade", help="Upgrade safely and keep the prior release")
    upgrade.add_argument("artifact")
    upgrade.add_argument("--allow-unsigned-local", action="store_true")
    upgrade.add_argument("--no-start", action="store_true")

    rollback = commands.add_parser("rollback", help="Return to an earlier verified release")
    rollback.add_argument("--release")
    rollback.add_argument("--no-start", action="store_true")

    for name, help_text in (
        ("start", "Start the Studio"),
        ("stop", "Stop the Studio safely"),
        ("restart", "Restart the Studio"),
        ("status", "Show whether the Studio is healthy"),
        ("reload", "Reload the installed release and service settings"),
        ("paths", "Show where Studio data, backups, logs, and releases live"),
        ("open", "Open the Studio in your browser"),
        ("menu", "Open the friendly Studio control menu"),
    ):
        commands.add_parser(name, help=help_text)

    repair = commands.add_parser("repair", help="Verify and repair the local installation")
    repair.add_argument(
        "--choose-open-port",
        action="store_true",
        help="Move to the next open loopback port if another app owns this one",
    )
    repair.add_argument("--no-start", action="store_true")

    verify = commands.add_parser("verify-package", help="Verify a release before installing it")
    verify.add_argument("artifact")
    verify.add_argument("--allow-unsigned-local", action="store_true")
    return root


def _paths() -> LifecyclePaths:
    home = os.environ.get("HAPA_WISDOM_STUDIO_LIFECYCLE_HOME")
    return LifecyclePaths.defaults(home)


def _friendly_status(document: dict[str, Any]) -> str:
    if not document.get("installed"):
        return "Hapa Wisdom Studio is not installed yet."
    state = document.get("state", "needs-attention")
    url = document.get("service", {}).get("url") or "the configured local address"
    release = document.get("releaseId") or "unknown release"
    if state == "healthy":
        lead = f"Hapa Wisdom Studio is running and healthy at {url}"
    elif state == "stopped":
        lead = "Hapa Wisdom Studio is installed but stopped."
    else:
        port_state = document.get("port", {}).get("state")
        lead = f"Hapa Wisdom Studio needs attention (port: {port_state})."
    return f"{lead}\nActive release: {release}"


def _friendly_paths(document: dict[str, Any]) -> str:
    paths = document["paths"]
    return "\n".join(
        [
            "Hapa Wisdom Studio keeps your local material here:",
            f"  Data: {paths['data']}",
            f"  Database: {paths['database']}",
            f"  Backups: {paths['backups']}",
            f"  Logs: {paths['logs']}",
            f"  Installed releases: {paths['releases']}",
            f"  Desktop control: {paths['desktopControl']}",
        ]
    )


def _friendly_result(command: str, document: dict[str, Any]) -> str:
    if command in {"status", "start", "stop", "restart", "reload", "repair", "install", "upgrade", "rollback"}:
        return _friendly_status(document)
    if command == "paths":
        return _friendly_paths(document)
    if command == "build":
        return (
            "Release built and verified.\n"
            f"Artifact: {document['artifact']}\n"
            f"Release: {document['manifest']['releaseId']}\n"
            "Signing: unsigned local artifact (code signing and notarization still require release authority)."
        )
    if command == "verify-package":
        return (
            f"Release package is internally consistent: {document['releaseId']}\n"
            f"Web bundle: {document['webBundleDigest']}\n"
            f"Signing: {document['signatureState']}"
        )
    if command == "open":
        return f"Opened {document['url']}"
    return json.dumps(document, ensure_ascii=False, indent=2)


def _execute(command: str, args: argparse.Namespace, lifecycle: DesktopLifecycle) -> dict[str, Any]:
    if command == "install":
        return lifecycle.install(
            args.artifact,
            port=args.port,
            allow_unsigned_local=args.allow_unsigned_local,
            start=not args.no_start,
        )
    if command == "upgrade":
        return lifecycle.upgrade(
            args.artifact,
            allow_unsigned_local=args.allow_unsigned_local,
            start=not args.no_start,
        )
    if command == "rollback":
        return lifecycle.rollback(args.release, start=not args.no_start)
    if command == "repair":
        return lifecycle.repair(
            choose_open_port=args.choose_open_port,
            start=not args.no_start,
        )
    if command in {"start", "stop", "restart", "status", "reload"}:
        return getattr(lifecycle, command)()
    if command == "paths":
        return lifecycle.paths_document()
    if command == "open":
        status = lifecycle.status()
        url = status.get("service", {}).get("url")
        if not url:
            raise DesktopLifecycleError("service_not_installed", "Hapa Wisdom Studio is not installed")
        if not status.get("service", {}).get("healthy"):
            lifecycle.start()
        webbrowser.open(url, new=1, autoraise=True)
        return {"ok": True, "url": url, "credentialInUrl": False}
    raise DesktopLifecycleError("desktop_command_unknown", "desktop command is unsupported")


def _menu(lifecycle: DesktopLifecycle, input_fn: Callable[[str], str] = input) -> int:
    actions = {
        "1": ("Open Studio", "open"),
        "2": ("Start", "start"),
        "3": ("Stop", "stop"),
        "4": ("Restart", "restart"),
        "5": ("Status", "status"),
        "6": ("Reload", "reload"),
        "7": ("Repair", "repair"),
        "8": ("Roll back", "rollback"),
        "9": ("Quit", "quit"),
    }
    while True:
        print("\nHapa Wisdom Studio\n")
        for key, (label, _) in actions.items():
            print(f"  {key}. {label}")
        choice = input_fn("\nChoose an action: ").strip()
        if choice not in actions:
            print("Please choose a number from 1 through 9.")
            continue
        command = actions[choice][1]
        if command == "quit":
            return 0
        try:
            if command == "repair":
                result = lifecycle.repair(choose_open_port=True)
            elif command == "rollback":
                result = lifecycle.rollback()
            else:
                result = _execute(command, argparse.Namespace(), lifecycle)
            print("\n" + _friendly_result(command, result))
        except (DesktopLifecycleError, DesktopPackageError) as error:
            print(f"\nCould not complete that action: {error}")


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        if args.command == "build":
            result = build_release_bundle(args.output_directory)
        elif args.command == "verify-package":
            bundle = verify_release_bundle(
                args.artifact,
                allow_unsigned_local=args.allow_unsigned_local,
            )
            result = {
                "ok": True,
                "releaseId": bundle.release_id,
                "signatureState": bundle.manifest["signature"]["state"],
                "webBundleDigest": bundle.manifest["webBundle"]["digest"],
            }
        else:
            lifecycle = DesktopLifecycle(_paths())
            if args.command == "menu":
                return _menu(lifecycle)
            result = _execute(args.command, args, lifecycle)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(_friendly_result(args.command, result))
        return 0
    except (DesktopLifecycleError, DesktopPackageError) as error:
        if args.json:
            document = error.document() if isinstance(error, DesktopLifecycleError) else {
                "ok": False,
                "code": error.code,
                "error": str(error),
            }
            print(json.dumps(document, ensure_ascii=False, indent=2))
        else:
            print(f"Could not complete {args.command}: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
