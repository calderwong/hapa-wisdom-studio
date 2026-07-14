from __future__ import annotations

import hashlib
import os
import re
import stat
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any

from .cards import CardCatalog, digest_text
from .db import Database, json_dump, json_load, new_id, utc_now
from .distillation_store import SemanticDistillationStore
from .hierarchy import HierarchyStore
from .storyboard import StoryboardStore


CHAPTER_RE = re.compile(r"(?im)^(?:#{1,3}\s*)?(?:chapter|book|part|prologue|epilogue)\b[^\n]*$")
SCENE_BREAK_RE = re.compile(r"(?m)^\s*(?:\*\s*\*\s*\*|#{3,}|-{3,})\s*$")
NAME_RE = re.compile(r"\b(?:[A-Z][a-z]{2,})(?:\s+[A-Z][a-z]{2,}){0,2}\b")
SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")
TEMPORAL_RE = re.compile(
    r"\b(?:before|after|later|earlier|yesterday|today|tomorrow|dawn|morning|noon|evening|night|"
    r"spring|summer|autumn|winter|monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    r"\d{1,2}:\d{2}|\d{4})\b",
    re.IGNORECASE,
)

MAX_INGEST_BYTES = 16 * 1024 * 1024
MAX_SOURCE_NAME_CHARACTERS = 255
INGEST_SUFFIXES = {".txt", ".md", ".markdown"}

COMMON_CAPITALIZED = {
    "The", "This", "That", "There", "Then", "When", "Where", "What", "Why", "How",
    "Chapter", "Book", "Part", "Prologue", "Epilogue", "And", "But", "For", "Not", "Yes",
    "No", "His", "Her", "Their", "They", "She", "He", "It", "We", "You", "I", "A", "An",
    "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday",
}


def slug(value: str) -> str:
    result = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return result[:80] or "untitled"


def word_count(text: str) -> int:
    return len(re.findall(r"\b\w+[’'-]?\w*\b", text, re.UNICODE))


def validate_source_name(value: Any) -> str:
    """Return one bounded display basename, never a path or URI."""

    if not isinstance(value, str):
        raise ValueError("sourceName must be a bounded manuscript base name")
    name = value.strip()
    if not name or name != value or len(name) > MAX_SOURCE_NAME_CHARACTERS:
        raise ValueError("sourceName must be a bounded manuscript base name")
    if name in {".", ".."} or any(character in name for character in "/\\:<>'\"|?*"):
        raise ValueError("sourceName must be a bounded manuscript base name")
    if any(unicodedata.category(character) in {"Cc", "Cf"} for character in name):
        raise ValueError("sourceName must be a bounded manuscript base name")
    if Path(name).name != name or Path(name).suffix.lower() not in INGEST_SUFFIXES:
        raise ValueError("sourceName must be a .txt, .md, or .markdown base name")
    return name


def first_sentence(text: str, limit: int = 280) -> str:
    clean = " ".join(text.strip().split())
    if not clean:
        return ""
    return SENTENCE_RE.split(clean, maxsplit=1)[0][:limit]


def last_sentence(text: str, limit: int = 280) -> str:
    clean = " ".join(text.strip().split())
    if not clean:
        return ""
    return SENTENCE_RE.split(clean)[-1][-limit:]


