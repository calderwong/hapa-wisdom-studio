from __future__ import annotations

import copy
import hashlib
import re
from typing import Any, Mapping, Sequence

from .db import Database, json_dump, json_load, new_id, utc_now
from .storyboard import (
    ARTIFACT_TYPES,
    StoryboardError,
    StoryboardStore,
    _canonical_key,
    _record_digest as _storyboard_record_digest,
    _sealed_revision_document,
    _validate_payload,
    stable_story_artifact_id,
)


COMMAND_REQUEST_VERSION = "hapa.storyboard-workbench-command-request.v1"
COMMAND_VERSION = "hapa.storyboard-workbench-command.v1"
MANIFEST_VERSION = "hapa.storyboard-workbench-materialization-manifest.v1"
CHECKPOINT_VERSION = "hapa.storyboard-workbench-checkpoint.v1"
AGGREGATE_VERSION = "hapa.storyboard-workbench-command-aggregate.v1"
LIST_VERSION = "hapa.storyboard-workbench-command-list.v1"
REPLAY_VERSION = "hapa.storyboard-workbench-replay.v1"
RECOVERY_VERSION = "hapa.storyboard-workbench-recovery.v1"
STORE_VERSION = "hapa-storyboard-workbench/1.0.0"

OPERATIONS = {"edit", "split", "merge"}
CHECKPOINT_STATUSES = {"submitted", "step-materialized", "completed", "blocked"}
_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,239}$")
_DIGEST_RE = re.compile(r"^[a-f0-9]{64}$")

AUTHORITY = {
    "layer": "storyboard-workbench-proposal",
    "proposalOnly": True,
    "materializedDecisionState": "proposed",
    "sourceArtifactRevisionsRemainImmutable": True,
    "storyArtifactProposalAppendPermitted": True,
    "sourceHierarchyMutationRequested": False,
    "sourceHierarchyMutationPerformed": False,
    "manuscriptMutationRequested": False,
    "manuscriptMutationPerformed": False,
    "acceptedHeadMutationRequested": False,
    "acceptedHeadMutationPerformed": False,
    "canonMutationRequested": False,
    "canonMutationPerformed": False,
    "providerInvocation": "not-invoked",
    "avatarParticipation": "not-invoked",
    "applicationBoundary": (
        "Workbench edit, split, and merge commands append proposed Story Artifact "
        "revisions or identities only. They cannot edit source prose, hierarchy, the "
        "accepted manuscript head, or canon."
    ),
}


