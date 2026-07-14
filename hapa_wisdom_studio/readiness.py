from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Mapping


ALL_MODES = (
    "evaluate",
    "enhance",
    "recommend",
    "storyboard",
    "generate",
    "update",
    "comparative",
    "retrospective",
)

MODE_REQUIREMENTS = {
    "evaluate": [],
    "enhance": ["card-reasoning", "text-generation"],
    "recommend": ["card-reasoning"],
    "storyboard": ["semantic-distillation", "storyboard-generation"],
    "generate": ["text-generation"],
    "update": ["card-reasoning", "text-generation", "revision-proposal"],
    "comparative": ["card-reasoning", "blind-evaluation"],
    "retrospective": ["card-reasoning", "experience-synthesis"],
}

MODE_LABELS = {
    "evaluate": "Prepare Card evidence brief",
    "enhance": "Enhance writing",
    "recommend": "Recommend revisions",
    "storyboard": "Generate storyboard",
    "generate": "Generate prose",
    "update": "Update narrative state",
    "comparative": "Compare variants",
    "retrospective": "Synthesize Experience",
}


class UnavailableModeError(ValueError):
    def __init__(self, mode: str, mode_status: Mapping[str, Any]):
        self.mode = mode
        self.mode_status = dict(mode_status)
        reason = self.mode_status.get("reason") or "the required execution provider is unavailable"
        super().__init__(f"mode '{mode}' is unavailable: {reason}")


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def build_readiness(
    *,
    core_available: bool = True,
    provider_configured: bool = False,
    adapter_implemented: bool = False,
    provider_reachable: bool = False,
    provider_verified: bool = False,
    provider_id: str | None = None,
    adapter_id: str | None = None,
    model_id: str | None = None,
    checked_at: str | None = None,
) -> dict[str, Any]:
    """Build public, credential-free execution readiness.

    `provider-ready` requires a verified structured-inference canary. A configured
    URL, registry entry, open port, or health response is deliberately not enough.
    """
    if not core_available:
        state = "unavailable"
        provider_state = "unavailable"
        reason_code = "core_unavailable"
        message = "The deterministic Studio core is unavailable."
    elif provider_configured and adapter_implemented and provider_verified:
        state = "provider-ready"
        provider_state = "provider-ready"
        reason_code = "verified_structured_inference"
        message = "A compatible provider passed both Card-protocol and semantic-routing verification."
    elif provider_configured:
        state = "degraded"
        provider_state = "degraded"
        reason_code = "inference_probe_failed" if adapter_implemented else "adapter_not_implemented"
        message = "The AI provider is not verified; deterministic tools remain available."
    else:
        state = "deterministic"
        provider_state = "unavailable"
        reason_code = "provider_not_configured"
        message = "Deterministic evidence preparation is available. No model or Avatar runtime is connected."

    modes: dict[str, dict[str, Any]] = {}
    for mode in ALL_MODES:
        if mode == "evaluate" and core_available:
            modes[mode] = {
                "state": "deterministic",
                "available": True,
                "execution": "deterministic-scaffold",
                "semantic": False,
                "outputKind": "card-evidence-handoff-packet",
                "label": MODE_LABELS[mode],
                "requires": [],
                "reason": "No model or Avatar participates; output is a deterministic evidence scaffold.",
            }
        elif state == "provider-ready":
            modes[mode] = {
                "state": "provider-ready",
                "available": True,
                "execution": "verified-provider",
                "semantic": True,
                "outputKind": f"provider-{mode}-result",
                "label": MODE_LABELS[mode],
                "requires": MODE_REQUIREMENTS[mode],
                "reason": "Required provider capabilities were verified.",
            }
        else:
            modes[mode] = {
                "state": "degraded" if provider_configured and core_available else "unavailable",
                "available": False,
                "execution": None,
                "semantic": True,
                "outputKind": None,
                "label": MODE_LABELS[mode],
                "requires": MODE_REQUIREMENTS[mode],
                "reason": "Connect and verify a compatible model/Avatar provider to use this mode.",
            }

    return {
        "schemaVersion": "hapa.ai-readiness.v1",
        "nodeId": "hapa-wisdom-studio",
        "checkedAt": checked_at or _timestamp(),
        "state": state,
        "message": message,
        "knownStates": ["deterministic", "provider-ready", "degraded", "unavailable"],
        "core": {
            "available": core_available,
            "deterministicEngine": core_available,
            "cardCatalog": core_available,
            "causalityGraphStore": core_available,
        },
        "provider": {
            "state": provider_state,
            "providerId": provider_id,
            "adapterId": adapter_id,
            "modelId": model_id,
            "configured": provider_configured,
            "adapterImplemented": adapter_implemented,
            "reachable": provider_reachable,
            "compatible": provider_verified,
            "verified": provider_verified,
            "reasonCode": reason_code,
        },
        "operations": {
            "candidateDistillation": {
                "state": "deterministic" if core_available else "unavailable",
                "available": core_available,
                "semantic": False,
                "outputKind": "source-labeled-heuristic-candidates",
            },
            "causalityGraph": {
                "state": "deterministic" if core_available else "unavailable",
                "available": core_available,
                "semantic": False,
                "outputKind": "sealed-candidate-causality-graph" if core_available else None,
                "requires": [
                    "explicit-sealed-source-records",
                    "exact-evidence-anchor-references",
                    "project-version-hierarchy-bindings",
                    "story-object-selection-sync",
                ],
            },
            "semanticDistillation": {
                "state": "provider-ready" if state == "provider-ready" else ("degraded" if provider_configured else "unavailable"),
                "available": state == "provider-ready",
                "semantic": True,
                "requires": ["structured-generation", "semantic-distillation"],
            },
            "semanticCardRouting": {
                "state": "provider-ready" if state == "provider-ready" else ("degraded" if provider_configured else "unavailable"),
                "available": state == "provider-ready",
                "semantic": True,
                "outputKind": "sealed-semantic-card-route" if state == "provider-ready" else None,
                "requires": ["current-structured-inference-canary", "complete-card-catalog", "typed-card-gates"],
            },
            "avatarParticipation": {
                "state": "provider-ready" if state == "provider-ready" else ("degraded" if provider_configured else "unavailable"),
                "available": state == "provider-ready",
                "requires": ["verified-actor", "verified-provider-invocation"],
            },
        },
        "modes": modes,
        "truthBoundary": {
            "deterministic": "Chunking, heuristic candidates, source-span matching, explicit human Card-choice validation, and handoff packaging only; automatic word-overlap routing is disabled.",
            "provider": "No provider-backed claim is made unless bounded structured inference was verified.",
            "avatars": "Roster entries are role templates unless a run records verified runtime participants.",
            "authority": "Only an explicit human decision can accept or apply a revision.",
            "causalityGraph": "The deterministic store validates, diagnoses, replays, and selects explicit sealed causal inputs; it never infers causation from lexical order or promotes candidate analysis to canon.",
        },
    }


def current_readiness(env: Mapping[str, str] | None = None, *, core_available: bool = True) -> dict[str, Any]:
    values = env if env is not None else os.environ
    provider_id = values.get("HAPA_WISDOM_STUDIO_PROVIDER") or None
    provider_url = values.get("HAPA_WISDOM_STUDIO_PROVIDER_URL") or None
    return build_readiness(
        core_available=core_available,
        provider_configured=bool(provider_id or provider_url),
        adapter_implemented=False,
        provider_reachable=False,
        provider_verified=False,
        provider_id=provider_id,
    )


def require_mode(mode: str, readiness: Mapping[str, Any] | None = None) -> dict[str, Any]:
    value = dict(readiness or current_readiness())
    mode_status = value.get("modes", {}).get(mode)
    if not mode_status:
        raise ValueError(f"unsupported mode: {mode}")
    if not mode_status.get("available"):
        raise UnavailableModeError(mode, mode_status)
    return dict(mode_status)
