from __future__ import annotations

import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class StoryboardWorkbenchAdversarialUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.javascript = (ROOT / "web" / "app.js").read_text(encoding="utf-8")

    def run_node(self, source: str) -> None:
        completed = subprocess.run(
            ["node", "-e", source],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, completed.returncode, completed.stderr or completed.stdout)

    def slice(self, start: str, end: str) -> str:
        begin = self.javascript.index(start)
        finish = self.javascript.index(end, begin)
        return self.javascript[begin:finish]

    def test_reverse_outline_selection_and_staged_undo_require_exact_revision(self) -> None:
        outline_helpers = self.slice(
            "function reverseOutlineCardForUnit",
            "function reverseOutlineFieldsHtml",
        )
        current_artifact = self.slice(
            "function currentStoryboardWorkbenchArtifact",
            "function storyboardWorkbenchHierarchyKey",
        )
        hydration = self.slice(
            "function hydrateStoryboardWorkbenchDraft",
            "function undoStoryboardWorkbenchStage",
        )
        self.run_node(
            f"""
var state = {{projectId:'project-a',hierarchy:{{manifestId:'hierarchy-a',manuscriptVersionId:'manuscript-a',manuscriptDigest:'e'.repeat(64),projectionDigest:'b'.repeat(64),units:[{{unitId:'unit-a',type:'beat',parentUnitId:'scene-a',ordinal:1,startOffset:0,endOffset:4,contentDigest:'c'.repeat(64),sourceChunkIds:['chunk-a']}}]}},reverseOutline:{{cards:[]}},storyArtifactCatalog:[],selectedReverseOutlineCardId:'unit-a',selectedStoryArtifactId:'prior',selectedStoryArtifactDetail:null}};
var rendered = null;
function $(selector) {{ return {{value:''}}; }}
function renderStoryboardWorkbenchEditor(request) {{ rendered = {{request,source:currentStoryboardWorkbenchArtifact()}}; }}
{outline_helpers}
{current_artifact}
{hydration}
const digestA = 'a'.repeat(64);
const source = {{projectId:'project-a',unitId:'unit-a',unitType:'beat',parentUnitId:'scene-a',ordinal:1,manuscriptVersionId:'manuscript-a',manuscriptDigest:'e'.repeat(64),hierarchyManifestId:'hierarchy-a',hierarchyProjectionDigest:'b'.repeat(64),startOffset:0,endOffset:4,contentDigest:'c'.repeat(64),sourceChunkIds:['chunk-a']}};
const lineage = {{artifactId:'artifact-a',artifactType:'beat',stableKey:'beat-a',currentRevisionId:'revision-a',revisionNumber:1,decisionState:'accepted',recordDigest:digestA,sourceUnitIds:['unit-a'],sourceManuscriptVersionId:'manuscript-a',sourceHierarchyProjectionDigest:'b'.repeat(64)}};
const artifact = {{projectId:'project-a',artifactId:'artifact-a',artifactType:'beat',stableKey:'beat-a',currentRevisionId:'revision-a',revision:{{artifactId:'artifact-a',revisionId:'revision-a',revisionNumber:1,decisionState:'accepted',recordDigest:digestA,links:{{hierarchy:{{manifestId:'hierarchy-a',manuscriptVersionId:'manuscript-a',projectionDigest:'b'.repeat(64),sourceUnitIds:['unit-a']}}}}}}}};
const card = {{cardType:'beat',sourceBinding:source,artifactLineage:lineage}};
state.reverseOutline.cards = [card]; state.storyArtifactCatalog = [artifact];
if (!bindStoryboardWorkbenchToReverseOutlineCard(card) || currentStoryboardWorkbenchArtifact()?.artifactId !== 'artifact-a') throw new Error('exact selection was rejected');
state.selectedReverseOutlineCardId = null;
if (currentStoryboardWorkbenchArtifact() !== null) throw new Error('unselected reverse-outline source remained stageable');
state.selectedReverseOutlineCardId = 'unit-a';
state.hierarchy = {{...state.hierarchy,manuscriptVersionId:'manuscript-new'}};
if (currentStoryboardWorkbenchArtifact() !== null) throw new Error('source remained stageable after hierarchy advance');
state.hierarchy = {{...state.hierarchy,manuscriptVersionId:'manuscript-a'}};
state.storyArtifactCatalog = [{{...artifact,currentRevisionId:'revision-b',revision:{{...artifact.revision,revisionId:'revision-b',recordDigest:'d'.repeat(64)}}}}];
if (bindStoryboardWorkbenchToReverseOutlineCard(card) !== null || currentStoryboardWorkbenchArtifact() !== null || state.selectedStoryArtifactId !== null) throw new Error('stale lineage fell forward');
state.selectedStoryArtifactId = 'prior'; state.storyboardWorkbenchSourceBinding = {{artifactId:'prior'}};
if (bindStoryboardWorkbenchToReverseOutlineCard({{...card,artifactLineage:null}}) !== null || state.selectedStoryArtifactId !== null) throw new Error('missing lineage retained prior target');
state.storyArtifactCatalog = [artifact];
const request = {{operation:'edit',rationale:'restore A',operationPayload:{{artifactId:'artifact-a',expectedRevisionId:'revision-a',payload:{{title:'A'}}}}}};
hydrateStoryboardWorkbenchDraft(request);
if (state.selectedStoryArtifactId !== 'artifact-a' || rendered?.source?.currentRevisionId !== 'revision-a' || !storyboardWorkbenchDraftSourcesCurrent(request)) throw new Error('undo hydration did not restore exact source');
state.storyArtifactCatalog = [{{...artifact,currentRevisionId:'revision-b',revision:{{...artifact.revision,revisionId:'revision-b',recordDigest:'d'.repeat(64)}}}}];
hydrateStoryboardWorkbenchDraft(request);
if (state.selectedStoryArtifactId !== null || rendered?.source !== null || storyboardWorkbenchDraftSourcesCurrent(request)) throw new Error('stale undo was not preview-only');
state.storyArtifactCatalog = [{{...artifact,projectId:'project-b'}}];
hydrateStoryboardWorkbenchDraft(request);
if (state.selectedStoryArtifactId !== null || rendered?.source !== null || storyboardWorkbenchDraftSourcesCurrent(request)) throw new Error('foreign-project undo source was displayed');
"""
        )

    def test_command_aggregate_verifier_rejects_cross_identity_responses(self) -> None:
        verifier = self.slice(
            "function storyboardWorkbenchAuthorityValid",
            "function storyboardWorkbenchHierarchyKey",
        )
        self.run_node(
            f"""
const cryptoModule = require('node:crypto');
var state = {{projectId:'project-a',storyArtifactCatalog:[]}};
async function sha256Text(value) {{ return cryptoModule.createHash('sha256').update(value, 'utf8').digest('hex'); }}
const storyboardWorkbenchRequestVersion = 'hapa.storyboard-workbench-command-request.v1';
const storyboardWorkbenchTemplateVersion = 'hapa.storyboard-workbench-template.v1';
const storyboardWorkbenchAggregateVersion = 'hapa.storyboard-workbench-command-aggregate.v1';
{verifier}
const authority = {{layer:'storyboard-workbench-proposal',proposalOnly:true,materializedDecisionState:'proposed',sourceArtifactRevisionsRemainImmutable:true,manuscriptMutationPerformed:false,acceptedHeadMutationPerformed:false,canonMutationPerformed:false,providerInvocation:'not-invoked',avatarParticipation:'not-invoked'}};
const request = {{schemaVersion:storyboardWorkbenchRequestVersion,commandId:'command-a',operation:'edit',rationale:'Exact request',expectedManuscriptVersionId:'manuscript-a',expectedManuscriptDigest:'a'.repeat(64),expectedStoryboardProjectionDigest:'b'.repeat(64),operationPayload:{{artifactId:'artifact-a',expectedRevisionId:'revision-a',payload:{{title:'Changed'}}}}}};
(async () => {{
  const aggregate = {{ok:true,schemaVersion:storyboardWorkbenchAggregateVersion,authority,command:{{projectId:'project-a',commandId:'command-a',request,requestDigest:await sha256Text(storyboardWorkbenchCanonicalJson(request)),authority,materializationManifest:{{projectId:'project-a',commandId:'command-a',operation:'edit',source:{{manuscriptVersionId:'manuscript-a',manuscriptDigest:'a'.repeat(64),storyboardProjectionDigest:'b'.repeat(64)}}}}}},checkpoints:[{{commandId:'command-a',authority}}],materializations:[{{decisionState:'proposed'}}]}};
  await verifyStoryboardWorkbenchAggregate(aggregate, request);
  for (const mutate of [
    item => item.command.projectId = 'other-project',
    item => item.command.commandId = 'other-command',
    item => item.command.request.commandId = 'other-command',
    item => item.command.materializationManifest.projectId = 'other-project',
    item => item.command.materializationManifest.commandId = 'other-command',
    item => item.checkpoints[0].commandId = 'other-command',
    item => item.command.request.rationale = 'tampered request',
    item => item.command.requestDigest = '0'.repeat(64),
  ]) {{
    const hostile = structuredClone(aggregate); mutate(hostile);
    let rejected = false; try {{ await verifyStoryboardWorkbenchAggregate(hostile, request); }} catch {{ rejected = true; }}
    if (!rejected) throw new Error('hostile aggregate identity was accepted');
  }}
}})().catch(error => {{ console.error(error); process.exit(1); }});
"""
        )

    def test_foreign_or_stale_generation_inputs_cannot_supply_focus_evidence(self) -> None:
        source_matcher = self.slice(
            "function storyboardSourceMatchesCurrentHierarchy",
            "function exactReverseOutlineArtifact",
        )
        validator = self.slice(
            "function validateStoryboardGenerationInputsForDisplay",
            "function storyboardFindingInScope",
        )
        finding_scope = self.slice(
            "function storyboardFindingInScope",
            "function populateStoryboardGenerationSources",
        )
        evidence = self.slice(
            "function storyboardFocusEvidence",
            "function storyboardFocusUnknown",
        )
        self.run_node(
            f"""
var state = {{projectId:'project-a',hierarchy:{{manifestId:'hierarchy-a',manuscriptVersionId:'manuscript-a',manuscriptDigest:'e'.repeat(64),projectionDigest:'b'.repeat(64),units:[{{unitId:'unit-a',type:'beat',parentUnitId:'scene-a',ordinal:1,startOffset:0,endOffset:4,contentDigest:'c'.repeat(64),sourceChunkIds:['chunk-a']}}]}},storyObjectIndex:[],storyboardFocusSemanticQueue:null,storyboardGenerationInputs:null}};
function storyboardFocusCausalMatches() {{ return []; }}
{source_matcher}
{validator}
{finding_scope}
{evidence}
const valid = {{schemaVersion:'hapa.card-guided-storyboard-inputs.v1',projectId:'project-a',manuscriptVersionId:'manuscript-a',hierarchyManifestId:'hierarchy-a',hierarchyProjectionDigest:'b'.repeat(64),sourceUnits:[{{unitId:'unit-a',unitType:'beat',startOffset:0,endOffset:4,unitDigest:'c'.repeat(64),sourceChunkIds:['chunk-a']}}],semanticCandidates:[{{revisionId:'semantic-a',hierarchyUnitId:'unit-a'}}],cardFindings:[{{protocolRunId:'run-a',analysisRunId:'analysis-a',cardId:'card-a',cardRevisionId:'card-revision-a',evaluationUnitId:'unit-a',eligible:true}}],authority:{{inputDiscoveryOnly:true,canonMutation:false,acceptedHeadWrite:false,avatarParticipation:'not-invoked'}}}};
validateStoryboardGenerationInputsForDisplay(valid);
const selection = {{source:{{projectId:'project-a',unitId:'unit-a',unitType:'beat',parentUnitId:'scene-a',ordinal:1,manuscriptVersionId:'manuscript-a',manuscriptDigest:'e'.repeat(64),hierarchyManifestId:'hierarchy-a',hierarchyProjectionDigest:'b'.repeat(64),startOffset:0,endOffset:4,contentDigest:'c'.repeat(64),sourceChunkIds:['chunk-a']}},artifact:null,lineage:{{runIds:['run-a'],cardRefs:[]}}}};
state.storyboardGenerationInputs = valid;
let result = storyboardFocusEvidence(selection);
if (result.semantic.length !== 1 || result.cards.length !== 1) throw new Error('valid exact evidence was rejected');
for (const hostile of [{{...valid,projectId:'other-project'}},{{...valid,manuscriptVersionId:'old-manuscript'}},{{...valid,hierarchyProjectionDigest:'d'.repeat(64)}},{{...valid,authority:{{...valid.authority,inputDiscoveryOnly:false}}}}]) {{
  let rejected = false; try {{ validateStoryboardGenerationInputsForDisplay(hostile); }} catch {{ rejected = true; }}
  if (!rejected) throw new Error('hostile generation inputs passed load validation');
  state.storyboardGenerationInputs = hostile; result = storyboardFocusEvidence(selection);
  if (result.semantic.length || result.cards.length) throw new Error('foreign or stale focus evidence was attributed');
}}
state.storyboardGenerationInputs = {{...valid,cardFindings:[{{...valid.cardFindings[0],eligible:false,ineligibilityReason:'not bound to the current accepted manuscript head'}}]}};
result = storyboardFocusEvidence(selection);
if (result.cards.length) throw new Error('ineligible stale Card finding was presented as current evidence');
state.storyboardGenerationInputs = valid;
state.storyboardFocusSemanticQueue = {{projectId:'project-a',unitId:'unit-a',manuscriptVersionId:'manuscript-a',items:[{{revisionId:'semantic-cached'}}]}};
state.hierarchy = {{...state.hierarchy,manuscriptVersionId:'manuscript-new'}};
result = storyboardFocusEvidence(selection);
if (result.semantic.length || result.cards.length) throw new Error('evidence survived a current hierarchy advance');
"""
        )


if __name__ == "__main__":
    unittest.main()
