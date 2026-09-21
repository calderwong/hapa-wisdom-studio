from __future__ import annotations

import math
import re
from copy import deepcopy
from typing import Any, Iterable, Mapping

from .continuity_engine import ContinuityEngineStore
from .db import Database
from .dialogue_analysis import DialogueAnalysisStore
from .genre_contract import GenreContractStore
from .reader_effects import ReaderEffectStore
from .story import StoryStudio


WORD_RE = re.compile(r"[\w’'-]+", re.UNICODE)
SENTENCE_RE = re.compile(r"[^.!?]+[.!?]+|[^.!?]+$", re.MULTILINE)
METRIC_IDS = ("pacing", "attention", "emotion", "cognitive-load", "voice", "continuity")

AUTHORITY = {
    "mode": "read-only-diagnostic-projection",
    "qualityJudgment": "not-performed",
    "readerInternalStateInference": False,
    "canonMutationPerformed": False,
    "manuscriptMutationPerformed": False,
    "acceptedHeadMutationPerformed": False,
}


class DiagnosticHeatmapError(ValueError):
    def __init__(self, code: str, message: str, *, status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status

    def document(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": str(self)}


def _overlaps(left_start: int, left_end: int, right_start: int, right_end: int) -> bool:
    return max(left_start, right_start) < min(left_end, right_end)


def _table_exists(db: Database, name: str) -> bool:
    return db.one("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)) is not None


def _mean(values: Iterable[float]) -> float | None:
    items = [float(value) for value in values if isinstance(value, (int, float)) and not isinstance(value, bool)]
    return round(sum(items) / len(items), 4) if items else None


def _genre_family(genre_id: str | None) -> str:
    value = (genre_id or "").casefold()
    if any(token in value for token in ("suspense", "thriller", "mystery", "horror")):
        return "suspense"
    if any(token in value for token in ("literary", "experimental")):
        return "literary"
    if any(token in value for token in ("romance", "relationship")):
        return "romance"
    if any(token in value for token in ("fantasy", "science-fiction", "speculative", "adventure")):
        return "speculative"
    return "general"


BASELINES = {
    "suspense": {"sentenceWords": (8.0, 18.0), "complexityProxy": (0.28, 0.62)},
    "literary": {"sentenceWords": (10.0, 28.0), "complexityProxy": (0.32, 0.78)},
    "romance": {"sentenceWords": (9.0, 22.0), "complexityProxy": (0.28, 0.68)},
    "speculative": {"sentenceWords": (10.0, 26.0), "complexityProxy": (0.32, 0.74)},
    "general": {"sentenceWords": (8.0, 24.0), "complexityProxy": (0.25, 0.72)},
}


def _comparison(value: float, bounds: tuple[float, float]) -> str:
    if value < bounds[0]:
        return "below-navigation-range"
    if value > bounds[1]:
        return "above-navigation-range"
    return "within-navigation-range"


def _unknown(metric_id: str, caveat: str) -> dict[str, Any]:
    return {
        "metricId": metric_id,
        "state": "not-measured",
        "value": None,
        "displayValue": "Not measured",
        "confidence": None,
        "confidenceBasis": "no exact qualifying record",
        "baseline": None,
        "caveat": caveat,
        "evidenceRefs": [],
    }


class DiagnosticHeatmapProjection:
    """Read-only scene diagnostics that preserve each upstream evidence class."""

    def __init__(self, db: Database):
        self.db = db
        self.story = StoryStudio(db)

    def _genre(self, project_id: str, manuscript_version_id: str) -> dict[str, Any]:
        if not _table_exists(self.db, "genre_contract_revisions"):
            return {
                "state": "not-recorded",
                "genreId": None,
                "label": "No exact genre contract",
                "family": "general",
                "revisionId": None,
                "recordDigest": None,
            }
        contracts = GenreContractStore(self.db).list(
            project_id, manuscript_version_id=manuscript_version_id
        )["items"]
        if not contracts:
            return {
                "state": "not-recorded",
                "genreId": None,
                "label": "No exact genre contract",
                "family": "general",
                "revisionId": None,
                "recordDigest": None,
            }
        record = contracts[0]
        primary = record.get("genres", {}).get("primary", {})
        genre_id = primary.get("genreId")
        return {
            "state": "exact-proposed-contract",
            "genreId": genre_id,
            "label": primary.get("label") or genre_id or "Recorded genre",
            "family": _genre_family(genre_id),
            "revisionId": record.get("revisionId"),
            "recordDigest": record.get("recordDigest"),
        }

    def _reader_analyses(self, project_id: str, manuscript_version_id: str) -> list[dict[str, Any]]:
        if not _table_exists(self.db, "reader_effect_analysis_revisions"):
            return []
        return ReaderEffectStore(self.db).list_analyses(
            project_id, manuscript_version_id=manuscript_version_id
        )["items"]

    def _dialogue(self, project_id: str) -> dict[str, Any] | None:
        if not _table_exists(self.db, "dialogue_analysis_batches"):
            return None
        projection = DialogueAnalysisStore(self.db).projection(project_id)
        return projection if projection.get("batchCount", 0) else None

    def _continuity(self, project_id: str, manuscript_version_id: str) -> list[dict[str, Any]]:
        if not _table_exists(self.db, "continuity_revisions"):
            return []
        rows = self.db.all(
            """SELECT model_id FROM continuity_revisions revision
               WHERE project_id=? AND manuscript_version_id=?
                 AND sequence=(SELECT MAX(candidate.sequence) FROM continuity_revisions candidate WHERE candidate.model_id=revision.model_id)
               ORDER BY created_at DESC,model_id""",
            (project_id, manuscript_version_id),
        )
        store = ContinuityEngineStore(self.db)
        return [store.get(project_id, row["model_id"]) for row in rows]

    @staticmethod
    def _reader_cell(
        metric_id: str,
        kinds: set[str],
        unit: Mapping[str, Any],
        analyses: list[dict[str, Any]],
    ) -> dict[str, Any]:
        overlapping = [
            analysis
            for analysis in analyses
            if _overlaps(
                int(unit["startOffset"]),
                int(unit["endOffset"]),
                int(analysis["scope"]["startOffset"]),
                int(analysis["scope"]["endOffset"]),
            )
        ]
        targets = [
            (analysis, target)
            for analysis in overlapping
            for target in analysis.get("authorIntentTargets", [])
            if target.get("effectKind") in kinds
        ]
        observations = [
            (analysis, observation)
            for analysis in overlapping
            for observation in analysis.get("attributedReaderObservations", [])
            if observation.get("effectKind") in kinds
        ]
        human = [item for item in observations if item[1].get("participant", {}).get("participantType") == "human"]
        provider = [item for item in observations if item[1].get("participant", {}).get("participantType") == "provider-model"]
        refs = [
            {
                "analysisId": analysis.get("analysisId"),
                "revisionId": analysis.get("revisionId"),
                "recordDigest": analysis.get("recordDigest"),
                "targetId": observation.get("targetId"),
                "observationId": observation.get("observationId"),
                "truthStatus": observation.get("truthStatus"),
            }
            for analysis, observation in observations
        ]
        if human:
            confidence = _mean(observation.get("confidence") for _, observation in human)
            return {
                "metricId": metric_id,
                "state": "attributed-human-observation",
                "value": len(human),
                "displayValue": f"{len(human)} attributed human response{'s' if len(human) != 1 else ''}",
                "confidence": confidence,
                "confidenceBasis": "mean confidence declared on exact attributed responses",
                "baseline": None,
                "caveat": "Attributed self/task reports are not proof of hidden reader state or population response.",
                "evidenceRefs": refs,
            }
        if provider:
            return {
                "metricId": metric_id,
                "state": "provider-prediction-only",
                "value": len(provider),
                "displayValue": f"{len(provider)} model prediction{'s' if len(provider) != 1 else ''}",
                "confidence": _mean(observation.get("confidence") for _, observation in provider),
                "confidenceBasis": "provider-declared prediction confidence",
                "baseline": None,
                "caveat": "Model predictions are not empirical readership and do not establish Avatar participation.",
                "evidenceRefs": refs,
            }
        if targets:
            return {
                "metricId": metric_id,
                "state": "author-intent-only",
                "value": len(targets),
                "displayValue": f"{len(targets)} author-intent target{'s' if len(targets) != 1 else ''}",
                "confidence": None,
                "confidenceBasis": "no qualifying reader observation",
                "baseline": None,
                "caveat": "Intent is shown without claiming that a reader experienced the intended effect.",
                "evidenceRefs": [
                    {
                        "analysisId": analysis.get("analysisId"),
                        "revisionId": analysis.get("revisionId"),
                        "recordDigest": analysis.get("recordDigest"),
                        "targetId": target.get("targetId"),
                        "truthStatus": "author-intent",
                    }
                    for analysis, target in targets
                ],
            }
        return _unknown(
            metric_id,
            "No exact reader-effect intent or attributed observation covers this span; absence is not a zero effect.",
        )

    @staticmethod
    def _voice_cell(unit: Mapping[str, Any], dialogue: Mapping[str, Any] | None) -> dict[str, Any]:
        if not dialogue:
            return _unknown("voice", "No human-confirmed dialogue-attribution projection is recorded.")
        members: list[tuple[dict[str, Any], dict[str, Any]]] = []
        views_by_dialogue = {
            dialogue_id: view
            for view in dialogue.get("voiceViews", [])
            for dialogue_id in view.get("dialogueIds", [])
        }
        for item in dialogue.get("dialogues", []):
            view = views_by_dialogue.get(item.get("dialogueId"))
            if not view:
                continue
            if any(
                _overlaps(
                    int(unit["startOffset"]), int(unit["endOffset"]),
                    int(span.get("startOffset", -1)), int(span.get("endOffset", -1)),
                )
                for span in item.get("evidenceSpans", [])
            ):
                members.append((item, view))
        if not members:
            return _unknown(
                "voice",
                "No human-confirmed attributed dialogue overlaps this span; prose voice quality is not inferred.",
            )
        keys = sorted({view.get("voiceKey") for _, view in members if view.get("voiceKey")})
        return {
            "metricId": "voice",
            "state": "source-derived-human-confirmed-attribution",
            "value": len(members),
            "displayValue": f"{len(members)} attributed utterance{'s' if len(members) != 1 else ''} · {len(keys)} voice key{'s' if len(keys) != 1 else ''}",
            "confidence": 1.0,
            "confidenceBasis": "exact source spans plus human-confirmed speaker attribution",
            "baseline": None,
            "caveat": "Counts describe attributed dialogue coverage, not voice quality, consistency, or reader preference.",
            "evidenceRefs": [
                {"dialogueId": item.get("dialogueId"), "revisionId": item.get("revisionId"), "voiceKey": view.get("voiceKey"), "viewDigest": view.get("viewDigest")}
                for item, view in members
            ],
        }

    @staticmethod
    def _continuity_cell(unit: Mapping[str, Any], models: list[dict[str, Any]]) -> dict[str, Any]:
        covering = [
            model
            for model in models
            if any(
                _overlaps(
                    int(unit["startOffset"]), int(unit["endOffset"]),
                    int(span.get("startOffset", -1)), int(span.get("endOffset", -1)),
                )
                for span in model.get("sourceSpans", [])
            )
        ]
        if not covering:
            return _unknown(
                "continuity",
                "No exact continuity-model source coverage exists for this span; missing coverage is not a clean bill of health.",
            )
        tickets = [
            ticket
            for model in covering
            for ticket in model.get("tickets", [])
            if unit.get("unitId") in ticket.get("impact", {}).get("hierarchyUnitIds", [])
            or any(
                _overlaps(
                    int(unit["startOffset"]), int(unit["endOffset"]),
                    int(span.get("startOffset", -1)), int(span.get("endOffset", -1)),
                )
                for span in ticket.get("spanCitations", [])
            )
        ]
        return {
            "metricId": "continuity",
            "state": "recorded-findings" if tickets else "covered-no-recorded-finding",
            "value": len(tickets),
            "displayValue": f"{len(tickets)} recorded finding{'s' if len(tickets) != 1 else ''}",
            "confidence": 1.0,
            "confidenceBasis": "exact sealed continuity source coverage and deterministic finding records",
            "baseline": None,
            "caveat": "A zero is shown only for a covered span and means no recorded finding, not proof of continuity.",
            "evidenceRefs": [
                {"modelId": ticket.get("modelId"), "revisionId": ticket.get("modelRevisionId"), "ticketId": ticket.get("ticketId"), "findingClass": ticket.get("findingClass"), "severity": ticket.get("severity"), "ticketDigest": ticket.get("ticketDigest")}
                for ticket in tickets
            ],
        }

    def project(self, project_id: str) -> dict[str, Any]:
        project = self.story.get_project(project_id)
        if project is None:
            raise DiagnosticHeatmapError("diagnostic_project_unknown", "project was not found", status=404)
        version_id = project.get("current_manuscript_version_id")
        if not version_id:
            raise DiagnosticHeatmapError("diagnostic_source_missing", "project has no current manuscript", status=409)
        version = self.db.one(
            "SELECT id,content,content_digest FROM manuscript_versions WHERE id=? AND project_id=?",
            (version_id, project_id),
        )
        if version is None:
            raise DiagnosticHeatmapError("diagnostic_source_missing", "current manuscript version is unavailable", status=409)
        hierarchy = self.story.hierarchy_manifest(project_id, version_id)
        units = [item for item in hierarchy["units"] if item["type"] == "scene"]
        if not units:
            for fallback in ("chapter", "beat", "span", "book"):
                units = [item for item in hierarchy["units"] if item["type"] == fallback]
                if units:
                    break
        units.sort(key=lambda item: (int(item["startOffset"]), int(item["endOffset"]), item["unitId"]))
        genre = self._genre(project_id, version_id)
        reader = self._reader_analyses(project_id, version_id)
        dialogue = self._dialogue(project_id)
        continuity = self._continuity(project_id, version_id)
        bounds = BASELINES[genre["family"]]
        cells = []
        for unit in units:
            source = str(version["content"])[int(unit["startOffset"]):int(unit["endOffset"])]
            words = WORD_RE.findall(source)
            sentences = [item for item in SENTENCE_RE.findall(source) if WORD_RE.search(item)]
            mean_sentence = round(len(words) / max(len(sentences), 1), 2) if words else 0.0
            lexical_density = len({word.casefold() for word in words}) / max(len(words), 1)
            sentence_component = min(mean_sentence / 32.0, 1.0)
            complexity = round((lexical_density * 0.65) + (sentence_component * 0.35), 4)
            baseline_receipt = {
                "genreId": genre["genreId"],
                "genreFamily": genre["family"],
                "genreContractRevisionId": genre["revisionId"],
                "authority": "studio-authored-navigation-range-not-research-standard-or-quality-target",
            }
            pacing = {
                "metricId": "pacing",
                "state": "source-measured-proxy",
                "value": mean_sentence,
                "displayValue": f"{mean_sentence:.2f} words / sentence",
                "confidence": 1.0,
                "confidenceBasis": "deterministic Unicode source calculation",
                "baseline": {**baseline_receipt, "range": list(bounds["sentenceWords"]), "comparison": _comparison(mean_sentence, bounds["sentenceWords"])},
                "caveat": "Sentence length is a pacing navigation proxy, not a measurement of reader speed, tension, or quality.",
                "evidenceRefs": [{"hierarchyUnitId": unit["unitId"], "contentDigest": unit["contentDigest"], "wordCount": len(words), "sentenceCount": len(sentences)}],
            }
            cognitive = {
                "metricId": "cognitive-load",
                "state": "mechanical-complexity-proxy",
                "value": complexity,
                "displayValue": f"{complexity:.2f} text-complexity proxy",
                "confidence": 0.65,
                "confidenceBasis": "deterministic lexical-density and sentence-length heuristic",
                "baseline": {**baseline_receipt, "range": list(bounds["complexityProxy"]), "comparison": _comparison(complexity, bounds["complexityProxy"])},
                "caveat": "This proxy does not measure cognition, comprehension, accessibility, or reader effort.",
                "evidenceRefs": [{"hierarchyUnitId": unit["unitId"], "contentDigest": unit["contentDigest"], "lexicalDensity": round(lexical_density, 4), "meanSentenceWords": mean_sentence}],
            }
            metrics = {
                "pacing": pacing,
                "attention": self._reader_cell("attention", {"inference", "curiosity", "orientation"}, unit, reader),
                "emotion": self._reader_cell("emotion", {"emotion"}, unit, reader),
                "cognitive-load": cognitive,
                "voice": self._voice_cell(unit, dialogue),
                "continuity": self._continuity_cell(unit, continuity),
            }
            cells.append({
                "unitId": unit["unitId"],
                "unitType": unit["type"],
                "title": unit["title"],
                "ordinal": unit["ordinal"],
                "exactSpan": {
                    "projectId": project_id,
                    "manuscriptVersionId": version_id,
                    "manuscriptDigest": version["content_digest"],
                    "hierarchyManifestId": hierarchy["manifestId"],
                    "hierarchyProjectionDigest": hierarchy["projectionDigest"],
                    "hierarchyUnitId": unit["unitId"],
                    "startOffset": unit["startOffset"],
                    "endOffset": unit["endOffset"],
                    "contentDigest": unit["contentDigest"],
                },
                "metrics": metrics,
            })
        return {
            "schemaVersion": "hapa.diagnostic-heatmaps.v1",
            "projectId": project_id,
            "manuscriptVersionId": version_id,
            "manuscriptDigest": version["content_digest"],
            "hierarchyManifestId": hierarchy["manifestId"],
            "hierarchyProjectionDigest": hierarchy["projectionDigest"],
            "granularity": units[0]["type"] if units else None,
            "metricIds": list(METRIC_IDS),
            "genreBaseline": {
                **genre,
                "ranges": deepcopy(bounds),
                "authority": "studio-authored-navigation-range-not-research-standard-or-quality-target",
            },
            "sourceCoverage": {
                "unitCount": len(cells),
                "readerEffectAnalysisCount": len(reader),
                "dialogueProjectionRecorded": dialogue is not None,
                "continuityModelCount": len(continuity),
            },
            "cells": cells,
            "authority": deepcopy(AUTHORITY),
            "truthBoundary": "Each cell retains its own evidence class. Not measured is never rendered as zero; proxy values are not literary quality or hidden reader-state measurements.",
        }


__all__ = ["AUTHORITY", "DiagnosticHeatmapError", "DiagnosticHeatmapProjection", "METRIC_IDS"]
