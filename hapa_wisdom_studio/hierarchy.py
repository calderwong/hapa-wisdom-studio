from __future__ import annotations

import copy
import hashlib
import re
from collections import Counter, defaultdict
from typing import Any, Iterable, Mapping, Sequence

from .db import Database, json_dump, json_load, new_id, utc_now


HIERARCHY_SCHEMA_VERSION = "hapa.manuscript-hierarchy.v1"
HIERARCHY_PARSER_VERSION = "hapa-hierarchy-parser/1.0.0"
HIERARCHY_CORRECTION_SCHEMA_VERSION = "hapa.hierarchy-correction.v1"
UNIT_TYPES = ("book", "part", "chapter", "scene", "beat", "span")
CORRECTABLE_TYPES = {"scene", "beat", "span"}

STRUCTURAL_HEADING_RE = re.compile(
    r"(?im)^(?P<marks>#{1,6}\s*)?(?P<kind>book|part|chapter|prologue|epilogue)\b(?P<tail>[^\n]*)$"
)
SCENE_MARKER_RE = re.compile(
    r"(?im)^\s*(?:\*\s*\*\s*\*|#{3,}|-{3,}|#{1,6}\s+scene\b[^\n]*)\s*$"
)
PARAGRAPH_RE = re.compile(r"\S(?:.*?\S)?(?=\n[ \t]*\n|\Z)", re.DOTALL)
SENTENCE_END_RE = re.compile(r"[.!?](?:[\"'”’)]*)?(?=\s|\Z)")


class HierarchyError(ValueError):
    """A hierarchy request that cannot preserve a valid boundary projection."""


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _stable_unit_id(*parts: object, unit_type: str) -> str:
    material = "\x1f".join(str(part) for part in parts)
    return f"unit-{unit_type}-{_digest(material)[:20]}"


def _trim_bounds(content: str, start: int, end: int) -> tuple[int, int]:
    while start < end and content[start].isspace():
        start += 1
    while end > start and content[end - 1].isspace():
        end -= 1
    return start, end


def _word_count(value: str) -> int:
    return len(re.findall(r"\b\w+[’'-]?\w*\b", value, re.UNICODE))


def _plain_title(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().lstrip("#").strip())[:160]


def _meaningful_source(value: str) -> bool:
    without_structure = STRUCTURAL_HEADING_RE.sub("", value)
    without_markers = SCENE_MARKER_RE.sub("", without_structure)
    return bool(without_markers.strip())


def _node(
    unit_type: str,
    title: str,
    start: int,
    end: int,
    boundary_source: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        "type": unit_type,
        "title": title,
        "startOffset": start,
        "endOffset": end,
        "boundarySource": dict(boundary_source),
        "children": [],
    }


def _structural_tree(content: str, title: str) -> dict[str, Any]:
    root = _node("book", title or "Manuscript", 0, len(content), {"kind": "document"})
    stack: list[tuple[int, dict[str, Any]]] = []

    for match in STRUCTURAL_HEADING_RE.finditer(content):
        kind = match.group("kind").lower()
        unit_type = "part" if kind in {"book", "part"} else "chapter"
        level = 1 if unit_type == "part" else 2
        while stack and stack[-1][0] >= level:
            _, closing = stack.pop()
            closing["endOffset"] = match.start()
        parent = stack[-1][1] if stack else root
        heading = _plain_title(match.group(0))
        child = _node(
            unit_type,
            heading,
            match.start(),
            len(content),
            {
                "kind": "source-heading",
                "markerStartOffset": match.start(),
                "markerEndOffset": match.end(),
                "marker": match.group(0),
            },
        )
        parent["children"].append(child)
        stack.append((level, child))

    while stack:
        _, closing = stack.pop()
        closing["endOffset"] = len(content)
    return root


def _scene_ranges(content: str, start: int, end: int) -> list[tuple[int, int, dict[str, Any]]]:
    matches = list(SCENE_MARKER_RE.finditer(content, start, end))
    if not matches:
        return [(start, end, {"kind": "structural-container"})]
    result: list[tuple[int, int, dict[str, Any]]] = []
    cursor = start
    for match in matches:
        if _meaningful_source(content[cursor:match.start()]):
            result.append((cursor, match.start(), {"kind": "source-scene-break", "markerStartOffset": match.start(), "markerEndOffset": match.end(), "marker": match.group(0)}))
        cursor = match.end()
    if _meaningful_source(content[cursor:end]):
        result.append((cursor, end, {"kind": "structural-container"}))
    return result