class StoryboardWorkbenchError(ValueError):
    """A workbench command that cannot preserve exact proposal lineage."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 409,
        details: Mapping[str, Any] | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.status = status
        self.details = copy.deepcopy(dict(details or {}))

    def document(self) -> dict[str, Any]:
        return {
            "ok": False,
            "code": self.code,
            "error": str(self),
            "details": copy.deepcopy(self.details),
        }


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def _digest(value: Any) -> str:
    return hashlib.sha256(json_dump(value).encode("utf-8")).hexdigest()


def _record_digest(value: Mapping[str, Any]) -> str:
    return _digest({key: item for key, item in value.items() if key != "recordDigest"})


def _exact(value: Any, fields: set[str], label: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise StoryboardWorkbenchError(
            "storyboard_workbench_contract_invalid",
            f"{label} must be an object",
            status=400,
        )
    missing = sorted(fields - set(value))
    extra = sorted(set(value) - fields)
    if missing or extra:
        raise StoryboardWorkbenchError(
            "storyboard_workbench_contract_invalid",
            f"{label} must use its closed contract",
            status=400,
            details={"missingFields": missing, "unsupportedFields": extra},
        )
    return _copy(dict(value))


def _identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER_RE.fullmatch(value):
        raise StoryboardWorkbenchError(
            "storyboard_workbench_contract_invalid",
            f"{label} must be a safe stable identifier",
            status=400,
        )
    return value


def _sha(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _DIGEST_RE.fullmatch(value):
        raise StoryboardWorkbenchError(
            "storyboard_workbench_contract_invalid",
            f"{label} must be a lowercase SHA-256 digest",
            status=400,
        )
    return value


def _stable_key(value: Any, label: str) -> str:
    clean = _text(value, label, maximum=200)
    try:
        return _canonical_key(clean, label)
    except StoryboardError as error:
        raise StoryboardWorkbenchError(
            "storyboard_workbench_contract_invalid",
            f"{label} is invalid: {error}",
            status=400,
        ) from error


def _text(value: Any, label: str, maximum: int = 4_000) -> str:
    if not isinstance(value, str) or not value.strip():
        raise StoryboardWorkbenchError(
            "storyboard_workbench_contract_invalid",
            f"{label} must be non-empty text",
            status=400,
        )
    result = value.strip()
    if len(result) > maximum or any(
        ord(character) < 32 and character not in "\t\n\r" for character in result
    ):
        raise StoryboardWorkbenchError(
            "storyboard_workbench_contract_invalid",
            f"{label} exceeds its bounded text contract",
            status=400,
        )
    return result


def _marker(command_id: str, manifest_id: str, step_ordinal: int) -> str:
    """Return the exact durable provenance identity for one command step."""

    return (
        f"storyboard-workbench:{command_id}:"
        f"manifest:{manifest_id}:step:{step_ordinal}"
    )


def _provenance_notes(operation: str) -> str:
    return (
        f"Proposal-only {operation} materialization; no source prose, accepted "
        "head, canon, provider, or Avatar mutation."
    )


class StoryboardWorkbenchStore:
    """Durable proposal commands over the append-only Storyboard store.

    The command and its materialization manifest are committed before any Story
    Artifact write. Each materialized step is then checkpointed. If a process
    stops between the Story Artifact write and its checkpoint, recovery finds
    the exact revision through the command-specific provenance marker and
    appends the missing checkpoint instead of repeating the write.
    """

    def __init__(self, db: Database):
        self.db = db
        self.storyboards = StoryboardStore(db)
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS storyboard_workbench_commands (
              sequence INTEGER PRIMARY KEY AUTOINCREMENT,
              id TEXT NOT NULL UNIQUE,
              project_id TEXT NOT NULL REFERENCES projects(id),
              schema_version TEXT NOT NULL,
              request_json TEXT NOT NULL,
              request_digest TEXT NOT NULL CHECK(length(request_digest)=64),
              manifest_json TEXT NOT NULL,
              manifest_digest TEXT NOT NULL CHECK(length(manifest_digest)=64),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest)=64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_storyboard_workbench_commands_project
              ON storyboard_workbench_commands(project_id,sequence);

            CREATE TABLE IF NOT EXISTS storyboard_workbench_checkpoints (
              sequence INTEGER PRIMARY KEY AUTOINCREMENT,
              id TEXT NOT NULL UNIQUE,
              command_id TEXT NOT NULL REFERENCES storyboard_workbench_commands(id),
              checkpoint_number INTEGER NOT NULL CHECK(checkpoint_number > 0),
              parent_checkpoint_id TEXT REFERENCES storyboard_workbench_checkpoints(id),
              status TEXT NOT NULL CHECK(status IN (
                'submitted','step-materialized','completed','blocked'
              )),
              step_ordinal INTEGER,
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest)=64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(command_id,checkpoint_number),
              UNIQUE(parent_checkpoint_id)
            );
            CREATE INDEX IF NOT EXISTS idx_storyboard_workbench_checkpoints_command
              ON storyboard_workbench_checkpoints(command_id,checkpoint_number);

            CREATE TRIGGER IF NOT EXISTS storyboard_workbench_commands_no_update
            BEFORE UPDATE ON storyboard_workbench_commands
            BEGIN SELECT RAISE(ABORT, 'storyboard workbench commands are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS storyboard_workbench_commands_no_delete
            BEFORE DELETE ON storyboard_workbench_commands
            BEGIN SELECT RAISE(ABORT, 'storyboard workbench commands are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS storyboard_workbench_checkpoints_no_update
            BEFORE UPDATE ON storyboard_workbench_checkpoints
            BEGIN SELECT RAISE(ABORT, 'storyboard workbench checkpoints are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS storyboard_workbench_checkpoints_no_delete
            BEFORE DELETE ON storyboard_workbench_checkpoints
            BEGIN SELECT RAISE(ABORT, 'storyboard workbench checkpoints are append-only'); END;
            """
        )
        self.db.connection.commit()

    def _head(self, project_id: str, connection: Any | None = None) -> dict[str, str]:
        cx = connection or self.db.connection
        row = cx.execute(
            """SELECT p.current_manuscript_version_id,v.content_digest
               FROM projects p LEFT JOIN manuscript_versions v
               ON v.id=p.current_manuscript_version_id WHERE p.id=?""",
            (project_id,),
        ).fetchone()
        if not row:
            raise StoryboardWorkbenchError(
                "storyboard_workbench_project_unknown",
                "project does not exist",
                status=404,
            )
        if not row["current_manuscript_version_id"] or not row["content_digest"]:
            raise StoryboardWorkbenchError(
                "storyboard_workbench_source_unavailable",
                "project has no accepted manuscript head",
            )
        return {
            "manuscriptVersionId": str(row["current_manuscript_version_id"]),
            "manuscriptDigest": str(row["content_digest"]),
        }

    def template(self, project_id: str) -> dict[str, Any]:
        head = self._head(project_id)
        return {
            "ok": True,
            "schemaVersion": "hapa.storyboard-workbench-template.v1",
            "projectId": project_id,
            "expectedManuscriptVersionId": head["manuscriptVersionId"],
            "expectedManuscriptDigest": head["manuscriptDigest"],
            "expectedStoryboardProjectionDigest": self.storyboards.projection_digest(project_id),
            "operations": sorted(OPERATIONS),
            "materializedDecisionState": "proposed",
            "authority": _copy(AUTHORITY),
        }

    @staticmethod
    def _artifact_snapshot(artifact: Mapping[str, Any]) -> dict[str, Any]:
        revision = artifact["revision"]
        return {
            "artifactId": artifact["artifactId"],
            "artifactType": artifact["artifactType"],
            "stableKey": artifact["stableKey"],
            "revisionId": revision["revisionId"],
            "revisionNumber": revision["revisionNumber"],
            "revisionRecordDigest": revision["recordDigest"],
            "decisionState": revision["decisionState"],
            "payloadDigest": _digest(revision["payload"]),
            "linksDigest": _digest(revision["links"]),
        }

    def _artifact(
        self,
        project_id: str,
        artifact_id: Any,
        expected_revision_id: Any,
        label: str,
    ) -> dict[str, Any]:
        artifact_id = _identifier(artifact_id, f"{label}.artifactId")
        revision_id = _identifier(expected_revision_id, f"{label}.expectedRevisionId")
        artifact = self.storyboards.get(project_id, artifact_id)
        if artifact is None:
            raise StoryboardWorkbenchError(
                "storyboard_workbench_artifact_unknown",
                f"{label} does not belong to the project",
                status=404,
            )
        if artifact["currentRevisionId"] != revision_id:
            raise StoryboardWorkbenchError(
                "storyboard_workbench_source_stale",
                f"{label} no longer has the expected current revision",
            )
        return artifact

    @staticmethod
    def _normalized_payload(artifact_type: str, value: Any, label: str) -> dict[str, Any]:
        try:
            return _validate_payload(artifact_type, value)
        except StoryboardError as error:
            raise StoryboardWorkbenchError(
                "storyboard_workbench_contract_invalid",
                f"{label} is invalid for {artifact_type}: {error}",
                status=400,
            ) from error

    def _normalize_request(
        self,
        project_id: str,
        value: Mapping[str, Any],
    ) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
        request = _exact(
            value,
            {
                "schemaVersion", "commandId", "operation", "rationale",
                "expectedManuscriptVersionId", "expectedManuscriptDigest",
                "expectedStoryboardProjectionDigest", "operationPayload",
            },
            "storyboardWorkbenchCommand",
        )
        if request["schemaVersion"] != COMMAND_REQUEST_VERSION:
            raise StoryboardWorkbenchError(
                "storyboard_workbench_contract_invalid",
                "storyboardWorkbenchCommand.schemaVersion is unsupported",
                status=400,
            )
        request["commandId"] = _identifier(request["commandId"], "commandId")
        operation = str(request["operation"])
        if operation not in OPERATIONS:
            raise StoryboardWorkbenchError(
                "storyboard_workbench_contract_invalid",
                "operation must be edit, split, or merge",
                status=400,
            )
        request["operation"] = operation
        request["rationale"] = _text(request["rationale"], "rationale")
        request["expectedManuscriptVersionId"] = _identifier(
            request["expectedManuscriptVersionId"], "expectedManuscriptVersionId"
        )
        request["expectedManuscriptDigest"] = _sha(
            request["expectedManuscriptDigest"], "expectedManuscriptDigest"
        )
        request["expectedStoryboardProjectionDigest"] = _sha(
            request["expectedStoryboardProjectionDigest"],
            "expectedStoryboardProjectionDigest",
        )

        head = self._head(project_id)
        if (
            request["expectedManuscriptVersionId"] != head["manuscriptVersionId"]
            or request["expectedManuscriptDigest"] != head["manuscriptDigest"]
        ):
            raise StoryboardWorkbenchError(
                "storyboard_workbench_source_stale",
                "accepted manuscript head changed; refresh before proposing an edit",
            )
        if request["expectedStoryboardProjectionDigest"] != self.storyboards.projection_digest(project_id):
            raise StoryboardWorkbenchError(
                "storyboard_workbench_source_stale",
                "Storyboard projection changed; refresh before proposing an edit",
            )

        sources: list[dict[str, Any]] = []
        steps: list[dict[str, Any]] = []
        payload = request["operationPayload"]
        if operation == "edit":
            clean = _exact(
                payload,
                {"artifactId", "expectedRevisionId", "payload"},
                "operationPayload",
            )
            artifact = self._artifact(
                project_id,
                clean["artifactId"],
                clean["expectedRevisionId"],
                "operationPayload",
            )
            clean_payload = self._normalized_payload(
                artifact["artifactType"], clean["payload"], "operationPayload.payload"
            )
            if clean_payload == artifact["revision"]["payload"]:
                raise StoryboardWorkbenchError(
                    "storyboard_workbench_no_change",
                    "edit payload is identical to the expected source revision",
                    status=400,
                )
            request["operationPayload"] = {
                "artifactId": artifact["artifactId"],
                "expectedRevisionId": artifact["currentRevisionId"],
                "payload": clean_payload,
            }
            try:
                self.storyboards._validate_links(
                    self.db.connection,
                    project_id,
                    artifact["artifactId"],
                    artifact["artifactType"],
                    artifact["alternativeGroupId"],
                    clean_payload,
                    artifact["revision"]["links"],
                )
            except StoryboardError as error:
                raise StoryboardWorkbenchError(
                    "storyboard_workbench_contract_invalid",
                    f"edit links or causal references are invalid: {error}",
                    status=400,
                ) from error
            sources.append(self._artifact_snapshot(artifact))
            links = _copy(artifact["revision"]["links"])
            steps.append({
                "ordinal": 1,
                "kind": "append-proposed-revision",
                "artifactId": artifact["artifactId"],
                "artifactType": artifact["artifactType"],
                "stableKey": artifact["stableKey"],
                "expectedParentRevisionId": artifact["currentRevisionId"],
                "payload": clean_payload,
                "payloadDigest": _digest(clean_payload),
                "links": links,
            })
        elif operation == "split":
            clean = _exact(
                payload,
                {"artifactId", "expectedRevisionId", "outputs"},
                "operationPayload",
            )
            artifact = self._artifact(
                project_id,
                clean["artifactId"],
                clean["expectedRevisionId"],
                "operationPayload",
            )
            if artifact["artifactType"] not in {"scene-card", "beat"}:
                raise StoryboardWorkbenchError(
                    "storyboard_workbench_operation_invalid",
                    "split supports Scene Card and Beat artifacts only",
                    status=400,
                )
            outputs = clean["outputs"]
            if not isinstance(outputs, list) or not 2 <= len(outputs) <= 16:
                raise StoryboardWorkbenchError(
                    "storyboard_workbench_contract_invalid",
                    "split outputs must contain between two and sixteen proposals",
                    status=400,
                )
            normalized_outputs: list[dict[str, Any]] = []
            output_ids: set[str] = set()
            links = _copy(artifact["revision"]["links"])
            for index, raw in enumerate(outputs):
                item = _exact(raw, {"stableKey", "payload"}, f"operationPayload.outputs[{index}]")
                stable_key = _stable_key(
                    item["stableKey"], f"outputs[{index}].stableKey"
                )
                artifact_id = stable_story_artifact_id(project_id, artifact["artifactType"], stable_key)
                if artifact_id in output_ids:
                    raise StoryboardWorkbenchError(
                        "storyboard_workbench_contract_invalid",
                        "split outputs must have unique stable keys",
                        status=400,
                    )
                output_ids.add(artifact_id)
                if self.storyboards.get(project_id, artifact_id) is not None:
                    raise StoryboardWorkbenchError(
                        "storyboard_workbench_output_collision",
                        f"split output already exists: {artifact_id}",
                    )
                clean_payload = self._normalized_payload(
                    artifact["artifactType"], item["payload"],
                    f"operationPayload.outputs[{index}].payload",
                )
                normalized_outputs.append({"stableKey": stable_key, "payload": clean_payload})
                try:
                    self.storyboards._validate_links(
                        self.db.connection,
                        project_id,
                        artifact_id,
                        artifact["artifactType"],
                        None,
                        clean_payload,
                        links,
                    )
                except StoryboardError as error:
                    raise StoryboardWorkbenchError(
                        "storyboard_workbench_contract_invalid",
                        f"split output links or causal references are invalid: {error}",
                        status=400,
                    ) from error
                steps.append({
                    "ordinal": index + 1,
                    "kind": "create-proposed-artifact",
                    "artifactId": artifact_id,
                    "artifactType": artifact["artifactType"],
                    "stableKey": stable_key,
                    "expectedParentRevisionId": None,
                    "payload": clean_payload,
                    "payloadDigest": _digest(clean_payload),
                    "links": links,
                })
            request["operationPayload"] = {
                "artifactId": artifact["artifactId"],
                "expectedRevisionId": artifact["currentRevisionId"],
                "outputs": normalized_outputs,
            }
            sources.append(self._artifact_snapshot(artifact))
        else:
            clean = _exact(payload, {"sources", "output"}, "operationPayload")
            raw_sources = clean["sources"]
            if not isinstance(raw_sources, list) or not 2 <= len(raw_sources) <= 16:
                raise StoryboardWorkbenchError(
                    "storyboard_workbench_contract_invalid",
                    "merge sources must contain between two and sixteen artifacts",
                    status=400,
                )
            artifacts: list[dict[str, Any]] = []
            normalized_sources: list[dict[str, str]] = []
            for index, raw in enumerate(raw_sources):
                item = _exact(
                    raw,
                    {"artifactId", "expectedRevisionId"},
                    f"operationPayload.sources[{index}]",
                )
                artifact = self._artifact(
                    project_id,
                    item["artifactId"],
                    item["expectedRevisionId"],
                    f"operationPayload.sources[{index}]",
                )
                artifacts.append(artifact)
                normalized_sources.append({
                    "artifactId": artifact["artifactId"],
                    "expectedRevisionId": artifact["currentRevisionId"],
                })
            if normalized_sources != sorted(normalized_sources, key=lambda item: item["artifactId"]):
                raise StoryboardWorkbenchError(
                    "storyboard_workbench_contract_invalid",
                    "merge sources must be sorted by artifactId",
                    status=400,
                )
            if len({item["artifactId"] for item in normalized_sources}) != len(normalized_sources):
                raise StoryboardWorkbenchError(
                    "storyboard_workbench_contract_invalid",
                    "merge sources must be unique",
                    status=400,
                )
            artifact_types = {artifact["artifactType"] for artifact in artifacts}
            if len(artifact_types) != 1 or next(iter(artifact_types)) not in {"scene-card", "beat"}:
                raise StoryboardWorkbenchError(
                    "storyboard_workbench_operation_invalid",
                    "merge requires Scene Cards or Beats of one artifact type",
                    status=400,
                )
            artifact_type = next(iter(artifact_types))
            hierarchy_keys = {
                (
                    artifact["revision"]["links"]["hierarchy"].get("manifestId"),
                    artifact["revision"]["links"]["hierarchy"].get("manuscriptVersionId"),
                    artifact["revision"]["links"]["hierarchy"].get("projectionDigest"),
                )
                for artifact in artifacts
            }
            if len(hierarchy_keys) != 1:
                raise StoryboardWorkbenchError(
                    "storyboard_workbench_operation_invalid",
                    "merge sources must share one exact hierarchy binding",
                    status=400,
                )
            output = _exact(clean["output"], {"stableKey", "payload"}, "operationPayload.output")
            stable_key = _stable_key(
                output["stableKey"], "operationPayload.output.stableKey"
            )
            output_id = stable_story_artifact_id(project_id, artifact_type, stable_key)
            if self.storyboards.get(project_id, output_id) is not None:
                raise StoryboardWorkbenchError(
                    "storyboard_workbench_output_collision",
                    f"merge output already exists: {output_id}",
                )
            clean_payload = self._normalized_payload(
                artifact_type, output["payload"], "operationPayload.output.payload"
            )
            first_links = artifacts[0]["revision"]["links"]
            hierarchy = _copy(first_links["hierarchy"])

            def union(values: Sequence[Sequence[str]]) -> list[str]:
                result: list[str] = []
                for group in values:
                    for item in group:
                        if item not in result:
                            result.append(item)
                return result

            card_refs: list[dict[str, str]] = []
            seen_card_refs: set[tuple[str, str]] = set()
            for artifact in artifacts:
                for ref in artifact["revision"]["links"]["cardRefs"]:
                    key = (ref["cardId"], ref["cardRevisionId"])
                    if key not in seen_card_refs:
                        seen_card_refs.add(key)
                        card_refs.append(_copy(ref))
            parents = {
                artifact["revision"]["links"].get("parentArtifactId")
                for artifact in artifacts
            }
            merged_links = {
                "schemaVersion": "hapa.story-artifact-links.v1",
                "hierarchy": {
                    **hierarchy,
                    "sourceUnitIds": union([
                        artifact["revision"]["links"]["hierarchy"]["sourceUnitIds"]
                        for artifact in artifacts
                    ]),
                },
                "storyObjectIds": union([
                    artifact["revision"]["links"]["storyObjectIds"]
                    for artifact in artifacts
                ]),
                "cardRefs": card_refs,
                "runIds": union([
                    artifact["revision"]["links"]["runIds"]
                    for artifact in artifacts
                ]),
                "parentArtifactId": next(iter(parents)) if len(parents) == 1 else None,
                "alternativeArtifactIds": [],
            }
            try:
                self.storyboards._validate_links(
                    self.db.connection,
                    project_id,
                    output_id,
                    artifact_type,
                    None,
                    clean_payload,
                    merged_links,
                )
            except StoryboardError as error:
                raise StoryboardWorkbenchError(
                    "storyboard_workbench_contract_invalid",
                    f"merge output links or causal references are invalid: {error}",
                    status=400,
                ) from error
            request["operationPayload"] = {
                "sources": normalized_sources,
                "output": {"stableKey": stable_key, "payload": clean_payload},
            }
            sources.extend(self._artifact_snapshot(artifact) for artifact in artifacts)
            steps.append({
                "ordinal": 1,
                "kind": "create-proposed-artifact",
                "artifactId": output_id,
                "artifactType": artifact_type,
                "stableKey": stable_key,
                "expectedParentRevisionId": None,
                "payload": clean_payload,
                "payloadDigest": _digest(clean_payload),
                "links": merged_links,
            })
        return request, sources, steps

    def _manifest(
        self,
        project_id: str,
        request: Mapping[str, Any],
        sources: Sequence[Mapping[str, Any]],
        steps: Sequence[Mapping[str, Any]],
        created_at: str,
    ) -> dict[str, Any]:
        manifest_id = "storywork-manifest-" + _digest(
            [project_id, request["commandId"]]
        )[:24]
        manifest = {
            "schemaVersion": MANIFEST_VERSION,
            "manifestId": manifest_id,
            "commandId": request["commandId"],
            "projectId": project_id,
            "operation": request["operation"],
            "source": {
                "manuscriptVersionId": request["expectedManuscriptVersionId"],
                "manuscriptDigest": request["expectedManuscriptDigest"],
                "storyboardProjectionDigest": request["expectedStoryboardProjectionDigest"],
                "artifactRevisions": _copy(list(sources)),
            },
            "steps": _copy(list(steps)),
            "stepCount": len(steps),
            "checkpointPolicy": {
                "appendAfterEveryMaterializedStep": True,
                "discoverByCommandProvenanceBeforeWrite": True,
                "resumeOnlyWhileExactSourceIsCurrent": True,
                "partialPrefixRemainsProposalOnly": True,
            },
            "authority": _copy(AUTHORITY),
            "createdAt": created_at,
            "recordDigest": "",
        }
        manifest["recordDigest"] = _record_digest(manifest)
        return manifest

    @staticmethod
    def _checkpoint_document(
        command_id: str,
        *,
        checkpoint_number: int,
        parent: Mapping[str, Any] | None,
        status: str,
        step_ordinal: int | None,
        materialization: Mapping[str, Any] | None,
        reason_code: str | None,
        actor_id: str,
        created_at: str,
    ) -> dict[str, Any]:
        if status not in CHECKPOINT_STATUSES:
            raise StoryboardWorkbenchError(
                "storyboard_workbench_checkpoint_invalid",
                "checkpoint status is unsupported",
            )
        checkpoint = {
            "schemaVersion": CHECKPOINT_VERSION,
            "checkpointId": new_id("storywork-checkpoint"),
            "commandId": command_id,
            "checkpointNumber": checkpoint_number,
            "parentCheckpointId": parent.get("checkpointId") if parent else None,
            "parentCheckpointDigest": parent.get("recordDigest") if parent else None,
            "status": status,
            "stepOrdinal": step_ordinal,
            "materialization": _copy(dict(materialization)) if materialization else None,
            "reasonCode": reason_code,
            "authority": _copy(AUTHORITY),
            "actorId": actor_id,
            "createdAt": created_at,
            "recordDigest": "",
        }
        checkpoint["recordDigest"] = _record_digest(checkpoint)
        return checkpoint

    @staticmethod
    def _insert_checkpoint(connection: Any, checkpoint: Mapping[str, Any]) -> None:
        connection.execute(
            """INSERT INTO storyboard_workbench_checkpoints(
               id,command_id,checkpoint_number,parent_checkpoint_id,status,
               step_ordinal,record_json,record_digest,actor_id,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (
                checkpoint["checkpointId"], checkpoint["commandId"],
                checkpoint["checkpointNumber"], checkpoint["parentCheckpointId"],
                checkpoint["status"], checkpoint["stepOrdinal"],
                json_dump(dict(checkpoint)), checkpoint["recordDigest"],
                checkpoint["actorId"], checkpoint["createdAt"],
            ),
        )

    def _persist_command(
        self,
        project_id: str,
        request: Mapping[str, Any],
        manifest: Mapping[str, Any],
        actor_id: str,
        created_at: str,
    ) -> None:
        command = {
            "schemaVersion": COMMAND_VERSION,
            "storeVersion": STORE_VERSION,
            "commandId": request["commandId"],
            "projectId": project_id,
            "request": _copy(dict(request)),
            "requestDigest": _digest(request),
            "materializationManifest": _copy(dict(manifest)),
            "materializationManifestDigest": manifest["recordDigest"],
            "authority": _copy(AUTHORITY),
            "actorId": actor_id,
            "createdAt": created_at,
            "recordDigest": "",
        }
        command["recordDigest"] = _record_digest(command)
        submitted = self._checkpoint_document(
            request["commandId"],
            checkpoint_number=1,
            parent=None,
            status="submitted",
            step_ordinal=None,
            materialization={
                "manifestId": manifest["manifestId"],
                "manifestDigest": manifest["recordDigest"],
                "stepCount": manifest["stepCount"],
            },
            reason_code=None,
            actor_id=actor_id,
            created_at=created_at,
        )
        expected_head = {
            "manuscriptVersionId": request["expectedManuscriptVersionId"],
            "manuscriptDigest": request["expectedManuscriptDigest"],
        }
        with self.db.transaction() as cx:
            if self._head(project_id, cx) != expected_head:
                raise StoryboardWorkbenchError(
                    "storyboard_workbench_source_stale",
                    "accepted manuscript changed while the command was sealing",
                )
            if self.storyboards.projection_digest(project_id) != request["expectedStoryboardProjectionDigest"]:
                raise StoryboardWorkbenchError(
                    "storyboard_workbench_source_stale",
                    "Storyboard projection changed while the command was sealing",
                )
            if cx.execute(
                "SELECT 1 FROM storyboard_workbench_commands WHERE id=?",
                (request["commandId"],),
            ).fetchone():
                raise StoryboardWorkbenchError(
                    "storyboard_workbench_command_exists",
                    "commandId already identifies an immutable workbench command",
                )
            cx.execute(
                """INSERT INTO storyboard_workbench_commands(
                   id,project_id,schema_version,request_json,request_digest,
                   manifest_json,manifest_digest,record_json,record_digest,
                   actor_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    command["commandId"], project_id, COMMAND_VERSION,
                    json_dump(command["request"]), command["requestDigest"],
                    json_dump(command["materializationManifest"]),
                    command["materializationManifestDigest"], json_dump(command),
                    command["recordDigest"], actor_id, created_at,
                ),
            )
            self._insert_checkpoint(cx, submitted)
            if self._head(project_id, cx) != expected_head:
                raise StoryboardWorkbenchError(
                    "storyboard_workbench_authority_violation",
                    "command sealing attempted to change the accepted manuscript head",
                )
            self.db.append_event(
                "storyboard-workbench.command-submitted",
                "storyboard-workbench-command",
                command["commandId"],
                {
                    "projectId": project_id,
                    "operation": request["operation"],
                    "commandRecordDigest": command["recordDigest"],
                    "manifestId": manifest["manifestId"],
                    "manifestDigest": manifest["recordDigest"],
                    "stepCount": manifest["stepCount"],
                    "proposalOnly": True,
                    "manuscriptMutationPerformed": False,
                    "acceptedHeadMutationPerformed": False,
                    "canonMutationPerformed": False,
                },
                actor_id=actor_id,
                connection=cx,
            )

    @staticmethod
    def _command_from_row(row: Mapping[str, Any]) -> dict[str, Any]:
        command = json_load(str(row["record_json"]), {})
        if (
            not isinstance(command, dict)
            or command.get("recordDigest") != row["record_digest"]
            or _record_digest(command) != row["record_digest"]
            or _digest(command.get("request")) != row["request_digest"]
            or command.get("requestDigest") != row["request_digest"]
            or command.get("materializationManifestDigest") != row["manifest_digest"]
            or (command.get("materializationManifest") or {}).get("recordDigest")
            != row["manifest_digest"]
            or _record_digest(command.get("materializationManifest") or {})
            != row["manifest_digest"]
            or json_dump(command.get("request")) != str(row["request_json"])
            or json_dump(command.get("materializationManifest")) != str(row["manifest_json"])
        ):
            raise StoryboardWorkbenchError(
                "storyboard_workbench_record_tampered",
                "stored workbench command or materialization manifest does not replay",
            )
        return command

    @staticmethod
    def _checkpoint_from_row(row: Mapping[str, Any]) -> dict[str, Any]:
        checkpoint = json_load(str(row["record_json"]), {})
        if (
            not isinstance(checkpoint, dict)
            or checkpoint.get("recordDigest") != row["record_digest"]
            or _record_digest(checkpoint) != row["record_digest"]
            or checkpoint.get("checkpointId") != row["id"]
            or checkpoint.get("commandId") != row["command_id"]
            or checkpoint.get("checkpointNumber") != int(row["checkpoint_number"])
            or checkpoint.get("parentCheckpointId") != row["parent_checkpoint_id"]
            or checkpoint.get("status") != row["status"]
            or checkpoint.get("stepOrdinal") != row["step_ordinal"]
        ):
            raise StoryboardWorkbenchError(
                "storyboard_workbench_checkpoint_tampered",
                "stored workbench checkpoint does not replay",
            )
        return checkpoint

    def _load(
        self,
        project_id: str,
        command_id: str,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        command_id = _identifier(command_id, "commandId")
        row = self.db.one(
            "SELECT * FROM storyboard_workbench_commands WHERE id=? AND project_id=?",
            (command_id, project_id),
        )
        if not row:
            raise StoryboardWorkbenchError(
                "storyboard_workbench_command_unknown",
                "workbench command does not belong to the project",
                status=404,
            )
        command = self._command_from_row(row)
        rows = self.db.all(
            """SELECT * FROM storyboard_workbench_checkpoints
               WHERE command_id=? ORDER BY checkpoint_number""",
            (command_id,),
        )
        checkpoints = [self._checkpoint_from_row(item) for item in rows]
        prior: dict[str, Any] | None = None
        materialized_ordinals: list[int] = []
        terminal_seen = False
        for expected_number, checkpoint in enumerate(checkpoints, start=1):
            if checkpoint["checkpointNumber"] != expected_number:
                raise StoryboardWorkbenchError(
                    "storyboard_workbench_checkpoint_tampered",
                    "checkpoint numbering is not contiguous",
                )
            if checkpoint["parentCheckpointId"] != (prior["checkpointId"] if prior else None):
                raise StoryboardWorkbenchError(
                    "storyboard_workbench_checkpoint_tampered",
                    "checkpoint parent identity does not replay",
                )
            if checkpoint["parentCheckpointDigest"] != (prior["recordDigest"] if prior else None):
                raise StoryboardWorkbenchError(
                    "storyboard_workbench_checkpoint_tampered",
                    "checkpoint parent digest does not replay",
                )
            if terminal_seen:
                raise StoryboardWorkbenchError(
                    "storyboard_workbench_checkpoint_tampered",
                    "checkpoint chain extends past a terminal state",
                )
            if expected_number == 1 and checkpoint["status"] != "submitted":
                raise StoryboardWorkbenchError(
                    "storyboard_workbench_checkpoint_tampered",
                    "checkpoint chain does not begin with submitted",
                )
            if checkpoint["status"] == "step-materialized":
                ordinal = checkpoint.get("stepOrdinal")
                if not isinstance(ordinal, int) or ordinal != len(materialized_ordinals) + 1:
                    raise StoryboardWorkbenchError(
                        "storyboard_workbench_checkpoint_tampered",
                        "materialized step checkpoints are not one exact prefix",
                    )
                materialized_ordinals.append(ordinal)
            if checkpoint["status"] in {"completed", "blocked"}:
                terminal_seen = True
            prior = checkpoint
        if not checkpoints:
            raise StoryboardWorkbenchError(
                "storyboard_workbench_checkpoint_tampered",
                "workbench command has no submitted checkpoint",
            )
        if checkpoints[-1]["status"] == "completed" and len(materialized_ordinals) != command["materializationManifest"]["stepCount"]:
            raise StoryboardWorkbenchError(
                "storyboard_workbench_checkpoint_tampered",
                "completed checkpoint does not follow the full materialized prefix",
            )
        return command, checkpoints

    def _append_checkpoint(
        self,
        project_id: str,
        command_id: str,
        status: str,
        *,
        step_ordinal: int | None = None,
        materialization: Mapping[str, Any] | None = None,
        reason_code: str | None = None,
        expected_storyboard_projection_digest: str | None = None,
        require_sealed_manuscript_head: bool = False,
        actor_id: str,
    ) -> dict[str, Any]:
        command, checkpoints = self._load(project_id, command_id)
        parent = checkpoints[-1]
        if parent["status"] in {"completed", "blocked"}:
            raise StoryboardWorkbenchError(
                "storyboard_workbench_command_terminal",
                "workbench command already has a terminal checkpoint",
            )
        checkpoint = self._checkpoint_document(
            command_id,
            checkpoint_number=parent["checkpointNumber"] + 1,
            parent=parent,
            status=status,
            step_ordinal=step_ordinal,
            materialization=materialization,
            reason_code=reason_code,
            actor_id=actor_id,
            created_at=utc_now(),
        )
        head_before = self._head(project_id)
        with self.db.transaction() as cx:
            if require_sealed_manuscript_head:
                source = command["materializationManifest"]["source"]
                if self._head(project_id, cx) != {
                    "manuscriptVersionId": source["manuscriptVersionId"],
                    "manuscriptDigest": source["manuscriptDigest"],
                }:
                    raise StoryboardWorkbenchError(
                        "storyboard_workbench_source_stale",
                        "accepted manuscript changed before checkpoint commit",
                    )
            if (
                expected_storyboard_projection_digest is not None
                and self.storyboards.projection_digest(project_id)
                != expected_storyboard_projection_digest
            ):
                raise StoryboardWorkbenchError(
                    "storyboard_workbench_source_stale",
                    "Storyboard projection changed before checkpoint commit",
                )
            latest = cx.execute(
                """SELECT id,record_digest FROM storyboard_workbench_checkpoints
                   WHERE command_id=? ORDER BY checkpoint_number DESC LIMIT 1""",
                (command_id,),
            ).fetchone()
            if (
                not latest
                or latest["id"] != parent["checkpointId"]
                or latest["record_digest"] != parent["recordDigest"]
            ):
                raise StoryboardWorkbenchError(
                    "storyboard_workbench_checkpoint_stale",
                    "workbench checkpoint head changed; reload before resuming",
                )
            self._insert_checkpoint(cx, checkpoint)
            if self._head(project_id, cx) != head_before:
                raise StoryboardWorkbenchError(
                    "storyboard_workbench_authority_violation",
                    "checkpoint append attempted to change the accepted manuscript head",
                )
            self.db.append_event(
                f"storyboard-workbench.command-{status}",
                "storyboard-workbench-command",
                command_id,
                {
                    "projectId": project_id,
                    "checkpointId": checkpoint["checkpointId"],
                    "checkpointDigest": checkpoint["recordDigest"],
                    "checkpointNumber": checkpoint["checkpointNumber"],
                    "status": status,
                    "stepOrdinal": step_ordinal,
                    "reasonCode": reason_code,
                    "proposalOnly": True,
                    "manuscriptMutationPerformed": False,
                    "acceptedHeadMutationPerformed": False,
                    "canonMutationPerformed": False,
                },
                actor_id=actor_id,
                connection=cx,
            )
        return checkpoint

    @staticmethod
    def _revision_document(row: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "schemaVersion": "hapa.story-artifact-revision.v1",
            "revisionId": row["id"],
            "artifactId": row["artifact_id"],
            "revisionNumber": int(row["revision_number"]),
            "parentRevisionId": row["parent_revision_id"],
            "decisionState": row["decision_state"],
            "payload": json_load(row["payload_json"], {}),
            "links": json_load(row["links_json"], {}),
            "provenance": json_load(row["provenance_json"], {}),
            "recordDigest": row["record_digest"],
            "actorId": row["actor_id"],
            "createdAt": row["created_at"],
        }

    @staticmethod
    def _revision_digest_valid(revision: Mapping[str, Any]) -> bool:
        sealed = _sealed_revision_document(
            artifact_id=revision["artifactId"],
            revision_id=revision["revisionId"],
            revision_number=revision["revisionNumber"],
            parent_revision_id=revision["parentRevisionId"],
            decision_state=revision["decisionState"],
            payload=revision["payload"],
            links=revision["links"],
            provenance=revision["provenance"],
            actor_id=revision["actorId"],
            created_at=revision["createdAt"],
        )
        return _storyboard_record_digest(sealed) == revision["recordDigest"]

    def _discover_step(
        self,
        project_id: str,
        command: Mapping[str, Any],
        step: Mapping[str, Any],
    ) -> dict[str, Any] | None:
        command_id = str(command["commandId"])
        manifest_id = str(command["materializationManifest"]["manifestId"])
        artifact = self.db.one(
            "SELECT * FROM story_artifacts WHERE id=? AND project_id=?",
            (step["artifactId"], project_id),
        )
        if not artifact:
            return None
        if (
            artifact["artifact_type"] != step["artifactType"]
            or artifact["stable_key"] != step["stableKey"]
            or (
                step["kind"] == "create-proposed-artifact"
                and artifact["alternative_group_id"] is not None
            )
        ):
            raise StoryboardWorkbenchError(
                "storyboard_workbench_output_collision",
                "materialization target identity belongs to another artifact",
            )
        if step["kind"] == "append-proposed-revision":
            row = self.db.one(
                """SELECT * FROM story_artifact_revisions
                   WHERE artifact_id=? AND parent_revision_id=?""",
                (step["artifactId"], step["expectedParentRevisionId"]),
            )
            if not row:
                return None
        else:
            row = self.db.one(
                """SELECT * FROM story_artifact_revisions
                   WHERE artifact_id=? AND revision_number=1""",
                (step["artifactId"],),
            )
            if not row:
                raise StoryboardWorkbenchError(
                    "storyboard_workbench_output_collision",
                    "materialization target exists without its root revision",
                )
        revision = self._revision_document(row)
        expected_provenance = {
            "schemaVersion": "hapa.story-artifact-provenance.v1",
            "origin": "deterministic",
            "actorId": revision["actorId"],
            "method": _marker(command_id, manifest_id, int(step["ordinal"])),
            "notes": _provenance_notes(str(command["request"]["operation"])),
            "providerId": None,
            "modelId": None,
            "providerInvocationId": None,
        }
        if (
            artifact["current_revision_id"] != revision["revisionId"]
            or revision["decisionState"] != "proposed"
            or revision["provenance"] != expected_provenance
            or _digest(revision["payload"]) != step["payloadDigest"]
            or revision["links"] != step["links"]
            or not self._revision_digest_valid(revision)
        ):
            raise StoryboardWorkbenchError(
                "storyboard_workbench_output_collision",
                "materialization target was not produced by this exact command step",
            )
        return {
            "artifactId": step["artifactId"],
            "artifactType": step["artifactType"],
            "revisionId": revision["revisionId"],
            "revisionNumber": revision["revisionNumber"],
            "revisionRecordDigest": revision["recordDigest"],
            "decisionState": "proposed",
            "payloadDigest": step["payloadDigest"],
            "discoveredAfterRestart": True,
        }

    def _projection_baseline_digest(
        self,
        project_id: str,
        applied_steps: Sequence[Mapping[str, Any]],
    ) -> str:
        """Rewind only this command's exact prefix from the current projection."""

        projection = [
            {
                "artifactId": row["id"],
                "artifactType": row["artifact_type"],
                "stableKey": row["stable_key"],
                "alternativeGroupId": row["alternative_group_id"],
                "currentRevisionId": row["current_revision_id"],
            }
            for row in self.db.all(
                "SELECT * FROM story_artifacts WHERE project_id=? "
                "ORDER BY artifact_type,stable_key,id",
                (project_id,),
            )
        ]
        by_id = {item["artifactId"]: item for item in projection}
        for step in reversed(list(applied_steps)):
            item = by_id.get(step["artifactId"])
            if item is None:
                raise StoryboardWorkbenchError(
                    "storyboard_workbench_output_collision",
                    "materialized prefix output is missing from the Storyboard projection",
                )
            if step["kind"] == "create-proposed-artifact":
                projection.remove(item)
                del by_id[step["artifactId"]]
            elif step["kind"] == "append-proposed-revision":
                item["currentRevisionId"] = step["expectedParentRevisionId"]
            else:
                raise StoryboardWorkbenchError(
                    "storyboard_workbench_record_tampered",
                    "materialization manifest contains an unsupported step kind",
                )
        return _digest(projection)

    @staticmethod
    def _same_materialization(
        actual: Mapping[str, Any],
        expected: Mapping[str, Any],
    ) -> bool:
        return all(
            actual.get(key) == expected.get(key)
            for key in (
                "artifactId", "artifactType", "revisionId", "revisionNumber",
                "revisionRecordDigest", "decisionState", "payloadDigest",
            )
        )

    def _assert_source_current(
        self,
        command: Mapping[str, Any],
    ) -> None:
        project_id = command["projectId"]
        manifest = command["materializationManifest"]
        expected_head = {
            "manuscriptVersionId": manifest["source"]["manuscriptVersionId"],
            "manuscriptDigest": manifest["source"]["manuscriptDigest"],
        }
        if self._head(project_id) != expected_head:
            raise StoryboardWorkbenchError(
                "storyboard_workbench_source_stale",
                "accepted manuscript changed before the remaining proposal steps materialized",
            )
        for source in manifest["source"]["artifactRevisions"]:
            artifact = self.storyboards.get(project_id, source["artifactId"])
            if artifact is None or artifact["currentRevisionId"] != source["revisionId"]:
                raise StoryboardWorkbenchError(
                    "storyboard_workbench_source_stale",
                    "a source Story Artifact changed before the remaining proposal steps materialized",
                    details={"artifactId": source["artifactId"]},
                )

    def _materialize_step(
        self,
        command: Mapping[str, Any],
        step: Mapping[str, Any],
        actor_id: str,
    ) -> dict[str, Any]:
        self._assert_source_current(command)
        project_id = command["projectId"]
        manifest_id = command["materializationManifest"]["manifestId"]
        provenance = {
            "origin": "deterministic",
            "method": _marker(
                command["commandId"], manifest_id, int(step["ordinal"])
            ),
            "notes": _provenance_notes(command["request"]["operation"]),
        }
        if step["kind"] == "append-proposed-revision":
            artifact = self.storyboards.revise(
                project_id,
                step["artifactId"],
                step["expectedParentRevisionId"],
                payload=step["payload"],
                decision_state="proposed",
                provenance=provenance,
                actor_id=actor_id,
            )
        else:
            links = step["links"]
            hierarchy = links["hierarchy"]
            has_source = bool(hierarchy.get("sourceUnitIds"))
            artifact = self.storyboards.create(
                project_id,
                step["artifactType"],
                step["stableKey"],
                step["payload"],
                decision_state="proposed",
                source_unit_ids=hierarchy["sourceUnitIds"] if has_source else None,
                manuscript_version_id=hierarchy.get("manuscriptVersionId") if has_source else None,
                hierarchy_projection_digest=hierarchy.get("projectionDigest") if has_source else None,
                story_object_ids=links["storyObjectIds"],
                card_refs=links["cardRefs"],
                run_ids=links["runIds"],
                parent_artifact_id=links.get("parentArtifactId"),
                provenance=provenance,
                actor_id=actor_id,
            )
        revision = artifact["revision"]
        return {
            "artifactId": artifact["artifactId"],
            "artifactType": artifact["artifactType"],
            "revisionId": revision["revisionId"],
            "revisionNumber": revision["revisionNumber"],
            "revisionRecordDigest": revision["recordDigest"],
            "decisionState": revision["decisionState"],
            "payloadDigest": _digest(revision["payload"]),
            "discoveredAfterRestart": False,
        }

    def _resume(
        self,
        project_id: str,
        command_id: str,
        *,
        actor_id: str,
    ) -> dict[str, Any]:
        command, checkpoints = self._load(project_id, command_id)
        if checkpoints[-1]["status"] in {"completed", "blocked"}:
            return self.get(project_id, command_id)
        try:
            manifest = command["materializationManifest"]
            expected_head = {
                "manuscriptVersionId": manifest["source"]["manuscriptVersionId"],
                "manuscriptDigest": manifest["source"]["manuscriptDigest"],
            }
            if self._head(project_id) != expected_head:
                raise StoryboardWorkbenchError(
                    "storyboard_workbench_source_stale",
                    "accepted manuscript changed before workbench recovery",
                )
            steps = {
                int(item["ordinal"]): item for item in manifest["steps"]
            }
            completed_ordinals: set[int] = set()
            applied_steps: list[Mapping[str, Any]] = []
            for checkpoint in checkpoints:
                if checkpoint["status"] != "step-materialized":
                    continue
                ordinal = int(checkpoint["stepOrdinal"])
                step = steps[ordinal]
                discovered = self._discover_step(project_id, command, step)
                if (
                    discovered is None
                    or not self._same_materialization(
                        discovered, checkpoint["materialization"] or {}
                    )
                ):
                    raise StoryboardWorkbenchError(
                        "storyboard_workbench_output_collision",
                        "checkpointed materialization is not the exact current command output",
                    )
                completed_ordinals.add(ordinal)
                applied_steps.append(step)
            for step in command["materializationManifest"]["steps"]:
                ordinal = int(step["ordinal"])
                if ordinal in completed_ordinals:
                    continue
                materialization = self._discover_step(project_id, command, step)
                if materialization is None:
                    if (
                        self._projection_baseline_digest(project_id, applied_steps)
                        != manifest["source"]["storyboardProjectionDigest"]
                    ):
                        raise StoryboardWorkbenchError(
                            "storyboard_workbench_source_stale",
                            "Storyboard projection changed outside the sealed command prefix",
                        )
                    materialization = self._materialize_step(command, step, actor_id)
                candidate_steps = [*applied_steps, step]
                if (
                    self._projection_baseline_digest(project_id, candidate_steps)
                    != manifest["source"]["storyboardProjectionDigest"]
                ):
                    raise StoryboardWorkbenchError(
                        "storyboard_workbench_source_stale",
                        "Storyboard projection changed outside the sealed command prefix",
                    )
                materialization["storyboardProjectionDigestAfter"] = (
                    self.storyboards.projection_digest(project_id)
                )
                self._append_checkpoint(
                    project_id,
                    command_id,
                    "step-materialized",
                    step_ordinal=ordinal,
                    materialization=materialization,
                    expected_storyboard_projection_digest=materialization[
                        "storyboardProjectionDigestAfter"
                    ],
                    require_sealed_manuscript_head=True,
                    actor_id=actor_id,
                )
                applied_steps = candidate_steps
            if (
                self._projection_baseline_digest(project_id, applied_steps)
                != manifest["source"]["storyboardProjectionDigest"]
            ):
                raise StoryboardWorkbenchError(
                    "storyboard_workbench_source_stale",
                    "Storyboard projection changed outside the sealed command prefix",
                )
            final_projection_digest = self.storyboards.projection_digest(project_id)
            self._append_checkpoint(
                project_id,
                command_id,
                "completed",
                materialization={
                    "materializedStepCount": command["materializationManifest"]["stepCount"],
                    "finalStoryboardProjectionDigest": final_projection_digest,
                },
                expected_storyboard_projection_digest=final_projection_digest,
                require_sealed_manuscript_head=True,
                actor_id=actor_id,
            )
        except StoryboardWorkbenchError as error:
            if error.code in {
                "storyboard_workbench_record_tampered",
                "storyboard_workbench_checkpoint_tampered",
            }:
                raise
            self._append_checkpoint(
                project_id,
                command_id,
                "blocked",
                materialization=None,
                reason_code=error.code,
                actor_id=actor_id,
            )
        except StoryboardError:
            self._append_checkpoint(
                project_id,
                command_id,
                "blocked",
                materialization=None,
                reason_code="storyboard_workbench_materialization_blocked",
                actor_id=actor_id,
            )
        return self.get(project_id, command_id)

    def submit(
        self,
        project_id: str,
        value: Mapping[str, Any],
        *,
        actor_id: str = "requester:local-cli",
    ) -> dict[str, Any]:
        _identifier(actor_id, "actorId")
        request, sources, steps = self._normalize_request(project_id, value)
        now = utc_now()
        manifest = self._manifest(project_id, request, sources, steps, now)
        self._persist_command(project_id, request, manifest, actor_id, now)
        return self._resume(project_id, request["commandId"], actor_id=actor_id)

    def get(self, project_id: str, command_id: str) -> dict[str, Any]:
        command, checkpoints = self._load(project_id, command_id)
        current = checkpoints[-1]
        materialized = [
            item["materialization"]
            for item in checkpoints
            if item["status"] == "step-materialized"
        ]
        source = command["materializationManifest"]["source"]
        head = self._head(project_id)
        source_artifacts_current = all(
            (
                (artifact := self.storyboards.get(project_id, item["artifactId"])) is not None
                and artifact["currentRevisionId"] == item["revisionId"]
            )
            for item in source["artifactRevisions"]
        )
        return {
            "ok": True,
            "schemaVersion": AGGREGATE_VERSION,
            "storeVersion": STORE_VERSION,
            "command": command,
            "state": {
                "status": current["status"],
                "currentCheckpointId": current["checkpointId"],
                "currentCheckpointDigest": current["recordDigest"],
                "checkpointCount": len(checkpoints),
                "materializedStepCount": len(materialized),
                "stepCount": command["materializationManifest"]["stepCount"],
                "restartRecoverable": current["status"] in {"submitted", "step-materialized"},
                "sourceStillCurrent": (
                    head["manuscriptVersionId"] == source["manuscriptVersionId"]
                    and head["manuscriptDigest"] == source["manuscriptDigest"]
                    and source_artifacts_current
                ),
            },
            "materializations": materialized,
            "checkpoints": checkpoints,
            "authority": _copy(AUTHORITY),
        }

    def list(self, project_id: str) -> dict[str, Any]:
        self._head(project_id)
        rows = self.db.all(
            """SELECT id FROM storyboard_workbench_commands
               WHERE project_id=? ORDER BY sequence DESC""",
            (project_id,),
        )
        items = [self.get(project_id, row["id"]) for row in rows]
        return {
            "ok": True,
            "schemaVersion": LIST_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "count": len(items),
            "items": items,
            "authority": _copy(AUTHORITY),
        }

    def replay(self, project_id: str, command_id: str) -> dict[str, Any]:
        aggregate = self.get(project_id, command_id)
        failures: list[str] = []
        steps = {
            int(step["ordinal"]): step
            for step in aggregate["command"]["materializationManifest"]["steps"]
        }
        for checkpoint in aggregate["checkpoints"]:
            if checkpoint["status"] != "step-materialized":
                continue
            step = steps[int(checkpoint["stepOrdinal"])]
            try:
                discovered = self._discover_step(
                    project_id, aggregate["command"], step
                )
            except StoryboardWorkbenchError as error:
                failures.append(f"step {step['ordinal']} output invalid: {error.code}")
                continue
            expected = checkpoint["materialization"] or {}
            if discovered is None:
                failures.append(f"step {step['ordinal']} output is missing")
            elif any(
                discovered.get(key) != expected.get(key)
                for key in (
                    "artifactId", "artifactType", "revisionId", "revisionNumber",
                    "revisionRecordDigest", "decisionState", "payloadDigest",
                )
            ):
                failures.append(f"step {step['ordinal']} checkpoint output mismatch")
        return {
            "ok": not failures,
            "schemaVersion": REPLAY_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "commandId": command_id,
            "status": aggregate["state"]["status"],
            "commandRecordDigest": aggregate["command"]["recordDigest"],
            "manifestDigest": aggregate["command"]["materializationManifestDigest"],
            "checkpointCount": aggregate["state"]["checkpointCount"],
            "materializedStepCount": aggregate["state"]["materializedStepCount"],
            "appendOnlyChainValid": not failures,
            "recordDigestsValid": not failures,
            "outputsValid": not failures,
            "failures": failures,
            "sourceStillCurrent": aggregate["state"]["sourceStillCurrent"],
            "manuscriptMutationPerformed": False,
            "acceptedHeadMutationPerformed": False,
            "canonMutationPerformed": False,
            "deterministic": True,
            "authority": _copy(AUTHORITY),
        }

    def recover(
        self,
        project_id: str,
        *,
        actor_id: str = "system:storyboard-workbench-recovery",
    ) -> dict[str, Any]:
        _identifier(actor_id, "actorId")
        self._head(project_id)
        rows = self.db.all(
            """SELECT id FROM storyboard_workbench_commands
               WHERE project_id=? ORDER BY sequence""",
            (project_id,),
        )
        recovered: list[str] = []
        completed: list[str] = []
        blocked: list[str] = []
        corrupt: list[str] = []
        writes = 0
        for row in rows:
            command_id = row["id"]
            try:
                before = self.get(project_id, command_id)
                if before["state"]["status"] in {"submitted", "step-materialized"}:
                    checkpoint_count = before["state"]["checkpointCount"]
                    after = self._resume(project_id, command_id, actor_id=actor_id)
                    writes += after["state"]["checkpointCount"] - checkpoint_count
                    recovered.append(command_id)
                else:
                    after = before
                replay = self.replay(project_id, command_id)
                if not replay["ok"]:
                    corrupt.append(command_id)
                elif after["state"]["status"] == "completed":
                    completed.append(command_id)
                elif after["state"]["status"] == "blocked":
                    blocked.append(command_id)
            except StoryboardWorkbenchError as error:
                if error.code in {
                    "storyboard_workbench_record_tampered",
                    "storyboard_workbench_checkpoint_tampered",
                    "storyboard_workbench_output_collision",
                }:
                    corrupt.append(command_id)
                else:
                    blocked.append(command_id)
        return {
            "ok": not corrupt,
            "schemaVersion": RECOVERY_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "commandCount": len(rows),
            "recoveredCommandIds": recovered,
            "completedCommandIds": completed,
            "blockedCommandIds": blocked,
            "corruptCommandIds": corrupt,
            "checkpointWritesPerformed": writes,
            "writePerformed": writes > 0,
            "repairScope": "missing-workbench-checkpoints-and-unmaterialized-proposal-steps-only",
            "manuscriptMutationPerformed": False,
            "acceptedHeadMutationPerformed": False,
            "canonMutationPerformed": False,
            "authority": _copy(AUTHORITY),
        }


__all__ = [
    "AGGREGATE_VERSION",
    "AUTHORITY",
    "CHECKPOINT_VERSION",
    "COMMAND_REQUEST_VERSION",
    "COMMAND_VERSION",
    "LIST_VERSION",
    "MANIFEST_VERSION",
    "RECOVERY_VERSION",
    "REPLAY_VERSION",
    "STORE_VERSION",
    "StoryboardWorkbenchError",
    "StoryboardWorkbenchStore",
]
