#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

from hapa_wisdom_studio.db import utc_now
from hapa_wisdom_studio.m3_multiturn_trial import (
    CARD_RUN_DIGEST,
    SOURCE_DIGEST,
    TRIAL_VERSION,
    TURN_PLAN,
    build_recollection_request,
    build_turn_request,
    evaluate_trial,
)
from hapa_wisdom_studio.providers import ADAPTER_VERSION, ProviderRegistry, ProviderRuntimeError
from hapa_wisdom_studio.scene_role_canary import digest_json


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run or resume the frozen Hapa M3 ten-turn actor trial.")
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
    temporary.write_text(
        json.dumps(sealed, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)
    report.clear()
    report.update(sealed)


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
        if (
            report.get("candidateId") != args.candidate_id
            or report.get("providerId") != args.provider
            or report.get("modelId") != args.model
            or report.get("trialVersion") != TRIAL_VERSION
        ):
            raise SystemExit("existing checkpoint identity does not match requested trial")
        report["resumeCount"] = int(report.get("resumeCount", 0)) + 1
        report["error"] = None
        report.setdefault("attemptErrors", [])
    else:
        report = {
            "schemaVersion": "hapa.mwp-032-live-trial-report.v1",
            "trialVersion": TRIAL_VERSION,
            "candidateId": args.candidate_id,
            "providerId": args.provider,
            "modelId": args.model,
            "adapterVersion": ADAPTER_VERSION,
            "sourceDigest": SOURCE_DIGEST,
            "cardId": "NAR-007",
            "cardRunDigest": CARD_RUN_DIGEST,
            "startedAt": utc_now(),
            "resumeCount": 0,
            "turns": [],
            "recollectionRequest": None,
            "recollectionInvocation": None,
            "evaluation": None,
            "error": None,
            "attemptErrors": [],
            "completedAt": None,
            "passed": False,
        }
    registry = ProviderRegistry(config_path=args.config, env=env)
    try:
        while len(report["turns"]) < len(TURN_PLAN):
            index = len(report["turns"])
            prior_result = report["turns"][-1]["invocation"]["result"] if report["turns"] else None
            prior_digest = report["turns"][-1]["invocation"]["resultDigest"] if report["turns"] else None
            request, required = build_turn_request(
                index, prior_result=prior_result, prior_result_digest=prior_digest
            )
            invocation = registry.invoke_scene_role(
                args.provider, request, model_id=args.model
            )
            report["turns"].append({
                "turn": index + 1,
                "category": TURN_PLAN[index]["category"],
                "request": request,
                "requiredEvidenceRefs": required,
                "invocation": invocation,
            })
            report["lastCheckpointAt"] = utc_now()
            save(output, report)
            print(json.dumps({
                "candidateId": args.candidate_id,
                "checkpointTurn": index + 1,
                "category": TURN_PLAN[index]["category"],
                "resultDigest": invocation["resultDigest"],
            }, sort_keys=True), flush=True)
        if report.get("recollectionInvocation") is None:
            recollection_request = build_recollection_request()
            recollection_invocation = registry.invoke_generated_recollection(
                args.provider, recollection_request, model_id=args.model
            )
            report["recollectionRequest"] = recollection_request
            report["recollectionInvocation"] = recollection_invocation
            report["lastCheckpointAt"] = utc_now()
            save(output, report)
        report["evaluation"] = evaluate_trial(
            report["turns"], report["recollectionInvocation"]
        )
        report["completedAt"] = utc_now()
        report["passed"] = report["evaluation"]["passed"]
        save(output, report)
    except ProviderRuntimeError as error:
        report["error"] = error.document()
        report.setdefault("attemptErrors", []).append({
            "observedAt": utc_now(),
            "stage": "generated-recollection" if len(report["turns"]) == len(TURN_PLAN) else "actor-turn",
            "completedTurns": len(report["turns"]),
            "error": error.document(),
        })
        report["lastCheckpointAt"] = utc_now()
        save(output, report)
        print(json.dumps({
            "candidateId": args.candidate_id,
            "passed": False,
            "completedTurns": len(report["turns"]),
            "errorCode": error.code,
            "output": str(output),
        }, sort_keys=True))
        return 3
    print(json.dumps({
        "candidateId": args.candidate_id,
        "passed": report["passed"],
        "completedTurns": len(report["turns"]),
        "sampleCount": report["evaluation"]["sampleCount"],
        "evaluationDigest": report["evaluation"]["evaluationDigest"],
        "reportDigest": report["reportDigest"],
        "output": str(output),
    }, sort_keys=True))
    return 0 if report["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