def _add_beats_and_spans(content: str, scene: dict[str, Any]) -> None:
    scene_start = scene["startOffset"]
    scene_text = content[scene_start:scene["endOffset"]]
    beat_number = 0
    for match in PARAGRAPH_RE.finditer(scene_text):
        start, end = _trim_bounds(content, scene_start + match.start(), scene_start + match.end())
        if start >= end or not _meaningful_source(content[start:end]):
            continue
        beat_number += 1
        beat = _node(
            "beat",
            f"Beat {beat_number}",
            start,
            end,
            {"kind": "source-paragraph"},
        )
        scene["children"].append(beat)

        local = content[start:end]
        boundaries = [0]
        for sentence_end in SENTENCE_END_RE.finditer(local):
            boundaries.append(sentence_end.end())
        if boundaries[-1] != len(local):
            boundaries.append(len(local))
        span_number = 0
        for left, right in zip(boundaries, boundaries[1:]):
            span_start, span_end = _trim_bounds(content, start + left, start + right)
            if span_start >= span_end:
                continue
            span_number += 1
            beat["children"].append(_node(
                "span",
                f"Span {span_number}",
                span_start,
                span_end,
                {"kind": "source-sentence" if right < len(local) or local[right - 1:right] in ".!?" else "source-residue"},
            ))


def _add_scenes(content: str, structural: dict[str, Any]) -> None:
    structural_children = [
        child for child in structural["children"] if child["type"] in {"part", "chapter"}
    ]
    intervals: list[tuple[int, int]] = []
    if not structural_children:
        intervals.append((structural["startOffset"], structural["endOffset"]))
    else:
        cursor = structural["startOffset"]
        for child in sorted(structural_children, key=lambda item: item["startOffset"]):
            if cursor < child["startOffset"]:
                intervals.append((cursor, child["startOffset"]))
            _add_scenes(content, child)
            cursor = max(cursor, child["endOffset"])
        if cursor < structural["endOffset"]:
            intervals.append((cursor, structural["endOffset"]))

    scene_number = 0
    for interval_start, interval_end in intervals:
        if not _meaningful_source(content[interval_start:interval_end]):
            continue
        for start, end, source in _scene_ranges(content, interval_start, interval_end):
            start, end = _trim_bounds(content, start, end)
            if start >= end or not _meaningful_source(content[start:end]):
                continue
            scene_number += 1
            scene = _node(
                "scene",
                f"{structural['title']} · Scene {scene_number}",
                start,
                end,
                source,
            )
            structural["children"].append(scene)
            _add_beats_and_spans(content, scene)


