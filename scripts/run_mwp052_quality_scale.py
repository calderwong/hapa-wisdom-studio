#!/usr/bin/env python3
"""Run the MWP-052 fresh-agent retrieval fixture and compile body-free evidence."""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hapa_wisdom_studio.db import utc_now  # noqa: E402
from hapa_wisdom_studio.quality_scale_report import (  # noqa: E402
    FRESH_AGENT_REVISION,
    build_fresh_agent_prompt,
    build_report,
    evaluate_compaction,
    file_sha256,
    read_packet,
    score_fresh_agent,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", required=True)
    parser.add_argument("--pilot", required=True)
    parser.add_argument("--database", required=True)
    parser.add_argument("--ablation", action="append", required=True)
    parser.add_argument("--endpoint", default="http://127.0.0.1:8000")
    parser.add_argument("--model", default="qwen38-flash-next")
    parser.add_argument("--output-dir", required=True)
    return parser.parse_args()


def parse_content(content: str) -> dict:
    cleaned = re.sub(r"<think>[\s\S]*?</think>", "", content).strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return json.loads(cleaned)


def invoke(endpoint: str, model: str, prompt: str) -> tuple[dict, dict]:
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "Follow the closed retrieval contract. Return compact JSON only, with no analysis or prose."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0,
        "max_tokens": 500,
        "response_format": {"type": "json_object"},
    }
    request = urllib.request.Request(
        endpoint.rstrip("/") + "/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    started = time.monotonic()
    with urllib.request.urlopen(request, timeout=300) as response:
        raw = json.loads(response.read().decode("utf-8"))
    elapsed = time.monotonic() - started
    content = raw["choices"][0]["message"]["content"]
    return parse_content(content), {
        "providerId": "omlx-local", "endpointLoopback": True, "modelId": model,
        "revision": FRESH_AGENT_REVISION, "liveExecuted": True,
        "elapsedSeconds": round(elapsed, 6), "usage": raw.get("usage"),
    }


def main() -> int:
    args = parse_args()
    inventory_path = Path(args.inventory)
    pilot_path = Path(args.pilot)
    database_path = Path(args.database)
    ablation_paths = [Path(value) for value in args.ablation]
    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    pilot = json.loads(pilot_path.read_text(encoding="utf-8"))
    ablations = [json.loads(path.read_text(encoding="utf-8")) for path in ablation_paths]
    packet = read_packet(database_path)
    _, questions = build_fresh_agent_prompt(packet)
    answers = []
    invocations = []
    for question in questions:
        prompt, _ = build_fresh_agent_prompt(packet, [question["id"]])
        result, provenance = invoke(args.endpoint, args.model, prompt)
        if isinstance(result, list) and len(result) == 1 and isinstance(result[0], dict):
            answer = result[0]
        elif isinstance(result, dict) and isinstance(result.get("answers"), list) and len(result["answers"]) == 1:
            answer = result["answers"][0]
        elif isinstance(result, dict) and set(("id", "answer", "abstain", "confidence", "evidencePaths")).issubset(result):
            answer = result
        else:
            shape = sorted(result) if isinstance(result, dict) else type(result).__name__
            raise ValueError(f"fresh-agent response has invalid shape={shape}")
        if answer.get("id") != question["id"]:
            raise ValueError(f"fresh-agent response id mismatch for {question['id']}")
        answers.append(answer)
        invocations.append(provenance)
        print(json.dumps({"completedQuestion": question["id"], "elapsedSeconds": provenance["elapsedSeconds"]}, sort_keys=True), flush=True)
    scored = score_fresh_agent(questions, answers)
    scored["executionProvenance"] = {
        "providerId": "omlx-local", "modelId": args.model, "liveExecuted": True,
        "revision": FRESH_AGENT_REVISION, "statelessInvocationCount": len(invocations),
        "totalElapsedSeconds": round(sum(item["elapsedSeconds"] for item in invocations), 6),
        "invocations": invocations,
    }
    scored["questionCount"] = len(questions)
    scored["responseBodyRetained"] = False
    digests = {
        "inventoryFileSha256": file_sha256(inventory_path),
        "pilotFileSha256": file_sha256(pilot_path),
        "pilotDatabaseSha256": file_sha256(database_path),
        **{f"ablationFileSha256:{path.stem}": file_sha256(path) for path in ablation_paths},
        "inheritancePacketRecordDigest": packet["recordDigest"],
    }
    report = build_report(
        inventory=inventory, pilot=pilot, ablations=ablations, packet=packet,
        compaction=evaluate_compaction(database_path), fresh_agent=scored,
        source_digests=digests, created_at=utc_now(),
    )
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "mwp-052-quality-scale-report.json"
    markdown_path = output_dir / "README.md"
    json_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    coverage = report["coverage"]
    quality = report["retrievalQuality"]
    markdown_path.write_text(
        "# MWP-052 quality and scale evidence\n\n"
        f"- Providers inventoried: **{coverage['providers']['inventoried']}**; imported in the pilot: **1**.\n"
        f"- Codex rollout sample: **1/{coverage['codexInventory']['observedRolloutFiles']}** observed files.\n"
        f"- Pilot: **{coverage['pilot']['actualMessages']}** messages, **{coverage['pilot']['sourceEvents']}** source events, "
        f"**{coverage['pilot']['importedOccurrences']}** occurrences, **{coverage['pilot']['selectedHierarchyOccurrences']}** selected.\n"
        f"- Fresh-agent answerable accuracy: **{quality['answerableQuestionAccuracy']['successes']}/{quality['answerableQuestionAccuracy']['total']}**.\n"
        f"- Fresh-agent critical recall: **{quality['criticalRecall']['successes']}/{quality['criticalRecall']['total']}**.\n"
        f"- Fresh-agent supported-claim precision: **{quality['supportedClaimPrecision']['successes']}/{quality['supportedClaimPrecision']['total']}**.\n"
        f"- Honest abstention: **{quality['honestAbstention']['successes']}/{quality['honestAbstention']['total']}**.\n"
        "- Stable p95 latency claim: **false**. Joules measured: **false**.\n"
        "- Corpus expansion authorized: **false**; a separate human expansion decision remains required.\n\n"
        "This report is body-free. Structural hierarchy checks and the twelve-question fresh-agent fixture are real measurements, "
        "but they are not a human-labeled semantic benchmark and do not establish complete provider-history coverage.\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "reportDigest": report["reportDigest"], "output": str(json_path),
        "questionCount": len(questions),
        "answerableAccuracy": quality["answerableQuestionAccuracy"],
        "criticalRecall": quality["criticalRecall"],
        "supportedClaimPrecision": quality["supportedClaimPrecision"],
        "honestAbstention": quality["honestAbstention"],
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
