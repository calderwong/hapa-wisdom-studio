"""JSON CLI for the same CritiqueJournal writer used by the Studio UI/API.

All imports are explicit finalized external assessments, never simulated human
decisions. --dry-run uses a consistent SQLite backup, so the owner DB is untouched.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import tempfile
from pathlib import Path
from typing import Any

from .critique_journal import CritiqueJournal, CritiqueJournalError, command, digest, text_digest, public_material
from .db import Database, default_db_path


def event_id(project_id: str, key: str) -> str:
    return "critique-" + digest({"project": project_id, "key": key})[:32]


def pin_requests(cards: list[dict[str, Any]], content: str, revision: str, source: str) -> list[dict[str, Any]]:
    catalog_hash, manuscript_hash = digest(cards), text_digest(content)
    return [command("catalog-pinned", "catalog-" + catalog_hash,
                    {"cards": cards, "catalogDigest": catalog_hash, "sourceLabel": "Wisdom Studio source Card revisions"}),
            command("manuscript-pinned", "manuscript-" + manuscript_hash,
                    {"revisionLabel": revision, "sourceLabel": source, "content": content, "sha256": manuscript_hash})]


def normalize_record(record: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Lossless adapters over the finalized editorial wrappers. Reject unknowns."""
    outputs = record.get("outputs", record.get("required_artifacts", record.get("artifacts", record.get("required_outputs"))))
    if outputs is None and all(k in record for k in ['diagnosis','priority_score','one_bounded_action','preserve','success_test']):
        outputs = {"Diagnosis": record['diagnosis'], "priority score": record['priority_score'],
                   "one recommended action": record['one_bounded_action'], "preserve note": record['preserve'],
                   "success test": record['success_test']}
    vector = record.get("framework", record.get("framework_run_record", record.get("run_record")))
    if vector is None:
        vector = {k: v for k, v in record.items() if k not in {
            "required_artifacts", "outputs", "exact_card_contract", "source_output_contract", "source_definition"}}
    if not isinstance(outputs, dict) or not isinstance(vector, dict):
        raise CritiqueJournalError("Unknown assessment wrapper: explicit five outputs and vector required")
    vector = {**vector, **{k: v for k, v in record.items() if k in {
        "strengths", "gaps", "conflicts", "uncertainty", "post_change_reassessment", "dependency_review",
        "applicability_rationale", "dependency_readiness", "assessment_status"} and k not in vector}}
    return outputs, vector


