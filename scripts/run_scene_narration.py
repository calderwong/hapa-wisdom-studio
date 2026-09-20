#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

from hapa_wisdom_studio.db import utc_now
from hapa_wisdom_studio.providers import ADAPTER_VERSION, ProviderRegistry, ProviderRuntimeError
from hapa_wisdom_studio.scene_narration import build_narrator_request, digest_json


VARIANTS = ("neutral-composition", "nar-007-enhancement")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run or resume the two NAR-007 narrator variants.")
    parser.add_argument("--config", required=True)
    parser.add_argument("--provider", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--candidate-id", required=True)
    parser.add_argument("--scene-report", required=True)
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
    invocations = report["narratorInvocations"]
    by_variant = {item["variant"]: item for item in invocations}
    enhancement = by_variant["nar-007-enhancement"]
    neutral = by_variant["neutral-composition"]
    checks = {
        "twoLiveVariants": len(invocations) == 2 and all(item["executionProvenance"]["liveExecuted"] for item in invocations),
        "sameDirectorPlan": len({item["directorPlanDigest"] for item in invocations}) == 1,
        "sameAdjudication": len({item["adjudicationDigest"] for item in invocations}) == 1,
        "sameActorResults": all(set(item["inputActorResultDigests"]) == set(report["sceneReport"]["adjudication"]["inputActorResultDigests"]) for item in invocations),
        "allContractsMet": all(
            all(item["met"] is True for item in list(invocation["result"]["preserveAssessments"].values()) + list(invocation["result"]["successAssessments"].values()))
            for invocation in invocations
        ),
        "causalChainsComplete": all(
            set(invocation["result"]["causalChain"]) == {"cause", "decision", "immediateConsequence", "nextSceneHook"}
            and all(str(value).strip() for value in invocation["result"]["causalChain"].values())
            for invocation in invocations
        ),
        "enhancementCitesExactCardAction": "card:nar-007-action" in enhancement["result"]["evidenceRefs"],
        "variantProseIsDistinct": neutral["result"]["prose"].strip() != enhancement["result"]["prose"].strip(),
        "noMutationAuthority": all(
            invocation["authority"]["acceptedHeadMutationPerformed"] is False
            and invocation["authority"]["canonMutationPerformed"] is False
            and invocation["authority"]["memoryMutationPerformed"] is False
            for invocation in invocations
        ),
    }
    value = {
        "schemaVersion": "hapa.mwp-034-narrator-evaluation.v1",
        "checks": checks,
        "passed": all(checks.values()),
        "literaryPreferenceMeasured": False,
        "humanReviewPerformed": False,
    }
    value["evaluationDigest"] = digest_json(value)
    return value


def main() -> int:
    args = parse_args()
    scene_report = json.loads(Path(args.scene_report).read_text(encoding="utf-8"))
    if scene_report.get("passed") is not True or scene_report.get("candidateId") != args.candidate_id:
        raise SystemExit("scene report is not the matching passed MWP-033 candidate")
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
            raise SystemExit("existing checkpoint identity does not match requested narrator trial")
        report["resumeCount"] = int(report.get("resumeCount", 0)) + 1
        report["error"] = None
    else:
        report = {
            "schemaVersion": "hapa.mwp-034-live-narrator-report.v1",
            "candidateId": args.candidate_id,
            "providerId": args.provider,
            "modelId": args.model,
            "adapterVersion": ADAPTER_VERSION,
            "startedAt": utc_now(),
            "resumeCount": 0,
            "sceneReportDigest": scene_report["reportDigest"],
            "sceneReport": {
                "directorPlan": scene_report["directorPlan"],
                "adjudication": scene_report["adjudication"],
            },
            "narratorRequests": [],
            "narratorInvocations": [],
            "evaluation": None,
            "error": None,
            "completedAt": None,
            "passed": False,
        }
    registry = ProviderRegistry(config_path=args.config, env=env)
    try:
        while len(report["narratorInvocations"]) < len(VARIANTS):
            variant = VARIANTS[len(report["narratorInvocations"])]
            request = build_narrator_request(
                report["sceneReport"]["directorPlan"],
                report["sceneReport"]["adjudication"],
                variant,
            )
            invocation = registry.invoke_scene_narrator(
                args.provider,
                request,
                report["sceneReport"]["directorPlan"],
                report["sceneReport"]["adjudication"],
                model_id=args.model,
            )
            report["narratorRequests"].append(request)
            report["narratorInvocations"].append(invocation)
            report["lastCheckpointAt"] = utc_now()
            save(output, report)
            print(json.dumps({
                "candidateId": args.candidate_id,
                "variant": variant,
                "resultDigest": invocation["resultDigest"],
            }, sort_keys=True), flush=True)
        report["evaluation"] = evaluate(report)
        report["completedAt"] = utc_now()
        report["passed"] = report["evaluation"]["passed"]
        save(output, report)
    except (ProviderRuntimeError, ValueError) as error:
        report["error"] = error.document() if isinstance(error, ProviderRuntimeError) else {"ok": False, "code": "scene_narration_invalid", "error": str(error), "retryable": False}
        report["lastCheckpointAt"] = utc_now()
        save(output, report)
        print(json.dumps({"candidateId": args.candidate_id, "passed": False, "error": report["error"], "output": str(output)}, sort_keys=True))
        return 3
    print(json.dumps({
        "candidateId": args.candidate_id,
        "passed": report["passed"],
        "variantCount": len(report["narratorInvocations"]),
        "evaluationDigest": report["evaluation"]["evaluationDigest"],
        "reportDigest": report["reportDigest"],
        "output": str(output),
    }, sort_keys=True))
    return 0 if report["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
