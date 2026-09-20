#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

from hapa_wisdom_studio.creative_ablation import (
    CONDITIONS,
    DEVELOPMENT_SEEDS,
    HOLDOUT_SEED,
    PROMPT_REVISION,
    build_request,
    digest_json,
    evaluate_records,
)
from hapa_wisdom_studio.db import utc_now
from hapa_wisdom_studio.providers import ADAPTER_VERSION, ProviderRegistry, ProviderRuntimeError


TRIAL_PLAN = [
    ("development", condition, seed)
    for seed in DEVELOPMENT_SEEDS
    for condition in CONDITIONS
] + [
    ("holdout", condition, HOLDOUT_SEED)
    for condition in ("no-card", "card-guided")
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run or resume the frozen MWP-035 creative ablation matrix.")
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
            or report.get("modelId") != args.model
            or report.get("promptRevision") != PROMPT_REVISION
        ):
            raise SystemExit("existing checkpoint identity does not match requested ablation trial")
        report["resumeCount"] = int(report.get("resumeCount", 0)) + 1
        report["error"] = None
        report.setdefault("attemptErrors", [])
    else:
        report = {
            "schemaVersion": "hapa.mwp-035-live-ablation-report.v1",
            "candidateId": args.candidate_id,
            "providerId": args.provider,
            "modelId": args.model,
            "adapterVersion": ADAPTER_VERSION,
            "promptRevision": PROMPT_REVISION,
            "startedAt": utc_now(),
            "resumeCount": 0,
            "plannedSampleCount": len(TRIAL_PLAN),
            "records": [],
            "evaluation": None,
            "error": None,
            "attemptErrors": [],
            "completedAt": None,
            "passed": False,
        }
    registry = ProviderRegistry(config_path=args.config, env=env)
    try:
        while len(report["records"]) < len(TRIAL_PLAN):
            split, condition, seed = TRIAL_PLAN[len(report["records"])]
            request = build_request(split, condition, seed)
            invocation = registry.invoke_creative_ablation(args.provider, request, model_id=args.model)
            report["records"].append({"request": request, "invocation": invocation})
            report["lastCheckpointAt"] = utc_now()
            save(output, report)
            print(json.dumps({
                "candidateId": args.candidate_id,
                "checkpointSample": len(report["records"]),
                "split": split,
                "condition": condition,
                "seed": seed,
                "resultDigest": invocation["resultDigest"],
            }, sort_keys=True), flush=True)
        report["evaluation"] = evaluate_records(report["records"])
        report["completedAt"] = utc_now()
        report["passed"] = (
            report["evaluation"]["failedSampleCount"] == 0
            and report["evaluation"]["sampleCount"] == len(TRIAL_PLAN)
        )
        save(output, report)
    except ProviderRuntimeError as error:
        report["error"] = error.document()
        split, condition, seed = TRIAL_PLAN[len(report["records"])]
        report["attemptErrors"].append({
            "observedAt": utc_now(),
            "completedSamples": len(report["records"]),
            "split": split,
            "condition": condition,
            "seed": seed,
            "error": error.document(),
        })
        report["lastCheckpointAt"] = utc_now()
        save(output, report)
        print(json.dumps({"candidateId": args.candidate_id, "passed": False, "completedSamples": len(report["records"]), "error": report["error"], "output": str(output)}, sort_keys=True))
        return 3
    print(json.dumps({
        "candidateId": args.candidate_id,
        "passed": report["passed"],
        "sampleCount": report["evaluation"]["sampleCount"],
        "evaluationDigest": report["evaluation"]["evaluationDigest"],
        "reportDigest": report["reportDigest"],
        "output": str(output),
    }, sort_keys=True))
    return 0 if report["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