class StoryStudio:
    def __init__(self, db: Database):
        self.db = db
        self.cards = CardCatalog(db)
        self.hierarchies = HierarchyStore(db)
        self.storyboards = StoryboardStore(db)
        self.semantic_distillations = SemanticDistillationStore(db)

    def semantic_candidate_queue(self, project_id: str, **filters: Any) -> dict[str, Any]:
        return self.semantic_distillations.queue(project_id, **filters)

    def get_semantic_candidate(
        self,
        project_id: str,
        revision_id: str,
        include_history: bool = True,
    ) -> dict[str, Any] | None:
        return self.semantic_distillations.get_candidate(
            project_id,
            revision_id,
            include_history=include_history,
        )

    def review_semantic_candidate(
        self,
        project_id: str,
        revision_id: str,
        decision: str,
        rationale: str,
        actor_id: str = "human:operator",
        expected_decision_id: str | None = None,
    ) -> dict[str, Any]:
        return self.semantic_distillations.review(
            project_id,
            revision_id,
            decision,
            rationale,
            actor_id,
            expected_decision_id,
        )

    def replay_semantic_distillation(self, batch_id: str) -> dict[str, Any]:
        return self.semantic_distillations.replay(batch_id)

    def recover_semantic_distillations(self, project_id: str) -> dict[str, Any]:
        return self.semantic_distillations.recover(project_id)

    def create_story_artifact(
        self,
        project_id: str,
        artifact_type: str,
        stable_key: str,
        payload: dict[str, Any],
        **options: Any,
    ) -> dict[str, Any]:
        """Create one stable Storyboard, Scene Card, or Beat identity."""

        return self.storyboards.create(
            project_id,
            artifact_type,
            stable_key,
            payload,
            **options,
        )

    def create_storyboard(
        self,
        project_id: str,
        stable_key: str,
        payload: dict[str, Any],
        **options: Any,
    ) -> dict[str, Any]:
        return self.create_story_artifact(
            project_id, "storyboard", stable_key, payload, **options
        )

    def create_scene_card(
        self,
        project_id: str,
        stable_key: str,
        payload: dict[str, Any],
        **options: Any,
    ) -> dict[str, Any]:
        return self.create_story_artifact(
            project_id, "scene-card", stable_key, payload, **options
        )

    def create_beat(
        self,
        project_id: str,
        stable_key: str,
        payload: dict[str, Any],
        **options: Any,
    ) -> dict[str, Any]:
        return self.create_story_artifact(
            project_id, "beat", stable_key, payload, **options
        )

    def list_story_artifacts(
        self,
        project_id: str,
        artifact_type: str | None = None,
        decision_state: str | None = None,
        alternative_group_id: str | None = None,
    ) -> dict[str, Any]:
        return self.storyboards.list(
            project_id, artifact_type, decision_state, alternative_group_id
        )

    def get_story_artifact(
        self,
        project_id: str,
        artifact_id: str,
        revision_number: int | None = None,
        include_history: bool = False,
    ) -> dict[str, Any] | None:
        return self.storyboards.get(
            project_id, artifact_id, revision_number, include_history
        )

    def revise_story_artifact(
        self,
        project_id: str,
        artifact_id: str,
        expected_parent_revision_id: str,
        **options: Any,
    ) -> dict[str, Any]:
        return self.storyboards.revise(
            project_id,
            artifact_id,
            expected_parent_revision_id,
            **options,
        )

    def recover_storyboard_store(
        self,
        project_id: str,
        repair: bool = False,
        actor_id: str = "system:storyboard-recovery",
    ) -> dict[str, Any]:
        return self.storyboards.recover(project_id, repair, actor_id)

    def rebuild_storyboard_projection(
        self,
        project_id: str,
        actor_id: str = "system:storyboard-recovery",
    ) -> dict[str, Any]:
        return self.storyboards.recover(project_id, True, actor_id)

    def create_project(
        self,
        name: str,
        kind: str = "novel",
        constitution: dict[str, Any] | None = None,
        actor_id: str = "human",
    ) -> dict[str, Any]:
        project_id = new_id("project")
        now = utc_now()
        defaults = {
            "premise": "",
            "intendedAudience": "",
            "genreContract": "",
            "desiredReaderExperience": [],
            "authorialValues": [],
            "thematicAims": [],
            "voiceAndStyleInvariants": [],
            "canonConstraints": [],
            "representationAndEthicalConstraints": [],
            "formatAndLengthConstraints": {},
            "nonGoals": [],
            "finalAuthority": {"type": "human", "id": actor_id},
        }
        defaults.update(constitution or {})
        with self.db.transaction() as cx:
            cx.execute(
                "INSERT INTO projects(id,name,kind,status,constitution_json,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
                (project_id, name.strip(), kind, "active", json_dump(defaults), now, now),
            )
            self.db.append_event(
                "project.created", "project", project_id,
                {"name": name, "kind": kind, "constitutionDigest": digest_text(json_dump(defaults))},
                actor_id=actor_id, connection=cx,
            )
        return self.get_project(project_id) or {}

    def list_projects(self) -> list[dict[str, Any]]:
        rows = self.db.all(
            """SELECT p.*,
               (SELECT COUNT(*) FROM manuscript_versions m WHERE m.project_id=p.id) AS version_count,
               (SELECT COUNT(*) FROM story_objects o WHERE o.project_id=p.id) AS object_count,
               (SELECT COUNT(*) FROM analysis_runs r WHERE r.project_id=p.id) AS run_count
               FROM projects p ORDER BY p.updated_at DESC"""
        )
        for row in rows:
            row["constitution"] = json_load(row.pop("constitution_json"), {})
        return rows

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        row = self.db.one("SELECT * FROM projects WHERE id=?", (project_id,))
        if not row:
            return None
        row["constitution"] = json_load(row.pop("constitution_json"), {})
        return row

    def update_constitution(self, project_id: str, patch: dict[str, Any], actor_id: str = "human") -> dict[str, Any]:
        project = self.get_project(project_id)
        if not project:
            raise KeyError(project_id)
        constitution = project["constitution"]
        constitution.update(patch)
        now = utc_now()
        with self.db.transaction() as cx:
            cx.execute(
                "UPDATE projects SET constitution_json=?, updated_at=? WHERE id=?",
                (json_dump(constitution), now, project_id),
            )
            self.db.append_event(
                "project.constitution-amended", "project", project_id,
                {"patch": patch, "constitutionDigest": digest_text(json_dump(constitution))},
                actor_id=actor_id, connection=cx,
            )
        return self.get_project(project_id) or {}

    def ingest_file(self, project_id: str, path: str | Path, actor_id: str = "human") -> dict[str, Any]:
        source = Path(path).expanduser()
        source_name = validate_source_name(source.name)
        if source.suffix.lower() not in INGEST_SUFFIXES:
            raise ValueError("MVP ingestion accepts UTF-8 plain text and Markdown; conversion adapters are planned")
        descriptor: int | None = None
        try:
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
            descriptor = os.open(source, flags)
            metadata = os.fstat(descriptor)
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > MAX_INGEST_BYTES:
                raise ValueError("local manuscript input must be one bounded regular file")
            with os.fdopen(descriptor, "rb", closefd=True) as handle:
                descriptor = None
                encoded = handle.read(MAX_INGEST_BYTES + 1)
            if len(encoded) > MAX_INGEST_BYTES:
                raise ValueError("local manuscript input exceeds the bounded size limit")
            content = encoded.decode("utf-8", errors="strict")
            source_path = str(source.resolve(strict=True))
        except (OSError, UnicodeDecodeError) as error:
            raise ValueError("local manuscript input must be a readable UTF-8 regular non-symlink file") from error
        finally:
            if descriptor is not None:
                os.close(descriptor)
        return self.ingest_text(project_id, content, source_name, source_path, actor_id)

    def ingest_text(
        self,
        project_id: str,
        content: str,
        source_name: str = "pasted-writing.md",
        source_path: str | None = None,
        actor_id: str = "human",
        branch_name: str = "main",
        change_summary: str = "Source import",
    ) -> dict[str, Any]:
        if not self.get_project(project_id):
            raise KeyError(project_id)
        source_name = validate_source_name(source_name)
        if not content.strip():
            raise ValueError("writing content is empty")
        content_bytes = content.encode("utf-8")
        if len(content_bytes) > MAX_INGEST_BYTES:
            raise ValueError("writing content exceeds the bounded size limit")
        content_digest = hashlib.sha256(content_bytes).hexdigest()
        document_id = new_id("doc")
        version_id = new_id("msv")
        now = utc_now()
        chunks = [
            {**item, "id": new_id("chunk")}
            for item in self.split_chunks(content)
        ]
        with self.db.transaction() as cx:
            cx.execute(
                """INSERT INTO source_documents(
                   id,project_id,source_name,media_type,source_path,content_digest,byte_count,word_count,imported_by,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (document_id, project_id, source_name, "text/markdown" if source_name.lower().endswith((".md", ".markdown")) else "text/plain",
                 source_path, content_digest, len(content_bytes), word_count(content), actor_id, now),
            )
            current = cx.execute("SELECT current_manuscript_version_id FROM projects WHERE id=?", (project_id,)).fetchone()[0]
            cx.execute(
                """INSERT INTO manuscript_versions(
                   id,project_id,parent_version_id,source_document_id,branch_name,content,content_digest,
                   word_count,change_summary,created_by,accepted,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (version_id, project_id, current, document_id, branch_name, content, content_digest,
                 word_count(content), change_summary, actor_id, 1, now),
            )
            for item in chunks:
                cx.execute(
                    """INSERT INTO chunks(
                       id,project_id,manuscript_version_id,ordinal,unit_type,title,content,content_digest,
                       start_offset,end_offset,word_count,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (item["id"], project_id, version_id, item["ordinal"], item["unitType"], item["title"],
                     item["content"], digest_text(item["content"]), item["startOffset"], item["endOffset"],
                     word_count(item["content"]), now),
                )
            hierarchy = self.hierarchies.append_base_manifest(
                project_id,
                version_id,
                content_digest,
                content,
                source_name,
                [
                    {
                        "id": item["id"],
                        "start_offset": item["startOffset"],
                        "end_offset": item["endOffset"],
                    }
                    for item in chunks
                ],
                actor_id,
                cx,
            )
            cx.execute(
                "UPDATE projects SET current_manuscript_version_id=?, updated_at=? WHERE id=?",
                (version_id, now, project_id),
            )
            self.db.append_event(
                "manuscript.imported", "project", project_id,
                {"documentId": document_id, "versionId": version_id, "contentDigest": content_digest,
                 "wordCount": word_count(content), "chunkCount": len(chunks), "sourceName": source_name,
                 "hierarchyManifestId": hierarchy["manifestId"],
                 "hierarchyProjectionDigest": hierarchy["projectionDigest"]},
                actor_id=actor_id, connection=cx,
            )
        return {
            "projectId": project_id,
            "documentId": document_id,
            "manuscriptVersionId": version_id,
            "contentDigest": content_digest,
            "wordCount": word_count(content),
            "chunkCount": len(chunks),
            "hierarchyManifestId": hierarchy["manifestId"],
            "hierarchyProjectionDigest": hierarchy["projectionDigest"],
            "hierarchyCounts": hierarchy["counts"],
        }

    def split_chunks(self, content: str, max_chars: int = 9000) -> list[dict[str, Any]]:
        starts = [match.start() for match in CHAPTER_RE.finditer(content)]
        if not starts:
            starts = [0]
        elif starts[0] != 0 and content[:starts[0]].strip():
            starts.insert(0, 0)
        starts.append(len(content))
        raw: list[tuple[int, int, str]] = []
        for index in range(len(starts) - 1):
            start, end = starts[index], starts[index + 1]
            block = content[start:end]
            if len(block) <= max_chars:
                raw.append((start, end, block))
                continue
            cursor = start
            pieces = re.split(r"(?m)(?=^\s*(?:\*\s*\*\s*\*|#{3,}|-{3,})\s*$)|\n{3,}", block)
            buffer = ""
            buffer_start = cursor
            for piece in pieces:
                if buffer and len(buffer) + len(piece) > max_chars:
                    raw.append((buffer_start, buffer_start + len(buffer), buffer))
                    buffer_start += len(buffer)
                    buffer = ""
                buffer += piece
            if buffer.strip():
                raw.append((buffer_start, min(end, buffer_start + len(buffer)), buffer))
        chunks: list[dict[str, Any]] = []
        for ordinal, (start, end, block) in enumerate(raw, start=1):
            heading = CHAPTER_RE.search(block[:300])
            title = heading.group(0).strip().lstrip("# ") if heading else f"Scene {ordinal}"
            chunks.append({
                "ordinal": ordinal,
                "unitType": "chapter" if heading else "scene",
                "title": title[:160],
                "content": block,
                "startOffset": start,
                "endOffset": end,
            })
        return chunks

    def _append_story_object(
        self,
        project_id: str,
        object_type: str,
        stable_key: str,
        payload: dict[str, Any],
        source_refs: list[dict[str, Any]],
        truth_status: str,
        confidence: float | None,
        actor_id: str,
        derived_by: str,
        connection: Any,
    ) -> tuple[str, bool]:
        current = connection.execute(
            "SELECT * FROM story_objects WHERE project_id=? AND object_type=? AND stable_key=?",
            (project_id, object_type, stable_key),
        ).fetchone()
        now = utc_now()
        if current:
            prior = connection.execute(
                "SELECT * FROM story_object_revisions WHERE id=?", (current["current_revision_id"],)
            ).fetchone()
            if prior and digest_text(prior["payload_json"]) == digest_text(json_dump(payload)):
                return current["id"], False
            revision_number = int(prior["revision_number"] if prior else 0) + 1
            object_id = current["id"]
            parent = current["current_revision_id"]
        else:
            object_id = new_id(object_type.replace("_", "-"))
            revision_number = 1
            parent = None
            connection.execute(
                "INSERT INTO story_objects(id,project_id,object_type,stable_key,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                (object_id, project_id, object_type, stable_key, now, now),
            )
        revision_id = new_id("objrev")
        connection.execute(
            """INSERT INTO story_object_revisions(
               id,story_object_id,revision_number,parent_revision_id,payload_json,source_refs_json,
               truth_status,confidence,derived_by,actor_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (revision_id, object_id, revision_number, parent, json_dump(payload), json_dump(source_refs),
             truth_status, confidence, derived_by, actor_id, now),
        )
        connection.execute(
            "UPDATE story_objects SET current_revision_id=?, updated_at=? WHERE id=?",
            (revision_id, now, object_id),
        )
        self.db.append_event(
            "story-object.created" if revision_number == 1 else "story-object.revised",
            object_type, object_id,
            {"revisionId": revision_id, "truthStatus": truth_status, "sourceRefs": source_refs},
            actor_id=actor_id, connection=connection,
        )
        return object_id, True

    def distill(self, project_id: str, version_id: str | None = None, actor_id: str = "distiller") -> dict[str, Any]:
        project = self.get_project(project_id)
        if not project:
            raise KeyError(project_id)
        version_id = version_id or project.get("current_manuscript_version_id")
        if not version_id:
            raise ValueError("project has no manuscript version")
        version = self.db.one("SELECT * FROM manuscript_versions WHERE id=? AND project_id=?", (version_id, project_id))
        if not version:
            raise KeyError(version_id)
        chunks = self.db.all("SELECT * FROM chunks WHERE manuscript_version_id=? ORDER BY ordinal", (version_id,))
        run_id = new_id("distill")
        created = Counter()
        name_mentions: Counter[str] = Counter()
        name_refs: dict[str, list[dict[str, Any]]] = {}
        for chunk in chunks:
            for name in NAME_RE.findall(chunk["content"]):
                if name in COMMON_CAPITALIZED or name.split()[0] in COMMON_CAPITALIZED:
                    continue
                name_mentions[name] += 1
                name_refs.setdefault(name, []).append({"chunkId": chunk["id"], "quote": name})
        with self.db.transaction() as cx:
            for chunk in chunks:
                refs = [{"manuscriptVersionId": version_id, "chunkId": chunk["id"], "contentDigest": chunk["content_digest"]}]
                scene_payload = {
                    "schemaVersion": "hapa.story-object.v1",
                    "type": "scene",
                    "title": chunk["title"],
                    "ordinal": chunk["ordinal"],
                    "unitType": chunk["unit_type"],
                    "wordCount": chunk["word_count"],
                    "entryState": first_sentence(chunk["content"]),
                    "exitState": last_sentence(chunk["content"]),
                    "summary": first_sentence(chunk["content"], 420),
                    "questions": ["What changes here?", "What residue pressures the next unit?"],
                }
                _, changed = self._append_story_object(
                    project_id, "scene", f"{chunk['ordinal']:05d}-{slug(chunk['title'])}", scene_payload,
                    refs, "source-derived", 1.0, actor_id, "deterministic-chunker", cx,
                )
                created["scenes"] += int(changed)
                plot_payload = {
                    "schemaVersion": "hapa.story-object.v1",
                    "type": "plot_point",
                    "title": f"{chunk['title']} — candidate turn",
                    "ordinal": chunk["ordinal"],
                    "cause": "Not yet established",
                    "event": first_sentence(chunk["content"], 360),
                    "consequence": last_sentence(chunk["content"], 360),
                    "causalityStatus": "candidate-needs-review",
                }
                _, changed = self._append_story_object(
                    project_id, "plot_point", f"{chunk['ordinal']:05d}-turn", plot_payload,
                    refs, "heuristic-inference", 0.35, actor_id, "deterministic-distiller", cx,
                )
                created["plotPoints"] += int(changed)
                temporal = TEMPORAL_RE.search(chunk["content"])
                if temporal:
                    timeline_payload = {
                        "schemaVersion": "hapa.story-object.v1",
                        "type": "timeline_event",
                        "title": f"Temporal marker in {chunk['title']}",
                        "ordinal": chunk["ordinal"],
                        "marker": temporal.group(0),
                        "description": first_sentence(chunk["content"], 360),
                        "chronologyStatus": "candidate-needs-review",
                    }
                    _, changed = self._append_story_object(
                        project_id, "timeline_event", f"{chunk['ordinal']:05d}-{slug(temporal.group(0))}",
                        timeline_payload, refs, "heuristic-inference", 0.4, actor_id, "temporal-marker-extractor", cx,
                    )
                    created["timelineEvents"] += int(changed)
            for name, count in name_mentions.most_common(80):
                if count < 2:
                    continue
                refs = name_refs[name][:20]
                payload = {
                    "schemaVersion": "hapa.story-object.v1",
                    "type": "character",
                    "name": name,
                    "mentionCount": count,
                    "role": "candidate",
                    "goals": [], "needs": [], "fears": [], "identityCommitments": [],
                    "knowledge": [], "relationships": [], "openQuestions": ["Confirm this is a character."],
                }
                _, changed = self._append_story_object(
                    project_id, "character", slug(name), payload, refs,
                    "heuristic-inference", min(0.85, 0.35 + count * 0.05), actor_id, "proper-name-extractor", cx,
                )
                created["characters"] += int(changed)
            for card in self.cards.list(limit=2000):
                tags = [tag.lower() for tag in card.get("activation", {}).get("tags", []) if len(tag) >= 4]
                evidence: list[dict[str, Any]] = []
                for chunk in chunks:
                    haystack = chunk["content"].lower()
                    matches = [tag for tag in tags if tag in haystack]
                    if matches:
                        evidence.append({
                            "chunkId": chunk["id"], "contentDigest": chunk["content_digest"],
                            "matchedTags": matches[:5], "quote": first_sentence(chunk["content"], 320),
                        })
                    if len(evidence) >= 5:
                        break
                answer = (
                    f"Candidate evidence found in {len(evidence)} unit(s); run the card protocol to confirm: {card['claim']}"
                    if evidence else
                    "No reliable answer was derivable by deterministic extraction. Route this card only when its evidence gate can be satisfied."
                )
                previous = cx.execute(
                    "SELECT id FROM wisdom_answers WHERE project_id=? AND card_id=? ORDER BY created_at DESC LIMIT 1",
                    (project_id, card["cardId"]),
                ).fetchone()
                answer_id = new_id("answer")
                cx.execute(
                    """INSERT INTO wisdom_answers(
                       id,project_id,card_id,target_id,answer_text,evidence_json,confidence,truth_status,
                       run_id,supersedes_answer_id,actor_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (answer_id, project_id, card["cardId"], version_id, answer, json_dump(evidence),
                     0.45 if evidence else 0.1, "heuristic-inference", run_id, previous["id"] if previous else None,
                     actor_id, utc_now()),
                )
                created["wisdomAnswers"] += 1
            self.db.append_event(
                "project.distilled", "project", project_id,
                {"runId": run_id, "manuscriptVersionId": version_id, "created": dict(created),
                 "truthBoundary": "deterministic extraction; candidates require review"},
                actor_id=actor_id, correlation_id=run_id, connection=cx,
            )
        return {
            "ok": True, "runId": run_id, "projectId": project_id,
            "manuscriptVersionId": version_id, "created": dict(created),
            "truthBoundary": "Scenes are source-derived; character, plot, timeline, and card answers are heuristic candidates.",
        }

    def story_objects(self, project_id: str, object_type: str | None = None) -> list[dict[str, Any]]:
        params: list[Any] = [project_id]
        type_clause = ""
        if object_type:
            type_clause = " AND o.object_type=?"
            params.append(object_type)
        rows = self.db.all(
            """SELECT o.*, r.revision_number,r.payload_json,r.source_refs_json,r.truth_status,
               r.confidence,r.derived_by,r.actor_id AS revision_actor_id,r.created_at AS revision_created_at
               FROM story_objects o JOIN story_object_revisions r ON r.id=o.current_revision_id
               WHERE o.project_id=?""" + type_clause + " ORDER BY o.object_type,o.stable_key",
            tuple(params),
        )
        for row in rows:
            row["payload"] = json_load(row.pop("payload_json"), {})
            row["sourceRefs"] = json_load(row.pop("source_refs_json"), [])
        return rows

    def revise_story_object(
        self,
        object_id: str,
        patch: dict[str, Any],
        actor_id: str = "human",
        truth_status: str = "human-asserted",
    ) -> dict[str, Any]:
        current = self.db.one(
            """SELECT o.*,r.payload_json,r.source_refs_json,r.confidence FROM story_objects o
               JOIN story_object_revisions r ON r.id=o.current_revision_id WHERE o.id=?""",
            (object_id,),
        )
        if not current:
            raise KeyError(object_id)
        payload = json_load(current["payload_json"], {})
        payload.update(patch)
        with self.db.transaction() as cx:
            self._append_story_object(
                current["project_id"], current["object_type"], current["stable_key"], payload,
                json_load(current["source_refs_json"], []), truth_status, current["confidence"],
                actor_id, "human-modular-edit", cx,
            )
        rows = [item for item in self.story_objects(current["project_id"], current["object_type"]) if item["id"] == object_id]
        return rows[0] if rows else {}

    def manuscript(self, project_id: str, version_id: str | None = None) -> dict[str, Any]:
        project = self.get_project(project_id)
        if not project:
            raise KeyError(project_id)
        version_id = version_id or project.get("current_manuscript_version_id")
        if not version_id:
            return {"projectId": project_id, "version": None, "chunks": []}
        version = self.db.one("SELECT * FROM manuscript_versions WHERE id=? AND project_id=?", (version_id, project_id))
        if not version:
            raise KeyError(version_id)
        chunks = self.db.all("SELECT * FROM chunks WHERE manuscript_version_id=? ORDER BY ordinal", (version_id,))
        return {"projectId": project_id, "version": version, "chunks": chunks}

    def hierarchy_manifest(
        self,
        project_id: str,
        version_id: str | None = None,
        include_history: bool = False,
    ) -> dict[str, Any]:
        return self.hierarchies.inspect(project_id, version_id, include_history)

    def correct_hierarchy(
        self,
        project_id: str,
        correction: dict[str, Any],
        actor_id: str = "human",
    ) -> dict[str, Any]:
        return self.hierarchies.append_correction(project_id, correction, actor_id)

    def answers(self, project_id: str, latest_only: bool = True) -> list[dict[str, Any]]:
        clause = ""
        if latest_only:
            clause = " AND NOT EXISTS (SELECT 1 FROM wisdom_answers newer WHERE newer.supersedes_answer_id=a.id)"
        rows = self.db.all(
            """SELECT a.*,c.name AS card_name,c.deck,c.subdeck FROM wisdom_answers a
               JOIN cards c ON c.id=a.card_id WHERE a.project_id=?""" + clause + " ORDER BY c.deck,c.id",
            (project_id,),
        )
        for row in rows:
            row["evidence"] = json_load(row.pop("evidence_json"), [])
        return rows

    def workspace(self, project_id: str) -> dict[str, Any]:
        project = self.get_project(project_id)
        if not project:
            raise KeyError(project_id)
        objects = self.db.all(
            "SELECT object_type,COUNT(*) AS count FROM story_objects WHERE project_id=? GROUP BY object_type",
            (project_id,),
        )
        answer_summary = self.db.one(
            """SELECT COUNT(*) AS total,
               SUM(CASE WHEN confidence>=0.4 THEN 1 ELSE 0 END) AS evidence_candidates
               FROM wisdom_answers a WHERE project_id=?
               AND NOT EXISTS(SELECT 1 FROM wisdom_answers newer WHERE newer.supersedes_answer_id=a.id)""",
            (project_id,),
        ) or {"total": 0, "evidence_candidates": 0}
        runs = self.db.all(
            "SELECT id,mode,status,selected_cards_json,created_at,completed_at FROM analysis_runs WHERE project_id=? ORDER BY created_at DESC LIMIT 20",
            (project_id,),
        )
        for run in runs:
            run["selectedCards"] = json_load(run.pop("selected_cards_json"), [])
        tickets = self.db.all(
            "SELECT * FROM opportunity_tickets WHERE project_id=? ORDER BY priority DESC,created_at",
            (project_id,),
        )
        return {
            "project": project,
            "objectCounts": {row["object_type"]: row["count"] for row in objects},
            "answerSummary": answer_summary,
            "recentRuns": runs,
            "tickets": tickets,
        }
