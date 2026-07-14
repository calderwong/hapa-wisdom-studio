from __future__ import annotations

import re
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class StoryboardWorkbenchUIContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.javascript = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        cls.styles = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
        start = cls.javascript.index("const storyboardWorkbenchRequestVersion")
        end = cls.javascript.index("async function loadStoryboardGenerationInputs", start)
        cls.workbench_javascript = cls.javascript[start:end]

    def test_surface_exposes_exact_beat_focus_and_two_step_proposal_flow(self) -> None:
        for identifier in (
            "storyboard-focus-panel",
            "storyboard-focus-status",
            "storyboard-focus-actions",
            "storyboard-focus-grid",
            "storyboard-workbench-panel",
            "storyboard-workbench-form",
            "storyboard-workbench-editor",
            "storyboard-workbench-stage-preview",
            "storyboard-workbench-undo",
            "storyboard-workbench-cancel",
            "storyboard-workbench-commit",
            "storyboard-workbench-history",
        ):
            self.assertIn(f'id="{identifier}"', self.html)
        self.assertIn("Synchronization follows stored IDs, never guessed similarity.", self.html)
        self.assertIn("Stage proposal for review", self.html)
        self.assertIn("Create durable proposal", self.html)
        self.assertIn("Nothing staged", self.html)

    def test_edit_split_merge_build_the_closed_template_bound_command(self) -> None:
        for operation in ("edit", "split", "merge"):
            self.assertIn(f'value="{operation}"', self.html)
        for field in (
            "schemaVersion:storyboardWorkbenchRequestVersion",
            "expectedManuscriptVersionId:template.expectedManuscriptVersionId",
            "expectedManuscriptDigest:template.expectedManuscriptDigest",
            "expectedStoryboardProjectionDigest:template.expectedStoryboardProjectionDigest",
            "operationPayload",
        ):
            self.assertIn(field, self.workbench_javascript)
        self.assertIn("source.currentRevisionId", self.workbench_javascript)
        self.assertIn("sort((left,right) => left.artifactId.localeCompare(right.artifactId))", self.workbench_javascript)
        self.assertIn("outputs.length < 2", self.workbench_javascript)
        self.assertIn("new Set(keys).size", self.workbench_javascript)
        self.assertIn("storyboardWorkbenchCompatibleSources", self.workbench_javascript)
        self.assertIn("storyboardWorkbenchHierarchyKey", self.workbench_javascript)

    def test_ui_uses_only_durable_workbench_command_replay_and_recovery_routes(self) -> None:
        for fragment in (
            "/storyboard-workbench/template",
            "/storyboard-workbench/commands`",
            "/storyboard-workbench/commands/${encodeURIComponent(commandId)}/replay",
            "/storyboard-workbench/recover",
        ):
            self.assertIn(fragment, self.workbench_javascript)
        self.assertNotIn("/ingest", self.workbench_javascript)
        self.assertNotIn("/revision-head/decisions", self.workbench_javascript)
        self.assertNotIn("/story-artifacts/${encodeURIComponent", self.workbench_javascript)
        self.assertNotIn("actorId:", self.workbench_javascript)

    def test_authority_is_fail_closed_for_template_command_replay_and_recovery(self) -> None:
        for fragment in (
            "authority?.proposalOnly === true",
            "authority?.materializedDecisionState === 'proposed'",
            "authority?.sourceArtifactRevisionsRemainImmutable === true",
            "authority?.manuscriptMutationPerformed === false",
            "authority?.acceptedHeadMutationPerformed === false",
            "authority?.canonMutationPerformed === false",
            "authority?.providerInvocation === 'not-invoked'",
            "authority?.avatarParticipation === 'not-invoked'",
            "item.decisionState === 'proposed'",
            "replay.outputsValid === true",
            "missing-workbench-checkpoints-and-unmaterialized-proposal-steps-only",
        ):
            self.assertIn(fragment, self.workbench_javascript)
        self.assertIn("cannot edit hierarchy or manuscript prose", self.html)
        self.assertIn("change canon", self.html)
        self.assertIn("claim Avatar participation", self.html)

    def test_local_undo_cancel_and_keyboard_flow_never_claim_persisted_undo(self) -> None:
        self.assertIn('aria-keyshortcuts="Control+Z Meta+Z Escape"', self.html)
        self.assertIn("storyboardWorkbenchStagedHistory.push(request)", self.workbench_javascript)
        self.assertIn("storyboardWorkbenchStagedHistory.pop()", self.workbench_javascript)
        self.assertIn("state.storyboardWorkbenchStagedHistory = []", self.workbench_javascript)
        self.assertIn("event.ctrlKey || event.metaKey", self.workbench_javascript)
        self.assertIn("!editingText", self.workbench_javascript)
        self.assertIn("event.key === 'Escape'", self.workbench_javascript)
        self.assertIn("no durable write occurred", self.workbench_javascript)
        self.assertIn("immutable checkpoints", self.workbench_javascript)

    def test_selected_beat_sync_requires_exact_current_ids_in_every_available_view(self) -> None:
        for fragment in (
            "reverseOutlineCardForUnit(state.selectedReverseOutlineCardId)",
            "exactReverseOutlineArtifact(card)",
            "item.currentRevisionId === binding.currentRevisionId",
            "item.revision?.recordDigest === binding.recordDigest",
            "linkedIds.has(item.id)",
            "item.hierarchyUnitId === selection.source.unitId",
            "semantic-candidates?unitId=${encodeURIComponent(unitId)}",
            "item.sourceBinding?.hierarchyUnitId === unitId",
            "item.review?.canonStatus === 'not-canon'",
            "storyboardFindingInScope(item,sourceUnit)",
            "runIds.has(item.analysisRunId)",
            "cardRefs.has(`${item.cardId}:${item.cardRevisionId}`)",
            "selectionSync?.hierarchyUnitIds",
            "selectionSync?.storyObjectIds",
            "openReverseOutlineSource(selection.source)",
            "selectCausalityTarget(item.targetKind,item.targetId",
            "selectStoryObject(item.id",
            "$('#semantic-unit-select').value = selection.source.unitId",
            "select.value = selection.source.unitId",
        ):
            self.assertIn(fragment, self.workbench_javascript)
        self.assertIn("no exact current Story Object ID", self.workbench_javascript)
        self.assertIn("no current semantic candidate is bound to this exact hierarchy unit ID", self.workbench_javascript)
        self.assertIn("no current sealed Card finding matches both this exact source scope", self.workbench_javascript)

    def test_workbench_and_evidence_fail_closed_on_identity_drift(self) -> None:
        for fragment in (
            "command?.projectId === state.projectId",
            "command?.commandId === request?.commandId",
            "command?.requestDigest === requestDigest",
            "manifest?.projectId === state.projectId",
            "item.commandId === command?.commandId",
            "replay.projectId === state.projectId",
            "replay.commandId === commandId",
            "report.projectId === state.projectId",
            "commands.projectId !== state.projectId",
            "commands.count !== commands.items.length",
            "storyboardGenerationInputsMatchSelection",
            "item.unitDigest === selection.source.contentDigest",
            "item.eligible === true",
        ):
            self.assertIn(fragment, self.workbench_javascript)
        self.assertIn("validateStoryboardGenerationInputsForDisplay", self.javascript)
        self.assertIn("inputs.projectId === state.projectId", self.javascript)
        self.assertIn("inputs.manuscriptVersionId === hierarchy?.manuscriptVersionId", self.javascript)
        self.assertIn("inputs.hierarchyProjectionDigest === hierarchy?.projectionDigest", self.javascript)
        self.assertIn("inputs?.manuscriptVersionId === hierarchy?.manuscriptVersionId", self.javascript)

    def test_keyboard_focus_responsive_layout_and_javascript_syntax(self) -> None:
        for selector in (
            ".storyboard-focus-grid",
            ".storyboard-workbench-layout",
            ".storyboard-workbench-operations",
            ".storyboard-workbench-stage",
            '.storyboard-workbench-command[data-state="completed"]',
        ):
            self.assertIn(selector, self.styles)
        self.assertRegex(
            self.styles,
            re.compile(
                r"@media \(max-width: 720px\).*?\.storyboard-workbench-operations",
                re.DOTALL,
            ),
        )
        completed = subprocess.run(
            ["node", "--check", str(ROOT / "web" / "app.js")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, completed.returncode, completed.stderr)


if __name__ == "__main__":
    unittest.main()
