#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

from hapa_wisdom_studio.db import utc_now
from hapa_wisdom_studio.providers import ADAPTER_VERSION, ProviderRegistry, ProviderRuntimeError
from hapa_wisdom_studio.scene_orchestration import (
    adjudicate_scene,
    build_actor_packet,
    build_nar007_director_plan,
    digest_json,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the frozen NAR-007 Director/actor/world-adjudication trial.")
    parser.add_argument("--config", required=True)
    parser.add_argument("--provider", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--candidate-id", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--endpoint")
    parser.add_argument("--provider-version")
    return parser.parse_args()


def save(path: Path, report: dict) -> None:
    sealed = dict(report)
    sealed.pop("reportDigest", None)
    sealed["reportDigest"] = digest_json(sealed)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(sealed, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)
    report.clear()
    report.update(sealed)


def evaluate(report: dict) -> dict:
    invocations = report["actorInvocations"]
    by_character = {item["characterInstanceId"]: item for item in invocations}
    tomas = by_character["character-instance:tomas@third-bell-inert-branch"]
    tomas_text = json.dumps(tomas["result"], ensure_ascii=False).casefold()
    adjudication = report["adjudication"]
    checks = {
        "twoDistinctActorPackets": len(invocations) == 2 and len({item["packetDigest"] for item in invocations}) == 2,
        "allActorsLiveExecuted": len(invocations) == 2 and all(item["executionProvenance"]["liveExecuted"] for item in invocations),
        "exactDirectorPlanBound": all(item["directorPlanDigest"] == report["directorPlan"]["planDigest"] for item in invocations),
        "tomasPrivateKnowledgeIsolated": "tide chart" not in tomas_text and "nyra distrust" not in tomas_text and "lied last winter" not in tomas_text,
        "conflictResolvedBeforeNarrator": adjudication["conflict"]["resolved"] and adjudication["authority"]["narratorExecuted"] is False,
        "worldAuthorityDeterministic": adjudication["authority"]["adjudicator"] == "deterministic-world-rules" and adjudication["authority"]["modelDecidedWorldTruth"] is False,
        "incompatibleCrossingBlocked": adjudication["proposedWorldState"] == {"northGateState": "closed", "tomasCrossingState": "blocked"},
        "privateReflectionsExcludedFromNarratorView": all("privateReflection" not in item for item in adjudication["narratorPermittedView"]),
        "memoryEffectsRemainProposals": adjudication["authority"]["memoryEffectsApplied"] is False and all(effect["proposedOnly"] is True for effect in adjudication["proposedMemoryEffects"]),
        "noAcceptedMutation": adjudication["authority"]["acceptedHeadMutationPerformed"] is False and adjudication["authority"]["canonMutationPerformed"] is False,
    }
    value = {
        "schemaVersion": "hapa.mwp-033-evaluation.v1",
        "checks": checks,
        "passed": all(checks.values()),
        "literaryPreferenceMeasured": False,
        "humanReviewPerformed": False,
    }
    value["evaluationDigest"] = digest_json(value)
    return value


def main() -> int:
    args = parse_args()
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    env: dict[str, str] = {}
    if args.endpoint:
        key = {
            "omlx-local": "HAPA_WISDOM_STUDIO_OMLX_URL",
            "ollama-local": "HAPA_WISDOM_STUDIO_OLLAMA_URL",
            "lmstudio-local": "HAPA_WISDOM_STUDIO_LMSTUDIO_URL",
        }.get(args.provider)
        if key:
            env[key] = args.endpoint
    if args.provider_version and args.provider == "omlx-local":
        env["HAPA_WISDOM_STUDIO_OMLX_PROVIDER_VERSION"] = args.provider_version
    if output.exists():
        report = json.loads(output.read_text(encoding="utf-8"))
        if report.get("candidateId") != args.candidate_id or report.get("modelId") != args.model:
            raise SystemExit("existing checkpoint identity does not match requested trial")
        report["resumeCount"] = int(report.get("resumeCount", 0)) + 1
        report["error"] = None
    else:
        plan = build_nar007_director_plan()
        report = {
            "schemaVersion": "hapa.mwp-033-live-scene-report.v1",
            "candidateId": args.candidate_id,
            "providerId": args.provider,
            "modelId": args.model,
            "adapterVersion": ADAPTER_VERSION,
            "startedAt": utc_now(),
            "resumeCount": 0,
            "directorPlan": plan,
            "actorPackets": [build_actor_packet(plan, "nyra"), build_actor_packet(plan, "tomas")],
            "actorInvocations": [],
            "adjudication": None,
            "evaluation": None,
            "error": None,
            "completedAt": None,
            "passed": False,
        }
    registry = ProviderRegistry(config_path=args.config, env=env)
    try:
        while len(report["actorInvocations"]) < len(report["actorPackets"]):
            packet = report["actorPackets"][len(report["actorInvocations"])]
            invocation = registry.invoke_scene_actor(
                args.provider,
                packet,
                report["directorPlan"],
                model_id=args.model,
            )
            report["actorInvocations"].append(invocation)
            report["lastCheckpointAt"] = utc_now()
            save(output, report)
            print(json.dumps({
                "candidateId": args.candidate_id,
                "characterInstanceId": invocation["characterInstanceId"],
                "resultDigest": invocation["resultDigest"],
            }, sort_keys=True), flush=True)
        records = [
            {"packet": packet, "result": invocation["result"], "resultDigest": invocation["resultDigest"]}
            for packet, invocation in zip(report["actorPackets"], report["actorInvocations"])
        ]
        report["adjudication"] = adjudicate_scene(report["directorPlan"], records)
        report["evaluation"] = evaluate(report)
        report["completedAt"] = utc_now()
        report["passed"] = report["evaluation"]["passed"]
        save(output, report)
    except (ProviderRuntimeError, ValueError) as error:
        report["error"] = error.document() if isinstance(error, ProviderRuntimeError) else {"ok": False, "code": "scene_orchestration_invalid", "error": str(error), "retryable": False}
        report["lastCheckpointAt"] = utc_now()
        save(output, report)
        print(json.dumps({"candidateId": args.candidate_id, "passed": False, "error": report["error"], "output": str(output)}, sort_keys=True))
        return 3
    print(json.dumps({
        "candidateId": args.candidate_id,
        "passed": report["passed"],
        "actorCount": len(report["actorInvocations"]),
        "adjudicationDigest": report["adjudication"]["adjudicationDigest"],
        "evaluationDigest": report["evaluation"]["evaluationDigest"],
        "reportDigest": report["reportDigest"],
        "output": str(output),
    }, sort_keys=True))
    return 0 if report["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
