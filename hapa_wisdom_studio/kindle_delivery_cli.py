"""JSON CLI for a local Kindle outbox; it never sends mail or starts workers."""
from __future__ import annotations

import argparse
import json
import sqlite3
import tempfile
from pathlib import Path

from .db import Database, default_db_path
from .story_foundry import FoundryError
from .kindle_delivery import KindleDelivery


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=str(default_db_path()))
    parser.add_argument("--dry-run", action="store_true")
    subs = parser.add_subparsers(dest="operation", required=True)
    for name in ["status", "config", "enqueue", "discover", "claim", "result", "import-sent", "requeue", "reconcile", "payload", "replay"]:
        op = subs.add_parser(name)
        op.add_argument("--project", required=True)
        if name not in {"status", "payload", "replay"}:
            op.add_argument("--file", required=True)
        if name == "payload":
            op.add_argument("--delivery", required=True)
            op.add_argument("--offset", type=int)
    args = parser.parse_args(argv)
    try:
        with tempfile.TemporaryDirectory(prefix="wisdom-delivery-dry-") as folder:
            path = Path(args.db).expanduser().resolve()
            if not path.is_file():
                raise FoundryError("Use an existing Studio database and project")
            if args.dry_run:
                target = Path(folder) / "studio.sqlite3"
                with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as source, sqlite3.connect(target) as dest:
                    source.backup(dest)
                path = target
            with Database(path) as db:
                store = KindleDelivery(db)
                if args.operation == "status":
                    result = store.status(args.project)
                elif args.operation == "replay":
                    result = store.replay(args.project)
                elif args.operation == "payload":
                    result = store.payload(args.project, args.delivery, args.offset)
                else:
                    raw = Path(args.file).read_bytes()
                    if len(raw) > 32000:
                        raise FoundryError("Delivery command is too large")
                    result = store.mutate(args.project, args.operation, json.loads(raw))
                result["dryRun"] = args.dry_run
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 0 if result.get("ok", True) else 1
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as error:
        print(json.dumps(error.document() if isinstance(error, FoundryError) else {"ok": False, "error": str(error)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
