from __future__ import annotations

import hashlib
import json
import time
from typing import Any, Mapping

from .db import utc_now
from .providers import ProviderRegistry, ProviderRuntimeError
from .scene_role_canary import build_actor_request, build_narrator_request


QUALIFICATION_VERSION = "hapa.local-provider-capability-qualification.v1"
CAPABILITY_STATES = {"reachable", "compatible", "verified", "failed", "unavailable"}


def _digest(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _resource_receipt(*, duration_ms: int | None, runtime: Mapping[str, Any] | None = None) -> dict[str, Any]:
    runtime = dict(runtime or {})
    return {
        "schemaVersion": "hapa.provider-capability-resource-receipt.v1",
        "wallDurationMs": duration_ms,
        "runtimeReported": bool(runtime.get("reportedByRuntime")),
        "runtimeMetrics": dict(runtime.get("runtimeMetrics") or {}),
        "queueDurationNs": runtime.get("queueDurationNs"),
        "peakMemoryBytes": runtime.get("peakMemoryBytes"),
        "unavailableMetrics": list(runtime.get("unavailableMetrics") or [
            "runtimeMetrics", "queueDurationNs", "peakMemoryBytes",
        ]),
    }


def _terminal_error(error: ProviderRuntimeError) -> str:
    unavailable_markers = (
        "offline", "timeout", "credentials", "not_available", "not_supported", "unavailable", "ineligible",
    )
    return "unavailable" if any(marker in error.code for marker in unavailable_markers) else "failed"


def _rgb_capability(
    rgb: Mapping[str, Any] | None,
    *,
    provider_id: str,
    provider_version: str | None,
    model_id: str,
    model_version: str | None,
) -> dict[str, Any]:
    if rgb is None:
        return {
            "capabilityId": "memory-rgb-roles",
            "state": "unavailable",
            "reasonCode": "rgb_qualification_receipt_not_supplied",
            "liveExecuted": False,
            "receiptDigest": None,
            "resourceReceipt": _resource_receipt(duration_ms=None),
        }
    provider = rgb.get("provider") if isinstance(rgb.get("provider"), dict) else {}
    checks = rgb.get("trustedChecks") if isinstance(rgb.get("trustedChecks"), dict) else {}
    required_checks = (
        "allRolesLiveExecuted", "sameFrozenInputSnapshot", "independentRedBlueExecutions",
        "greenBindsExactPeers", "allDimensionsPresent", "exactProviderVersionBound", "exactModelRevisionBound",
    )
    valid = (
        rgb.get("schemaVersion") == "hapa.memory-rgb-qualification.v1"
        and rgb.get("status") == "qualified-for-candidate-memory-role-use"
        and provider.get("providerId") == provider_id
        and provider.get("providerVersion") == provider_version
        and provider.get("modelId") == model_id
        and provider.get("modelRevision") == model_version
        and all(checks.get(key) is True for key in required_checks)
        and checks.get("modelSelfCertificationAccepted") is False
        and isinstance(rgb.get("recordDigest"), str)
        and len(rgb["recordDigest"]) == 64
        and rgb["recordDigest"] == _digest({key: value for key, value in rgb.items() if key != "recordDigest"})
    )
    return {
        "capabilityId": "memory-rgb-roles",
        "state": "verified" if valid else "failed",
        "reasonCode": "trusted_rgb_qualification_reused" if valid else "rgb_qualification_binding_invalid",
        "liveExecuted": checks.get("allRolesLiveExecuted") is True,
        "receiptDigest": rgb.get("recordDigest"),
        "receiptIds": dict(rgb.get("receiptIds") or {}),
        "resourceReceipt": _resource_receipt(duration_ms=None),
    }


def qualify_local_provider(
    registry: ProviderRegistry,
    provider_id: str,
    model_id: str,
    *,
    rgb_qualification: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Run capability-specific canaries without mutating provider selection or project state."""

    checked_at = utc_now()
    probe = registry.probe(provider_id, depth="canary", model_id=model_id)
    model_version = probe.get("modelVersion")
    capabilities: list[dict[str, Any]] = []

    capabilities.append({
        "capabilityId": "provider-reachability",
        "state": "reachable" if probe["reachable"] else "unavailable",
        "reasonCode": "provider_reachable" if probe["reachable"] else probe["reasonCode"],
        "liveExecuted": probe["reachable"],
        "receiptDigest": _digest({key: probe.get(key) for key in (
            "providerId", "providerVersion", "reachable", "reasonCode", "checkedAt",
        )}),
        "resourceReceipt": _resource_receipt(duration_ms=probe["durationMs"]),
    })
    capabilities.append({
        "capabilityId": "provider-compatibility",
        "state": "compatible" if probe["compatible"] else ("failed" if probe["reachable"] else "unavailable"),
        "reasonCode": "provider_compatible" if probe["compatible"] else probe["reasonCode"],
        "liveExecuted": probe["reachable"],
        "receiptDigest": _digest({key: probe.get(key) for key in (
            "providerId", "providerVersion", "compatible", "models", "checkedAt",
        )}),
        "resourceReceipt": _resource_receipt(duration_ms=probe["durationMs"]),
    })
    capabilities.append(_rgb_capability(
        rgb_qualification,
        provider_id=provider_id,
        provider_version=probe.get("providerVersion"),
        model_id=model_id,
        model_version=model_version,
    ))

    context_started = time.monotonic()
    try:
        token_receipt = registry.count_exact_chat_tokens(provider_id, model_id, [
            {"role": "system", "content": "Preserve identity, evidence, omissions, and proposal-only authority."},
            {"role": "user", "content": "Compile this bounded Hapa context packet without silent truncation."},
        ])
        context_duration = max(0, round((time.monotonic() - context_started) * 1000))
        context_verified = (
            token_receipt.get("liveExecuted") is True
            and token_receipt.get("modelVersion") == model_version
            and token_receipt.get("promptTokenCount", 0) > 0
        )
        capabilities.append({
            "capabilityId": "exact-token-context-compilation",
            "state": "verified" if context_verified else "failed",
            "reasonCode": "exact_target_tokenizer_verified" if context_verified else "exact_tokenizer_receipt_invalid",
            "liveExecuted": token_receipt.get("liveExecuted") is True,
            "receiptDigest": _digest(token_receipt),
            "receipt": token_receipt,
            "resourceReceipt": _resource_receipt(duration_ms=context_duration),
        })
    except ProviderRuntimeError as error:
        capabilities.append({
            "capabilityId": "exact-token-context-compilation",
            "state": _terminal_error(error),
            "reasonCode": error.code,
            "liveExecuted": False,
            "receiptDigest": None,
            "resourceReceipt": _resource_receipt(
                duration_ms=max(0, round((time.monotonic() - context_started) * 1000)),
            ),
        })

    card_checks = {
        "cardProtocolAndRouting": probe.get("verified") is True,
        "semanticDistillation": probe.get("distillationVerified") is True,
        "cardAnswer": probe.get("cardAnswerVerified") is True,
        "storyboard": probe.get("storyboardVerified") is True,
        "boundedWriter": probe.get("writerGenerationVerified") is True,
    }
    card_verified = all(card_checks.values())
    capabilities.append({
        "capabilityId": "wisdom-card-work",
        "state": "verified" if card_verified else ("failed" if probe["reachable"] else "unavailable"),
        "reasonCode": "all_card_work_canaries_verified" if card_verified else "card_work_canary_failed",
        "liveExecuted": probe["reachable"],
        "checks": card_checks,
        "receiptDigest": _digest({
            "modelVersion": model_version,
            "canaryResponseDigest": probe.get("canaryResponseDigest"),
            "routeCanaryResponseDigest": probe.get("routeCanaryResponseDigest"),
            "distillationVerificationDigest": probe.get("distillationVerificationDigest"),
            "cardAnswerVerificationDigest": probe.get("cardAnswerVerificationDigest"),
            "storyboardVerificationDigest": probe.get("storyboardVerificationDigest"),
            "writerGenerationVerificationDigest": probe.get("writerGenerationVerificationDigest"),
        }),
        "resourceReceipt": _resource_receipt(duration_ms=probe["durationMs"]),
    })

    actor: dict[str, Any] | None = None
    actor_started = time.monotonic()
    try:
        actor = registry.invoke_scene_role(
            provider_id,
            build_actor_request(),
            model_id=model_id,
        )
        actor_duration = max(0, round((time.monotonic() - actor_started) * 1000))
        actor_verified = (
            actor["executionProvenance"]["liveExecuted"] is True
            and actor["executionProvenance"]["modelVersion"] == model_version
            and actor["authority"]["canonMutationPerformed"] is False
        )
        capabilities.append({
            "capabilityId": "creative-actor",
            "state": "verified" if actor_verified else "failed",
            "reasonCode": "creative_actor_contract_verified" if actor_verified else "creative_actor_binding_invalid",
            "liveExecuted": True,
            "receiptDigest": _digest(actor),
            "resultDigest": actor["resultDigest"],
            "resourceReceipt": _resource_receipt(duration_ms=actor_duration, runtime=actor["resourceReceipt"]),
        })
    except ProviderRuntimeError as error:
        capabilities.append({
            "capabilityId": "creative-actor",
            "state": _terminal_error(error),
            "reasonCode": error.code,
            "liveExecuted": False,
            "receiptDigest": None,
            "resourceReceipt": _resource_receipt(
                duration_ms=max(0, round((time.monotonic() - actor_started) * 1000)),
            ),
        })

    narrator_started = time.monotonic()
    if actor is None:
        capabilities.append({
            "capabilityId": "narrator",
            "state": "unavailable",
            "reasonCode": "sealed_actor_result_unavailable",
            "liveExecuted": False,
            "receiptDigest": None,
            "resourceReceipt": _resource_receipt(duration_ms=0),
        })
    else:
        try:
            narrator = registry.invoke_scene_role(
                provider_id,
                build_narrator_request(actor["resultDigest"]),
                model_id=model_id,
            )
            narrator_duration = max(0, round((time.monotonic() - narrator_started) * 1000))
            narrator_verified = (
                narrator["executionProvenance"]["liveExecuted"] is True
                and narrator["executionProvenance"]["modelVersion"] == model_version
                and narrator["result"]["actorResultDigests"] == [actor["resultDigest"]]
                and narrator["authority"]["worldAdjudicationPerformed"] is False
            )
            capabilities.append({
                "capabilityId": "narrator",
                "state": "verified" if narrator_verified else "failed",
                "reasonCode": "narrator_contract_verified" if narrator_verified else "narrator_binding_invalid",
                "liveExecuted": True,
                "receiptDigest": _digest(narrator),
                "resultDigest": narrator["resultDigest"],
                "sourceActorResultDigest": actor["resultDigest"],
                "resourceReceipt": _resource_receipt(duration_ms=narrator_duration, runtime=narrator["resourceReceipt"]),
            })
        except ProviderRuntimeError as error:
            capabilities.append({
                "capabilityId": "narrator",
                "state": _terminal_error(error),
                "reasonCode": error.code,
                "liveExecuted": False,
                "receiptDigest": None,
                "resourceReceipt": _resource_receipt(
                    duration_ms=max(0, round((time.monotonic() - narrator_started) * 1000)),
                ),
            })

    status_counts = {
        state: sum(item["state"] == state for item in capabilities)
        for state in sorted(CAPABILITY_STATES)
    }
    exact_revision_bound = bool(model_version) and all(
        item["state"] not in {"verified", "compatible", "reachable"}
        or item["capabilityId"] in {"provider-reachability", "provider-compatibility"}
        or item.get("liveExecuted") is True
        for item in capabilities
    )
    report = {
        "schemaVersion": QUALIFICATION_VERSION,
        "providerId": provider_id,
        "providerVersion": probe.get("providerVersion"),
        "adapter": probe["adapter"],
        "modelId": model_id,
        "modelVersion": model_version,
        "checkedAt": checked_at,
        "expiresAt": probe["expiresAt"],
        "capabilities": capabilities,
        "statusCounts": status_counts,
        "verified": all(
            item["state"] in {"reachable", "compatible", "verified"}
            for item in capabilities
        ) and exact_revision_bound,
        "truthBoundary": {
            "exactRevisionBound": exact_revision_bound,
            "syntheticFixtureEnablesLiveProvider": False,
            "oneCapabilityEnablesAnother": False,
            "modelSelfCertificationAccepted": False,
            "providerSelectionMutated": False,
            "projectOrCanonMutationPerformed": False,
        },
    }
    report["qualificationId"] = f"provider-qualification-{_digest(report)[:24]}"
    report["reportDigest"] = _digest(report)
    return report


__all__ = ["CAPABILITY_STATES", "QUALIFICATION_VERSION", "qualify_local_provider"]
