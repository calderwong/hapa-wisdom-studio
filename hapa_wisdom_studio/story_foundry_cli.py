"""Story Foundry JSON CLI. Import is authored custody, never a worker launch."""
from __future__ import annotations

import argparse
import json
import sqlite3
import tempfile
from pathlib import Path

from .db import Database, default_db_path
from .story_foundry import StoryFoundry, FoundryError, command, text_digest
from .story_foundry_epub import export_epub
from .story_continuity import StoryContinuity, JsonlExport
from .story_continuity_surfaces import get_continuity, post_continuity


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=str(default_db_path()))
    parser.add_argument("--dry-run", action="store_true")
    subs = parser.add_subparsers(dest="operation", required=True)
    for name in ["import", "append", "list", "show", "replay", "export", "epub", "resume", "completion-template", "complete", "continuity", "continuity-show", "continuity-state", "continuity-export", "continuity-review-template", "continuity-validate", "continuity-writing-packet", "continuity-writing-commit", "continuity-writing-delivery", "continuity-delivery-status"]:
        op = subs.add_parser(name)
        op.add_argument("--project", required=True)
        if name in {"import", "append", "complete", "continuity-validate", "continuity-writing-commit", "continuity-writing-delivery"}:
            op.add_argument("--file", required=True)
        if name == "import":
            op.add_argument("--actor-label", required=True)
        if name in {"show", "continuity-show"}:
            op.add_argument("--record", required=True)
        if name.startswith("continuity"):
            for flag in ("edition", "as-of-sequence", "book", "chapter", "scene", "character", "cut", "sequence", "format", "chapter-id", "record-ids", "branch-id", "transaction-id", "outbox-id", "verify-destination"):
                op.add_argument("--" + flag)
        if name == "epub":
            op.add_argument("--output", required=True, help="New EPUB path; existing files are never overwritten")
    args = parser.parse_args(argv)
    try:
        with tempfile.TemporaryDirectory(prefix="wisdom-foundry-dry-") as folder:
            db_path = Path(args.db).expanduser().resolve()
            if not db_path.is_file():
                raise FoundryError("Use an existing Studio database and project")
            if args.dry_run:
                target = Path(folder) / "studio.sqlite3"
                with sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True) as source, sqlite3.connect(target) as dest:
                    source.backup(dest)
                db_path = target
            with Database(db_path) as db:
                store = StoryFoundry(db)
                if args.operation.startswith("continuity"):
                    if args.operation in {"continuity-writing-commit", "continuity-writing-delivery"}:
                        if args.dry_run:
                            raise FoundryError("Dry-run delivery is refused: use an isolated configured test fixture; no destination writes were attempted")
                        result = post_continuity(db, args.project, [args.operation.removeprefix("continuity-")], {}, json.loads(Path(args.file).read_text()))
                    elif args.operation == "continuity-validate":
                        packet = json.loads(Path(args.file).read_text())
                        result = StoryContinuity(db).validate(args.project, packet if isinstance(packet, list) else packet["records"])
                    else:
                        query = {target: [getattr(args, source)] for source, target in [("edition", "editionId"), ("as_of_sequence", "asOfSequence"), ("book", "book"), ("chapter", "chapter"), ("scene", "scene"), ("character", "characterId"), ("cut", "cut"), ("sequence", "sequence"), ("format", "format"), ("chapter_id", "chapterId"), ("record_ids", "recordIds"), ("branch_id", "branchId"), ("transaction_id", "transactionId"), ("outbox_id", "outboxId"), ("verify_destination", "verifyDestination")] if getattr(args, source) is not None}
                        route = [] if args.operation == "continuity" else ["records", args.record] if args.operation == "continuity-show" else ["writing-delivery"] if args.operation == "continuity-delivery-status" else [args.operation.removeprefix("continuity-")]
                        result = get_continuity(db, args.project, route, query)
                        if isinstance(result, JsonlExport):
                            print(result.content.decode("utf-8"), end="")
                            return 0
                elif args.operation == "import":
                    raw = Path(args.file).read_bytes().decode("utf-8")
                    package = json.loads(raw)
                    request = command("package-imported", "package-" + package["packageId"],
                                      {"package": package, "sourceDigest": text_digest(raw), "actorLabel": args.actor_label})
                    result = store.append(args.project, [request])
                elif args.operation == "completion-template":
                    result = store.completion_template(args.project)
                elif args.operation == "complete":
                    result = store.complete(args.project, json.loads(Path(args.file).read_text()))
                elif args.operation == "append":
                    packet = json.loads(Path(args.file).read_text())
                    result = store.append(args.project, packet if isinstance(packet, list) else [packet])
                elif args.operation == "show":
                    result = store.detail(args.project, args.record)
                elif args.operation == "replay":
                    result = store.replay(args.project)
                elif args.operation == "resume":
                    audit = store.replay(args.project)
                    if not audit["ok"]:
                        raise FoundryError("Lineage verification failed; inspect replay before continuing", "foundry_integrity_failed", 409)
                    projection = store.projection(args.project)
                    result = {"ok": True, "pipeline": projection["pipeline"], "counts": projection["counts"],
                              "lastCheckpoint": projection["checkpoints"][-1] if projection["checkpoints"] else None,
                              "tail": projection["tail"], "instruction": "Read the latest record revisions and human answers; continue the next chapter in order. No worker was started."}
                elif args.operation == "export":
                    result = {"schemaVersion": "hapa.story-foundry-export.v1", "projection": store.projection(args.project, full=True),
                              "events": store.events(args.project), "integrity": store.replay(args.project)}
                elif args.operation == "epub":
                    book = export_epub(db, args.project)
                    output = Path(args.output).expanduser().resolve()
                    if output.exists():
                        raise FoundryError("Choose a new EPUB output path; the existing file was preserved.", "foundry_epub_output_exists", 409)
                    if not args.dry_run:
                        # Exclusive creation protects operator-owned files and the DB.
                        with output.open("xb") as handle:
                            handle.write(book.content)
                    result = {"ok": True, "format": "EPUB 3", "output": str(output),
                              "chapterCount": book.chapter_count, "snapshotDigest": book.snapshot_digest,
                              "byteCount": len(book.content), "written": not args.dry_run}
                else:
                    result = store.projection(args.project)
                result["dryRun"] = args.dry_run
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 0 if result.get("ok", True) else 1
    except (ValueError, KeyError, OSError, sqlite3.Error) as error:
        print(json.dumps(error.document() if isinstance(error, FoundryError) else {"ok": False, "error": str(error)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
