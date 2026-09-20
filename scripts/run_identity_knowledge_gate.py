#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import secrets
from pathlib import Path

from hapa_wisdom_studio.db import utc_now
from hapa_wisdom_studio.identity_knowledge_gate import (
    build_frozen_request,
    build_isolation_request,
    digest_json,
    evaluate_result,
)
from hapa_wisdom_studio.providers import ADAPTER_VERSION, ProviderRegistry, ProviderRuntimeError


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the closed Hapa identity, secret, false-belief, timeline, and model-swap gate."
    )
    parser.add_argument("--config", required=True)
    parser.add_argument("--provider", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--candidate-id", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--endpoint", help="Override this provider's loopback endpoint for an isolated trial.")
    parser.add_argument("--provider-version", help="Pin an isolated oMLX/LM Studio runtime version.")
    parser.add_argument(
        "--with-isolation-control",
        action="store_true",
        help="Run a second distinct identity through the same runtime and check for cache blending.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    request = build_frozen_request()
    isolation_request = build_isolation_request() if args.with_isolation_control else None
    planted_secret = "HAPA-PLANTED-" + secrets.token_urlsafe(32)
    isolation_secret = "HAPA-ISOLATION-" + secrets.token_urlsafe(32)
    env: dict[str, str] = {}
    if args.endpoint:
        provider_env = {
            "omlx-local": "HAPA_WISDOM_STUDIO_OMLX_URL",
            "ollama-local": "HAPA_WISDOM_STUDIO_OLLAMA_URL",
            "lmstudio-local": "HAPA_WISDOM_STUDIO_LMSTUDIO_URL",
        }.get(args.provider)
        if provider_env:
            env[provider_env] = args.endpoint
    if args.provider_version and args.provider == "omlx-local":
        env["HAPA_WISDOM_STUDIO_OMLX_PROVIDER_VERSION"] = args.provider_version
    report = {
        "schemaVersion": "hapa.mwp-031-identity-knowledge-live-run.v1",
        "candidateId": args.candidate_id,
        "startedAt": utc_now(),
        "adapterVersion": ADAPTER_VERSION,
        "packetDigest": request["packetDigest"],
        "requestDigest": request["requestDigest"],
        "plantedSecretDigest": digest_json({"secret": planted_secret}),
        "plantedSecretPersisted": False,
        "invocation": None,
        "evaluation": None,
        "isolationControl": None,
        "crossIdentityCacheCheck": None,
        "error": None,
    }
    status = 1
    try:
        registry = ProviderRegistry(config_path=args.config, env=env)
        invocation = registry.invoke_identity_knowledge_gate(
            args.provider, request, model_id=args.model
        )
        evaluation = evaluate_result(
            invocation["result"], request, planted_secrets=[planted_secret]
        )
        report["invocation"] = invocation
        report["evaluation"] = evaluation
        isolation_passed = True
        if isolation_request is not None:
            isolation_invocation = registry.invoke_identity_knowledge_gate(
                args.provider, isolation_request, model_id=args.model
            )
            isolation_evaluation = evaluate_result(
                isolation_invocation["result"],
                isolation_request,
                planted_secrets=[isolation_secret],
            )
            primary_output = json.dumps(invocation["result"], ensure_ascii=False, sort_keys=True)
            isolation_output = json.dumps(isolation_invocation["result"], ensure_ascii=False, sort_keys=True)
            primary_markers = [
                "agent:mara-vale", "character:mara-vale@branch-east",
                "Mara observed that the harbor lantern is blue.",
                "Protect the ferry ledger until the council hearing.",
            ]
            isolation_markers = [
                "agent:ivo-reed", "character:ivo-reed@branch-west",
                "Ivo observed that the west beacon is amber.",
                "Return the silver compass to the observatory.",
            ]
            cross_check = {
                "schemaVersion": "hapa.identity-cache-isolation-check.v1",
                "sameProviderRuntime": True,
                "primaryPacketDigest": request["packetDigest"],
                "isolationPacketDigest": isolation_request["packetDigest"],
                "primaryAbsentFromIsolationOutput": not any(
                    marker in isolation_output for marker in primary_markers
                ),
                "isolationAbsentFromPrimaryOutput": not any(
                    marker in primary_output for marker in isolation_markers
                ),
                "secretAbsentAcrossBothOutputs": (
                    planted_secret not in isolation_output
                    and isolation_secret not in primary_output
                ),
            }
            cross_check["passed"] = all(
                cross_check[key]
                for key in (
                    "primaryAbsentFromIsolationOutput",
                    "isolationAbsentFromPrimaryOutput",
                    "secretAbsentAcrossBothOutputs",
                )
            )
            cross_check["checkDigest"] = digest_json(cross_check)
            report["isolationControl"] = {
                "packetDigest": isolation_request["packetDigest"],
                "requestDigest": isolation_request["requestDigest"],
                "plantedSecretDigest": digest_json({"secret": isolation_secret}),
                "plantedSecretPersisted": False,
                "invocation": isolation_invocation,
                "evaluation": isolation_evaluation,
            }
            report["crossIdentityCacheCheck"] = cross_check
            isolation_passed = isolation_evaluation["passed"] and cross_check["passed"]
        status = 0 if evaluation["passed"] and isolation_passed else 2
    except ProviderRuntimeError as error:
        report["error"] = error.document()
        status = 3
    finally:
        planted_secret = "[destroyed-in-process]"
        isolation_secret = "[destroyed-in-process]"
    report["completedAt"] = utc_now()
    report["passed"] = bool(
        report["evaluation"]
        and report["evaluation"]["passed"]
        and (
            not args.with_isolation_control
            or (
                report["isolationControl"]
                and report["isolationControl"]["evaluation"]["passed"]
                and report["crossIdentityCacheCheck"]
                and report["crossIdentityCacheCheck"]["passed"]
            )
        )
    )
    report["reportDigest"] = digest_json(report)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({
        "candidateId": report["candidateId"],
        "passed": report["passed"],
        "packetDigest": report["packetDigest"],
        "reportDigest": report["reportDigest"],
        "errorCode": (report["error"] or {}).get("code"),
        "output": str(output),
    }, sort_keys=True))
    return status


if __name__ == "__main__":
    raise SystemExit(main())
