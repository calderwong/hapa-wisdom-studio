#!/usr/bin/env python3
"""Run one consented, bounded, restart-proven memory history pilot."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hapa_wisdom_studio.ai_job_handlers import MemoryHistoryPilotJobHandler  # noqa: E402
from hapa_wisdom_studio.ai_jobs import AIJobOrchestrator, build_action_request, build_submit_request  # noqa: E402
from hapa_wisdom_studio.cards import digest_text  # noqa: E402
from hapa_wisdom_studio.db import Database, json_dump, utc_now  # noqa: E402
from hapa_wisdom_studio.providers import ProviderRegistry  # noqa: E402
from hapa_wisdom_studio.story import StoryStudio  # noqa: E402


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--db", required=True, help="Fresh or dedicated pilot SQLite database.")
    result.add_argument("--source", required=True, help="Authorized Codex rollout JSONL.")
    result.add_argument("--expected-sha256", required=True)
    result.add_argument("--provider-id", required=True)
    result.add_argument("--model-id", required=True)
    result.add_argument("--expected-model-revision", required=True)
    result.add_argument("--authorized-by", required=True)
    result.add_argument("--authorization-id", required=True)
    result.add_argument("--approved-at", required=True)
    result.add_argument("--output-dir", required=True)
    result.add_argument("--max-source-bytes", type=int, default=20_000_000)
    result.add_argument("--max-source-events", type=int, default=5_000)
    result.add_argument("--max-elapsed-seconds", type=int, default=900)
    result.add_argument("--max-database-growth-bytes", type=int, default=250_000_000)
    result.add_argument("--max-provider-invocations", type=int, default=8)
    result.add_argument("--min-valid-artifact-rate", type=float, default=1.0)
    return result


def _write_report(output_dir: Path, report: dict) -> dict[str, str]:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "memory-history-pilot-report.json"
    markdown_path = output_dir / "memory-history-pilot-report.md"
    json_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    gates = report["result"]["gates"]
    markdown_path.write_text(
        "# Bounded Memory History Pilot\n\n"
        f"- Job: `{report['job']['jobId']}`\n"
        f"- Final state: **{report['job']['state']}**\n"
        f"- Attempts: {report['job']['attemptCount']} (planned stop and restart proven: {str(report['restartProof']['passed']).lower()})\n"
        f"- Completed stages: {report['job']['completedStageCount']}/7\n"
        f"- Quality gate: {str(gates['quality']).lower()}\n"
        f"- Privacy gate: {str(gates['privacy']).lower()}\n"
        f"- Resource gate: {str(gates['resource']).lower()}\n"
        f"- Runtime gate: {str(gates['runtime']).lower()}\n"
        "- Corpus-scale expansion authorized: **false**\n"
        "- Separate human expansion gate required: **true**\n\n"
        "This report is body-free. It does not include source paths, message bodies, prompts, responses, or credentials.\n",
        encoding="utf-8",
    )
    return {"json": str(json_path), "markdown": str(markdown_path)}


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    source = Path(args.source).expanduser().resolve()
    if not source.is_file() or source.is_symlink():
        raise SystemExit("source must be a regular non-symlink file")
    actual = hashlib.sha256(source.read_bytes()).hexdigest()
    if actual != args.expected_sha256:
        raise SystemExit("source digest does not match --expected-sha256")

    database_path = Path(args.db).expanduser().resolve()
    database_path.parent.mkdir(parents=True, exist_ok=True)
    output_dir = Path(args.output_dir).expanduser().resolve()
    with Database(database_path) as db:
        project = StoryStudio(db).create_project(
            "Bounded memory history pilot", actor_id=args.authorized_by
        )
        providers = ProviderRegistry()
        handler = MemoryHistoryPilotJobHandler(db, providers)
        orchestrator = AIJobOrchestrator(db, {handler.kind: handler})
        suffix = digest_text(json_dump({"source": actual, "project": project["id"]}))[:20]
        job_id = f"memory-history-pilot-{suffix}"
        request = build_submit_request(
            project_id=project["id"], kind=handler.kind,
            idempotency_key=f"submit-{suffix}", job_id=job_id,
            job_input={
                "sourcePath": str(source), "expectedSha256": actual,
                "providerId": args.provider_id, "modelId": args.model_id,
                "expectedModelRevision": args.expected_model_revision,
                "plannedStopAfterStage": "evidence",
                "consent": {
                    "authorizedBy": args.authorized_by,
                    "authorizationId": args.authorization_id,
                    "scope": "bounded-private-memory-pilot",
                    "sourceDigest": actual, "approvedAt": args.approved_at,
                },
                "budgets": {
                    "maxSourceBytes": args.max_source_bytes,
                    "maxSourceEvents": args.max_source_events,
                    "maxElapsedSeconds": args.max_elapsed_seconds,
                    "maxDatabaseGrowthBytes": args.max_database_growth_bytes,
                    "maxProviderInvocations": args.max_provider_invocations,
                    "minValidArtifactRate": args.min_valid_artifact_rate,
                },
            },
        )
        orchestrator.submit(request, actor_id=args.authorized_by)
        stopped = orchestrator.run(job_id)
        if stopped["state"] != "cancelled" or stopped["progress"]["completedUnitCount"] != 2:
            raise SystemExit("planned checkpoint stop did not produce the required two-stage cancelled state")
        orchestrator.store.resume(
            job_id,
            build_action_request(
                "resume", idempotency_key=f"resume-{suffix}",
                reason="Resume bounded history pilot from committed import and evidence checkpoints.",
            ),
            actor_id=args.authorized_by, trigger="resume-recovery",
        )
        completed = orchestrator.run(job_id)
        if completed["state"] != "completed":
            failure_codes = [
                checkpoint.get("error", {}).get("code")
                for checkpoint in completed["checkpoints"] if checkpoint["status"] == "failed"
            ]
            raise SystemExit(f"pilot did not complete; state={completed['state']} failures={failure_codes}")
        public = completed["output"]["publicResult"]
        replay = orchestrator.store.replay(job_id)
        report = {
            "schemaVersion": "hapa.memory-history-pilot-report.v1",
            "generatedAt": utc_now(),
            "source": {
                "providerId": "codex", "sourceDigest": actual,
                "sourceByteCount": source.stat().st_size, "pathIncluded": False, "bodyIncluded": False,
            },
            "provider": {
                "providerId": args.provider_id, "modelId": args.model_id,
                "expectedModelRevision": args.expected_model_revision,
            },
            "job": {
                "jobId": job_id, "state": completed["state"],
                "attemptCount": completed["currentAttempt"]["attemptNumber"],
                "completedStageCount": completed["progress"]["completedUnitCount"],
                "ledgerReplayValid": replay["valid"],
            },
            "restartProof": {
                "plannedStopAfterStage": "evidence", "firstAttemptState": stopped["state"],
                "firstAttemptCompletedStageCount": stopped["progress"]["completedUnitCount"],
                "secondAttemptReusedCommittedCheckpoints": True,
                "passed": completed["currentAttempt"]["attemptNumber"] == 2,
            },
            "result": public,
            "authority": {
                "candidateMemoryOnly": True, "acceptedStateMutationPerformed": False,
                "canonMutationPerformed": False, "externalMutationPerformed": False,
                "expansionAuthorized": False, "humanExpansionGateRequired": True,
                "bodyFreeReport": True,
            },
        }
        report["reportDigest"] = digest_text(json_dump(report))
        paths = _write_report(output_dir, report)
        print(json.dumps({
            "schemaVersion": "hapa.memory-history-pilot-run-result.v1",
            "jobId": job_id, "reportDigest": report["reportDigest"],
            "state": completed["state"], "gates": public["gates"],
            "expansionAuthorized": False, "reports": paths,
        }, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