def _finalize_tree(
    root: dict[str, Any],
    content: str,
    project_id: str,
    chunks: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    units: list[dict[str, Any]] = []

    def visit(
        node: dict[str, Any],
        parent_id: str | None,
        parent_path: list[str],
        ordinal: int,
        sibling_occurrence: int,
    ) -> None:
        start, end = int(node["startOffset"]), int(node["endOffset"])
        source = content[start:end]
        content_digest = _digest(source)
        normalized_title = re.sub(r"\s+", " ", node["title"].strip().lower())
        identity_title = "" if node["type"] == "book" else normalized_title
        unit_id = _stable_unit_id(
            project_id,
            node["type"],
            parent_id or "root",
            identity_title,
            content_digest,
            sibling_occurrence,
            unit_type=node["type"],
        )
        path = [*parent_path, unit_id]
        overlapping_chunks = [
            str(chunk["id"])
            for chunk in chunks
            if max(start, int(chunk["start_offset"])) < min(end, int(chunk["end_offset"]))
        ]
        unit = {
            "unitId": unit_id,
            "type": node["type"],
            "parentUnitId": parent_id,
            "ordinal": ordinal,
            "depth": len(parent_path),
            "path": path,
            "title": node["title"],
            "startOffset": start,
            "endOffset": end,
            "contentDigest": content_digest,
            "wordCount": _word_count(source),
            "sourceChunkIds": overlapping_chunks,
            "boundarySource": node["boundarySource"],
        }
        units.append(unit)
        counts: Counter[tuple[str, str, str]] = Counter()
        children = sorted(
            node["children"],
            key=lambda item: (item["startOffset"], item["endOffset"], UNIT_TYPES.index(item["type"])),
        )
        for child_ordinal, child in enumerate(children, start=1):
            child_source = content[child["startOffset"]:child["endOffset"]]
            signature = (
                child["type"],
                re.sub(r"\s+", " ", child["title"].strip().lower()),
                _digest(child_source),
            )
            counts[signature] += 1
            visit(child, unit_id, path, child_ordinal, counts[signature])

    visit(root, None, [], 1, 1)
    return units


def _boundary_records(units: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    fields = (
        "unitId", "type", "parentUnitId", "ordinal", "depth", "path", "title",
        "startOffset", "endOffset", "contentDigest", "wordCount", "sourceChunkIds", "boundarySource",
    )
    return [{field: copy.deepcopy(unit.get(field)) for field in fields} for unit in units]


def _projection_digest(units: Sequence[Mapping[str, Any]]) -> str:
    return _digest(json_dump(_boundary_records(units)))


def _counts(units: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    values = Counter(str(unit["type"]) for unit in units)
    return {unit_type: int(values.get(unit_type, 0)) for unit_type in UNIT_TYPES}


def parse_hierarchy(
    project_id: str,
    manuscript_version_id: str,
    manuscript_digest: str,
    content: str,
    title: str,
    chunks: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    tree = _structural_tree(content, title)
    _add_scenes(content, tree)
    units = _finalize_tree(tree, content, project_id, chunks)
    validate_units(units, len(content))
    return {
        "schemaVersion": HIERARCHY_SCHEMA_VERSION,
        "parserVersion": HIERARCHY_PARSER_VERSION,
        "projectId": project_id,
        "manuscriptVersionId": manuscript_version_id,
        "manuscriptDigest": manuscript_digest,
        "rootUnitId": units[0]["unitId"],
        "counts": _counts(units),
        "units": units,
        "boundaries": _boundary_records(units),
        "projectionDigest": _projection_digest(units),
    }


def _normalize_units(units: Sequence[Mapping[str, Any]], content_length: int) -> list[dict[str, Any]]:
    copied = {str(item["unitId"]): copy.deepcopy(dict(item)) for item in units}
    roots = [item for item in copied.values() if item.get("parentUnitId") is None]
    if len(roots) != 1 or roots[0].get("type") != "book":
        raise HierarchyError("hierarchy must contain exactly one root book")
    children: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in copied.values():
        parent_id = item.get("parentUnitId")
        if parent_id is not None:
            if parent_id not in copied:
                raise HierarchyError(f"unknown hierarchy parent: {parent_id}")
            children[str(parent_id)].append(item)

    ordered: list[dict[str, Any]] = []
    visiting: set[str] = set()

    def walk(item: dict[str, Any], path: list[str]) -> None:
        unit_id = str(item["unitId"])
        if unit_id in visiting:
            raise HierarchyError("hierarchy parent cycle detected")
        visiting.add(unit_id)
        item["depth"] = len(path)
        item["path"] = [*path, unit_id]
        ordered.append(item)
        siblings = sorted(
            children.get(unit_id, []),
            key=lambda child: (int(child["startOffset"]), int(child["endOffset"]), UNIT_TYPES.index(str(child["type"])), str(child["unitId"])),
        )
        for ordinal, child in enumerate(siblings, start=1):
            child["ordinal"] = ordinal
            walk(child, item["path"])
        visiting.remove(unit_id)

    roots[0]["ordinal"] = 1
    walk(roots[0], [])
    if len(ordered) != len(copied):
        raise HierarchyError("hierarchy contains unreachable units")
    validate_units(ordered, content_length)
    return ordered


def validate_units(units: Sequence[Mapping[str, Any]], content_length: int) -> None:
    if not units:
        raise HierarchyError("hierarchy has no units")
    by_id: dict[str, Mapping[str, Any]] = {}
    for unit in units:
        unit_id = str(unit.get("unitId", ""))
        if not unit_id or unit_id in by_id:
            raise HierarchyError(f"duplicate or empty hierarchy unit ID: {unit_id}")
        if unit.get("type") not in UNIT_TYPES:
            raise HierarchyError(f"unsupported hierarchy unit type: {unit.get('type')}")
        start, end = int(unit.get("startOffset", -1)), int(unit.get("endOffset", -1))
        if start < 0 or end <= start or end > content_length:
            raise HierarchyError(f"invalid hierarchy offsets for {unit_id}: {start}:{end}")
        by_id[unit_id] = unit
    roots = [unit for unit in units if unit.get("parentUnitId") is None]
    if len(roots) != 1 or roots[0].get("type") != "book":
        raise HierarchyError("hierarchy must contain exactly one root book")
    for unit in units:
        parent_id = unit.get("parentUnitId")
        if parent_id is None:
            continue
        parent = by_id.get(str(parent_id))
        if not parent:
            raise HierarchyError(f"unknown hierarchy parent: {parent_id}")
        if int(unit["startOffset"]) < int(parent["startOffset"]) or int(unit["endOffset"]) > int(parent["endOffset"]):
            raise HierarchyError(f"unit {unit['unitId']} crosses parent boundary")


class HierarchyStore:
    def __init__(self, db: Database):
        self.db = db

    @staticmethod
    def _row(row: Any) -> dict[str, Any] | None:
        return dict(row) if row else None

    def append_base_manifest(
        self,
        project_id: str,
        manuscript_version_id: str,
        manuscript_digest: str,
        content: str,
        title: str,
        chunks: Sequence[Mapping[str, Any]],
        actor_id: str,
        connection: Any,
    ) -> dict[str, Any]:
        existing = connection.execute(
            "SELECT * FROM hierarchy_manifests WHERE manuscript_version_id=?",
            (manuscript_version_id,),
        ).fetchone()
        if existing:
            return json_load(existing["base_manifest_json"], {})
        manifest_id = new_id("hierarchy")
        document = parse_hierarchy(
            project_id,
            manuscript_version_id,
            manuscript_digest,
            content,
            title,
            chunks,
        )
        document["manifestId"] = manifest_id
        now = utc_now()
        connection.execute(
            """INSERT INTO hierarchy_manifests(
               id,project_id,manuscript_version_id,schema_version,parser_version,source_digest,
               base_manifest_json,base_projection_digest,actor_id,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (
                manifest_id,
                project_id,
                manuscript_version_id,
                HIERARCHY_SCHEMA_VERSION,
                HIERARCHY_PARSER_VERSION,
                manuscript_digest,
                json_dump(document),
                document["projectionDigest"],
                actor_id,
                now,
            ),
        )
        self.db.append_event(
            "hierarchy.parsed",
            "hierarchy-manifest",
            manifest_id,
            {
                "projectId": project_id,
                "manuscriptVersionId": manuscript_version_id,
                "parserVersion": HIERARCHY_PARSER_VERSION,
                "projectionDigest": document["projectionDigest"],
                "counts": document["counts"],
            },
            actor_id=actor_id,
            connection=connection,
        )
        return document

    def _manifest_row(self, project_id: str, version_id: str | None = None, connection: Any | None = None) -> dict[str, Any]:
        cx = connection or self.db.connection
        if version_id:
            row = cx.execute(
                "SELECT * FROM hierarchy_manifests WHERE project_id=? AND manuscript_version_id=?",
                (project_id, version_id),
            ).fetchone()
        else:
            row = cx.execute(
                """SELECT h.* FROM projects p JOIN hierarchy_manifests h
                   ON h.manuscript_version_id=p.current_manuscript_version_id WHERE p.id=?""",
                (project_id,),
            ).fetchone()
        if not row:
            raise KeyError(version_id or project_id)
        return dict(row)

    def ensure_manifest(
        self,
        project_id: str,
        version_id: str | None = None,
        actor_id: str = "system:hierarchy-backfill",
    ) -> dict[str, Any]:
        """Idempotently append a base manifest for a pre-v3 manuscript version."""

        with self.db.transaction() as cx:
            resolved_version_id = version_id
            if not resolved_version_id:
                project = cx.execute(
                    "SELECT current_manuscript_version_id FROM projects WHERE id=?",
                    (project_id,),
                ).fetchone()
                if not project:
                    raise KeyError(project_id)
                resolved_version_id = project["current_manuscript_version_id"]
            if not resolved_version_id:
                raise ValueError("project has no manuscript version")
            existing = cx.execute(
                "SELECT * FROM hierarchy_manifests WHERE project_id=? AND manuscript_version_id=?",
                (project_id, resolved_version_id),
            ).fetchone()
            if existing:
                return dict(existing)
            version = cx.execute(
                """SELECT m.*,COALESCE(s.source_name,p.name,'Manuscript') AS hierarchy_title
                   FROM manuscript_versions m JOIN projects p ON p.id=m.project_id
                   LEFT JOIN source_documents s ON s.id=m.source_document_id
                   WHERE m.id=? AND m.project_id=?""",
                (resolved_version_id, project_id),
            ).fetchone()
            if not version:
                raise KeyError(resolved_version_id)
            chunks = [
                dict(row) for row in cx.execute(
                    "SELECT id,start_offset,end_offset FROM chunks WHERE manuscript_version_id=? ORDER BY ordinal",
                    (resolved_version_id,),
                ).fetchall()
            ]
            self.append_base_manifest(
                project_id,
                resolved_version_id,
                version["content_digest"],
                version["content"],
                version["hierarchy_title"],
                chunks,
                actor_id,
                cx,
            )
            row = cx.execute(
                "SELECT * FROM hierarchy_manifests WHERE project_id=? AND manuscript_version_id=?",
                (project_id, resolved_version_id),
            ).fetchone()
            if not row:
                raise HierarchyError("failed to append hierarchy manifest")
            return dict(row)

    def _correction_rows(self, manifest_id: str, connection: Any | None = None) -> list[dict[str, Any]]:
        cx = connection or self.db.connection
        return [
            dict(row) for row in cx.execute(
                "SELECT * FROM hierarchy_corrections WHERE manifest_id=? ORDER BY correction_number",
                (manifest_id,),
            ).fetchall()
        ]

    def _replay(
        self,
        manifest: Mapping[str, Any],
        corrections: Sequence[Mapping[str, Any]],
        content: str,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        base = json_load(str(manifest["base_manifest_json"]), {})
        units = _normalize_units(base.get("units", []), len(content))
        digest = _projection_digest(units)
        if digest != manifest["base_projection_digest"]:
            raise HierarchyError("base hierarchy projection digest mismatch")
        history: list[dict[str, Any]] = []
        previous_id: str | None = None
        for row in corrections:
            if row.get("parent_correction_id") != previous_id:
                raise HierarchyError("hierarchy correction chain is not linear")
            if row["before_digest"] != digest:
                raise HierarchyError(f"hierarchy correction {row['id']} before digest mismatch")
            payload = json_load(str(row["payload_json"]), {})
            units = self._apply_payload(units, payload, content)
            digest = _projection_digest(units)
            if row["after_digest"] != digest:
                raise HierarchyError(f"hierarchy correction {row['id']} after digest mismatch")
            history.append({
                "correctionId": row["id"],
                "correctionNumber": int(row["correction_number"]),
                "parentCorrectionId": row["parent_correction_id"],
                "operation": row["operation"],
                "request": payload.get("request", {}),
                "supersededUnitIds": payload.get("supersededUnitIds", []),
                "replacementUnits": payload.get("replacementUnits", []),
                "reason": row["reason"],
                "beforeDigest": row["before_digest"],
                "afterDigest": row["after_digest"],
                "actorId": row["actor_id"],
                "createdAt": row["created_at"],
            })
            previous_id = str(row["id"])
        return units, history

    def _apply_payload(
        self,
        units: Sequence[Mapping[str, Any]],
        payload: Mapping[str, Any],
        content: str,
    ) -> list[dict[str, Any]]:
        superseded = {str(value) for value in payload.get("supersededUnitIds", [])}
        replacements = [copy.deepcopy(dict(value)) for value in payload.get("replacementUnits", [])]
        if not superseded or not replacements:
            raise HierarchyError("correction payload is missing superseded or replacement units")
        current = [copy.deepcopy(dict(unit)) for unit in units]
        existing = {str(unit["unitId"]): unit for unit in current}
        missing = sorted(superseded - set(existing))
        if missing:
            raise HierarchyError(f"correction references inactive hierarchy units: {', '.join(missing)}")

        replacement_by_id = {str(unit["unitId"]): unit for unit in replacements}
        reparent = {str(key): str(value) for key, value in payload.get("reparent", {}).items()}
        result = [unit for unit in current if str(unit["unitId"]) not in superseded]
        for unit in result:
            unit_id = str(unit["unitId"])
            if unit_id in reparent:
                unit["parentUnitId"] = reparent[unit_id]
        result.extend(replacement_by_id.values())
        return _normalize_units(result, len(content))

    def inspect(self, project_id: str, version_id: str | None = None, include_history: bool = False) -> dict[str, Any]:
        self.ensure_manifest(project_id, version_id)
        manifest = self._manifest_row(project_id, version_id)
        version = self.db.one(
            "SELECT content,content_digest FROM manuscript_versions WHERE id=? AND project_id=?",
            (manifest["manuscript_version_id"], project_id),
        )
        if not version or version["content_digest"] != manifest["source_digest"]:
            raise HierarchyError("hierarchy source manuscript is missing or has a digest mismatch")
        corrections = self._correction_rows(manifest["id"])
        units, history = self._replay(manifest, corrections, version["content"])
        digest = _projection_digest(units)
        base = json_load(manifest["base_manifest_json"], {})
        response = {
            "ok": True,
            "schemaVersion": HIERARCHY_SCHEMA_VERSION,
            "parserVersion": manifest["parser_version"],
            "manifestId": manifest["id"],
            "projectId": project_id,
            "manuscriptVersionId": manifest["manuscript_version_id"],
            "manuscriptDigest": manifest["source_digest"],
            "rootUnitId": next(unit["unitId"] for unit in units if unit["parentUnitId"] is None),
            "revisionNumber": len(history) + 1,
            "currentCorrectionId": history[-1]["correctionId"] if history else None,
            "baseProjectionDigest": base["projectionDigest"],
            "projectionDigest": digest,
            "counts": _counts(units),
            "units": units,
            "boundaries": _boundary_records(units),
            "replay": {
                "verified": True,
                "baseDigestVerified": True,
                "correctionCount": len(history),
                "headDigest": digest,
            },
        }
        if include_history:
            response["corrections"] = history
        return response

    def _prepare_split(
        self,
        units: Sequence[Mapping[str, Any]],
        content: str,
        correction_id: str,
        request: Mapping[str, Any],
    ) -> dict[str, Any]:
        unit_id = str(request.get("unitId", ""))
        by_id = {str(unit["unitId"]): unit for unit in units}
        target = by_id.get(unit_id)
        if not target:
            raise HierarchyError(f"unknown or inactive hierarchy unit: {unit_id}")
        if target["type"] not in CORRECTABLE_TYPES:
            raise HierarchyError("manual split supports scene, beat, or span units")
        if "offset" not in request:
            raise HierarchyError("split correction requires offset")
        offset = int(request["offset"])
        basis = str(request.get("offsetBasis", "unit-relative"))
        if basis == "unit-relative":
            offset += int(target["startOffset"])
        elif basis != "manuscript":
            raise HierarchyError("offsetBasis must be unit-relative or manuscript")
        start, end = int(target["startOffset"]), int(target["endOffset"])
        if offset <= start or offset >= end:
            raise HierarchyError("split offset must fall strictly inside the target unit")
        left_start, left_end = _trim_bounds(content, start, offset)
        right_start, right_end = _trim_bounds(content, offset, end)
        if left_start >= left_end or right_start >= right_end:
            raise HierarchyError("split must leave non-empty source on both sides")

        direct_children = [unit for unit in units if unit.get("parentUnitId") == unit_id]
        crossing = [
            child["unitId"] for child in direct_children
            if int(child["startOffset"]) < offset < int(child["endOffset"])
        ]
        if crossing:
            raise HierarchyError(
                "split crosses child boundaries; choose a boundary between children: " + ", ".join(crossing)
            )
        parent_id = target.get("parentUnitId")
        replacement_units: list[dict[str, Any]] = []
        for suffix, part_start, part_end, title_suffix in (
            ("left", left_start, left_end, "1"),
            ("right", right_start, right_end, "2"),
        ):
            replacement_id = _stable_unit_id(
                correction_id,
                "split",
                unit_id,
                suffix,
                part_start,
                part_end,
                _digest(content[part_start:part_end]),
                unit_type=str(target["type"]),
            )
            replacement_units.append({
                **copy.deepcopy(dict(target)),
                "unitId": replacement_id,
                "parentUnitId": parent_id,
                "title": f"{target['title']} ({title_suffix})",
                "startOffset": part_start,
                "endOffset": part_end,
                "contentDigest": _digest(content[part_start:part_end]),
                "wordCount": _word_count(content[part_start:part_end]),
                "boundarySource": {
                    "kind": "manual-split",
                    "correctionId": correction_id,
                    "sourceUnitId": unit_id,
                    "splitOffset": offset,
                },
            })
        left_id, right_id = (unit["unitId"] for unit in replacement_units)
        reparent: dict[str, str] = {}
        for child in direct_children:
            if int(child["endOffset"]) <= offset:
                reparent[str(child["unitId"])] = left_id
            elif int(child["startOffset"]) >= offset:
                reparent[str(child["unitId"])] = right_id
        return {
            "schemaVersion": HIERARCHY_CORRECTION_SCHEMA_VERSION,
            "operation": "split",
            "request": {
                "unitId": unit_id,
                "offset": int(request["offset"]),
                "offsetBasis": basis,
                "resolvedManuscriptOffset": offset,
            },
            "supersededUnitIds": [unit_id],
            "replacementUnits": replacement_units,
            "reparent": reparent,
        }

    def _prepare_merge(
        self,
        units: Sequence[Mapping[str, Any]],
        content: str,
        correction_id: str,
        request: Mapping[str, Any],
    ) -> dict[str, Any]:
        requested_ids = [str(value) for value in request.get("unitIds", [])]
        if len(requested_ids) < 2 or len(set(requested_ids)) != len(requested_ids):
            raise HierarchyError("merge correction requires at least two distinct unitIds")
        by_id = {str(unit["unitId"]): unit for unit in units}
        missing = [unit_id for unit_id in requested_ids if unit_id not in by_id]
        if missing:
            raise HierarchyError(f"unknown or inactive hierarchy units: {', '.join(missing)}")
        targets = sorted((by_id[unit_id] for unit_id in requested_ids), key=lambda unit: int(unit["startOffset"]))
        unit_types = {str(unit["type"]) for unit in targets}
        parent_ids = {unit.get("parentUnitId") for unit in targets}
        if len(unit_types) != 1 or not unit_types.issubset(CORRECTABLE_TYPES):
            raise HierarchyError("merge supports units of one shared scene, beat, or span type")
        if len(parent_ids) != 1:
            raise HierarchyError("merged units must share one parent")
        unit_type = str(targets[0]["type"])
        parent_id = targets[0].get("parentUnitId")
        siblings = sorted(
            [unit for unit in units if unit.get("parentUnitId") == parent_id and unit.get("type") == unit_type],
            key=lambda unit: int(unit["startOffset"]),
        )
        sibling_positions = {str(unit["unitId"]): index for index, unit in enumerate(siblings)}
        positions = sorted(sibling_positions[unit_id] for unit_id in requested_ids)
        if positions != list(range(positions[0], positions[-1] + 1)):
            raise HierarchyError("merged units must be adjacent siblings")
        start, end = int(targets[0]["startOffset"]), int(targets[-1]["endOffset"])
        merged_id = _stable_unit_id(
            correction_id,
            "merge",
            *[unit["unitId"] for unit in targets],
            start,
            end,
            _digest(content[start:end]),
            unit_type=unit_type,
        )
        replacement = {
            **copy.deepcopy(dict(targets[0])),
            "unitId": merged_id,
            "parentUnitId": parent_id,
            "title": str(request.get("title") or f"{targets[0]['title']} + {targets[-1]['title']}"),
            "startOffset": start,
            "endOffset": end,
            "contentDigest": _digest(content[start:end]),
            "wordCount": _word_count(content[start:end]),
            "sourceChunkIds": sorted({chunk_id for unit in targets for chunk_id in unit.get("sourceChunkIds", [])}),
            "boundarySource": {
                "kind": "manual-merge",
                "correctionId": correction_id,
                "sourceUnitIds": [unit["unitId"] for unit in targets],
            },
        }
        target_ids = {str(unit["unitId"]) for unit in targets}
        reparent = {
            str(unit["unitId"]): merged_id
            for unit in units
            if unit.get("parentUnitId") in target_ids
        }
        return {
            "schemaVersion": HIERARCHY_CORRECTION_SCHEMA_VERSION,
            "operation": "merge",
            "request": {
                "unitIds": [unit["unitId"] for unit in targets],
                "title": request.get("title"),
            },
            "supersededUnitIds": [unit["unitId"] for unit in targets],
            "replacementUnits": [replacement],
            "reparent": reparent,
        }

    def append_correction(
        self,
        project_id: str,
        request: Mapping[str, Any],
        actor_id: str = "human",
    ) -> dict[str, Any]:
        operation = str(request.get("operation", "")).strip().lower()
        if operation not in {"split", "merge"}:
            raise HierarchyError("hierarchy correction operation must be split or merge")
        version_id = str(request.get("manuscriptVersionId") or "") or None
        self.ensure_manifest(project_id, version_id)
        reason = str(request.get("reason", "Manual boundary correction")).strip()
        if not reason:
            raise HierarchyError("hierarchy correction reason is required")
        with self.db.transaction() as cx:
            manifest = self._manifest_row(project_id, version_id, cx)
            version = cx.execute(
                "SELECT content,content_digest FROM manuscript_versions WHERE id=? AND project_id=?",
                (manifest["manuscript_version_id"], project_id),
            ).fetchone()
            if not version or version["content_digest"] != manifest["source_digest"]:
                raise HierarchyError("hierarchy source manuscript is missing or has a digest mismatch")
            corrections = self._correction_rows(manifest["id"], cx)
            units, _ = self._replay(manifest, corrections, version["content"])
            before_digest = _projection_digest(units)
            expected = request.get("expectedProjectionDigest")
            if expected and expected != before_digest:
                raise HierarchyError("stale hierarchy projection; reload boundaries before correcting")
            correction_id = new_id("hiercorr")
            if operation == "split":
                payload = self._prepare_split(units, version["content"], correction_id, request)
            else:
                payload = self._prepare_merge(units, version["content"], correction_id, request)
            revised = self._apply_payload(units, payload, version["content"])
            after_digest = _projection_digest(revised)
            parent_id = corrections[-1]["id"] if corrections else None
            correction_number = len(corrections) + 1
            now = utc_now()
            cx.execute(
                """INSERT INTO hierarchy_corrections(
                   id,manifest_id,correction_number,parent_correction_id,operation,payload_json,reason,
                   before_digest,after_digest,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    correction_id,
                    manifest["id"],
                    correction_number,
                    parent_id,
                    operation,
                    json_dump(payload),
                    reason,
                    before_digest,
                    after_digest,
                    actor_id,
                    now,
                ),
            )
            self.db.append_event(
                "hierarchy.corrected",
                "hierarchy-manifest",
                manifest["id"],
                {
                    "correctionId": correction_id,
                    "correctionNumber": correction_number,
                    "operation": operation,
                    "supersededUnitIds": payload["supersededUnitIds"],
                    "replacementUnitIds": [unit["unitId"] for unit in payload["replacementUnits"]],
                    "beforeDigest": before_digest,
                    "afterDigest": after_digest,
                    "reason": reason,
                },
                actor_id=actor_id,
                causation_id=parent_id,
                connection=cx,
            )
        result = self.inspect(project_id, manifest["manuscript_version_id"], include_history=True)
        result["appendedCorrection"] = result["corrections"][-1]
        return result