def prepare_import(store: CritiqueJournal, project_id: str, path: Path, run_id: str,
                   actor_label: str, expected_family: str | None = None) -> list[dict[str, Any]]:
    raw = path.read_bytes()
    wrapper = json.loads(raw)
    public_material(wrapper)
    records = wrapper.get("records", wrapper.get("cards", wrapper.get("assessments")))
    if not isinstance(records, list) or not records:
        raise CritiqueJournalError("Finalized assessment file has no records")
    family = wrapper.get("family", wrapper.get("deck_code"))
    if expected_family and expected_family != family:
        raise CritiqueJournalError("Finalized assessment family mismatch")
    events = store.events(project_id)
    catalog = next((e for e in reversed(events) if e["kind"] == "catalog-pinned"), None)
    if catalog is None:
        raise CritiqueJournalError("Pin the source catalog first")
    cards = {c["cardId"]: c for c in catalog["data"]["cards"]}
    baseline = wrapper.get("manuscript", wrapper.get("baseline", wrapper.get("manuscript_binding", {})))
    manuscript_hash = baseline.get("sha256", baseline.get("manuscript_sha256", wrapper.get("manuscript_sha256")))
    manuscript = next((e for e in events if e["kind"] == "manuscript-pinned" and e["data"]["sha256"] == manuscript_hash), None)
    if manuscript is None:
        raise CritiqueJournalError("Critique must bind an existing exact manuscript snapshot")
    supplied_ids = [r.get("card_id", r.get("cardId")) for r in records]
    expected_ids = {c for c in cards if family and c.startswith(family + "-")}
    if len(supplied_ids) != len(set(supplied_ids)) or set(supplied_ids) != expected_ids:
        raise CritiqueJournalError(f"Finalized {family} coverage must be exact: expected {len(expected_ids)}, supplied {len(supplied_ids)}")
    metadata = {k: v for k, v in wrapper.items() if k not in {"records", "cards", "assessments"}}
    # Keep exact public findings and file custody without surfacing coordination
    # labels or work-assignment notes as product authorship or literary evidence.
    receipt_metadata = {
        "family": family,
        "sourceWrapperDigest": digest(metadata),
        "sourceSchema": wrapper.get("wrapper_schema_version", wrapper.get("schema_version", wrapper.get("schema"))),
        "assessmentPhase": "initial-baseline",
        "manuscriptSha256": manuscript_hash,
        "provenance": "Assistant-authored critique/imported assessment; no runtime-verified provider or council invocation",
    }
    pins=[e for e in events if e['kind']=='manuscript-pinned']
    independent=manuscript['eventId']!=pins[0]['eventId']
    packet=None;report=None
    if independent:
        file_hash=hashlib.sha256(raw).hexdigest()
        packet=command('source-document-pinned','critique-packet-'+file_hash,{'manuscriptEventId':manuscript['eventId'],
            'manuscriptSha256':manuscript_hash,'documentRole':'critique-packet','sourceLabel':path.name+' · complete source packet; reported literary assessment, not human acceptance',
            'content':raw.decode('utf-8'),'sha256':file_hash})
        receipt_metadata={**receipt_metadata,'assessmentPhase':'independent-new-candidate','packetEventId':event_id(project_id,packet['idempotencyKey'])}
        report_path=path.with_suffix('.md')
        if report_path.exists():
            report_raw=report_path.read_bytes();report_hash=hashlib.sha256(report_raw).hexdigest()
            report=command('source-document-pinned','critique-report-'+report_hash,{'manuscriptEventId':manuscript['eventId'],
                'manuscriptSha256':manuscript_hash,'documentRole':'critique-report','sourceLabel':report_path.name+' · complete original public critique report',
                'content':report_raw.decode('utf-8'),'sha256':report_hash})
            receipt_metadata.update(reportEventId=event_id(project_id,report['idempotencyKey']),reportSha256=report_hash)
    requests = []
    for record in records:
        card_id = record.get("card_id", record.get("cardId"))
        card = cards[card_id]
        revision = record.get("card_revision")
        revision_id = record.get("card_revision_id", revision.get("revisionId") if isinstance(revision, dict) else None)
        if revision_id != card["revision"]["revisionId"]:
            raise CritiqueJournalError(f"{card_id}: external assessment revision mismatch")
        if isinstance(revision, dict) and revision != card["revision"]:
            raise CritiqueJournalError(f"{card_id}: source revision snapshot mismatch")
        for key, expected in {
            'card_revision_number': card['revision']['number'],
            'manuscript_sha256': manuscript_hash,
            'output_contract_digest': card['outputContract']['contractDigest'],
            'source_digest': card['provenance']['sourceDigest'],
            'source_definition_digest': card['provenance']['sourceDigest'],
            'source_catalog_row_digest': card['provenance'].get('catalogRowDigest'),
            'source_catalog_row_sha256': card['provenance'].get('catalogRowDigest'),
        }.items():
            if key in record and record[key] != expected:
                raise CritiqueJournalError(f'{card_id}: {key} mismatch')
        external_contract = record.get("source_output_contract", record.get("exact_card_contract", record.get("unmodified_output_contract", record.get("output_contract"))))
        if external_contract != card["outputContract"]:
            raise CritiqueJournalError(f"{card_id}: exact output contract mismatch")
        outputs, vector = normalize_record(record)
        record_metadata={**receipt_metadata}
        if independent:
            comparison=record.get('comparison',{})
            reference=record.get('prior_reference',comparison.get('prior_assessment',record.get('reassessment_linkage',{}).get('prior_r0005_review',record.get('post_change_reassessment',{}).get('historical_prior_reference',{}))))
            prior_file=reference.get('file_sha256',reference.get('sha256',comparison.get('prior_review_sha256')))
            prior_digest=reference.get('record_sha256',comparison.get('prior_record_digest',comparison.get('prior_record_sha256')))
            prior_hash=reference.get('prior_manuscript_sha256',reference.get('manuscript_sha256',comparison.get('prior_manuscript_sha256',wrapper.get('prior_manuscript_sha256'))))
            if prior_file or prior_digest:
                prior=[e for e in events if e['kind'] in {'assessment-imported','assessment-corrected','reassessment-imported'} and e['data']['cardId']==card_id
                    and (not prior_file or e['data']['source']['sha256']==prior_file) and (not prior_digest or e['data']['source']['recordDigest']==prior_digest)
                    and (not prior_hash or e['data']['manuscriptSha256']==prior_hash)]
                if len(prior)!=1:raise CritiqueJournalError(f'{card_id}: prior-review reference does not resolve to one exact stored judgment')
                record_metadata['priorReviewEventIds']=[prior[0]['eventId']]
        record_hash = digest(record)
        key = "assessment-" + digest({"file": hashlib.sha256(raw).hexdigest(), "record": record_hash, "run": run_id})
        data = {"cardId": card_id, "cardRevisionId": card["revision"]["revisionId"],
                "cardSourceDigest": card["provenance"]["sourceDigest"], "cardSnapshotDigest": digest(card),
                "outputContractDigest": card["outputContract"]["contractDigest"], "catalogEventId": catalog["eventId"],
                "manuscriptEventId": manuscript["eventId"], "manuscriptSha256": manuscript_hash,
                "assessmentId": "assessment-" + record_hash[:32], "runId": run_id,
                "reportedActor": {"label": actor_label, "type": "external-assessment", "verification": "reported-not-runtime-verified"},
                "source": {"name": path.name, "sha256": hashlib.sha256(raw).hexdigest(),
                           "recordDigest": record_hash, "wrapper": record_metadata},
                "outputs": outputs, "vector": vector, "publicRecord": record,
                "supersedesEventId": None, "responseEventIds": [], "revisionEventId": None}
        requests.append(command("assessment-imported", key, data))
    return ([packet] if packet else [])+([report] if report else [])+requests


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=str(default_db_path()))
    parser.add_argument("--dry-run", action="store_true")
    subs = parser.add_subparsers(dest="operation", required=True)
    pin = subs.add_parser("pin")
    pin.add_argument("--project", required=True)
    pin.add_argument("--cards", required=True)
    pin.add_argument("--manuscript", required=True)
    pin.add_argument("--revision", required=True)
    pin.add_argument("--expected-sha256", required=True)
    imp = subs.add_parser("import")
    imp.add_argument("--project", required=True)
    imp.add_argument("--file", required=True)
    imp.add_argument("--family", required=True)
    imp.add_argument("--run", required=True)
    imp.add_argument("--actor-label", required=True)
    imp.add_argument("--finalized", action="store_true", required=True)
    append = subs.add_parser("append")
    append.add_argument("--project", required=True)
    append.add_argument("--packet", required=True)
    for operation in ["list", "show", "replay"]:
        op = subs.add_parser(operation)
        op.add_argument("--project", required=True)
        if operation == "show":
            op.add_argument("--card", required=True)
    args = parser.parse_args(argv)
    try:
        with tempfile.TemporaryDirectory(prefix="wisdom-critique-dry-") as folder:
            db_path = Path(args.db).expanduser().resolve()
            if args.dry_run:
                target = Path(folder) / "fixture.sqlite3"
                with sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True) as source, sqlite3.connect(target) as dest:
                    source.backup(dest)
                db_path = target
            with Database(db_path) as db:
                store = CritiqueJournal(db)
                if args.operation == "pin":
                    content = Path(args.manuscript).read_bytes().decode("utf-8")
                    if text_digest(content) != args.expected_sha256:
                        raise CritiqueJournalError("Baseline hash differs from authorized snapshot")
                    result = store.append_batch(args.project, pin_requests(json.loads(Path(args.cards).read_text()), content, args.revision, Path(args.manuscript).name))
                elif args.operation == "import":
                    requests = prepare_import(store, args.project, Path(args.file), args.run, args.actor_label, args.family)
                    result = store.append_batch(args.project, requests)
                elif args.operation == "append":
                    packet = json.loads(Path(args.packet).read_text())
                    result = store.append_batch(args.project, packet if isinstance(packet, list) else [packet])
                elif args.operation == "list":
                    result = store.projection(args.project)
                elif args.operation == "show":
                    result = store.card_detail(args.project, args.card)
                else:
                    result = store.replay(args.project)
                result["dryRun"] = args.dry_run
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 0 if result.get("ok", True) else 1
    except (ValueError, KeyError, OSError, sqlite3.Error) as error:
        print(json.dumps(error.document() if isinstance(error, CritiqueJournalError) else {"ok": False, "error": str(error)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
