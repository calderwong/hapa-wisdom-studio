const causalVisualState = {view: 'plot', search: '', focus: 'all', limit: 32};

const causalRelationLabels = {
  causes: 'BECAUSE',
  decides: 'CHOICE',
  constrains: 'CONSTRAINS',
  'produces-consequence': 'CONSEQUENCE',
  enables: 'ENABLES',
  prevents: 'PREVENTS',
  'and-then': 'SEQUENCE ONLY',
};

function causalSelection(kind, id) {
  return (state.causalityGraph?.selectionIndex?.items || []).find(item => item.targetKind === kind && item.targetId === id)?.selectionSync || null;
}

function causalNodeLabel(node) {
  const storyIds = causalSelection('node', node.nodeId)?.storyObjectIds || [];
  const linked = storyIds.map(id => state.storyObjectIndex.find(item => item.id === id)).filter(Boolean);
  return linked.map(item => item.payload?.name || item.payload?.title || item.stable_key).filter(Boolean).join(' · ') || node.stableKey;
}

function causalVisualNode(node, extra = '') {
  const selected = state.selectedCausalityTarget?.kind === 'node' && state.selectedCausalityTarget.id === node.nodeId;
  const selection = causalSelection('node', node.nodeId);
  return `<button class="causal-map-node ${extra} ${selected ? 'selected' : ''}" type="button" data-causality-kind="node" data-causality-target="${esc(node.nodeId)}" aria-pressed="${selected}"><span>${esc(node.nodeType)} · ${esc(node.truthStatus)}</span><strong>${esc(causalNodeLabel(node))}</strong><small>${esc(node.stableKey)} · ${formatNumber(selection?.hierarchyUnitIds?.length || 0)} source span${selection?.hierarchyUnitIds?.length === 1 ? '' : 's'}</small></button>`;
}

function causalEdgeClass(edge) {
  if (edge.relationType === 'and-then') return 'is-adjacency';
  if (edge.strength === 'weak' || edge.supportStatus !== 'supported') return 'is-weak';
  if (edge.strength === 'qualified') return 'is-qualified';
  return 'is-causal';
}

function causalVisualEdge(edge) {
  const selected = state.selectedCausalityTarget?.kind === 'edge' && state.selectedCausalityTarget.id === edge.edgeId;
  return `<button class="causal-map-edge ${causalEdgeClass(edge)} ${selected ? 'selected' : ''}" type="button" data-causality-kind="edge" data-causality-target="${esc(edge.edgeId)}" aria-pressed="${selected}"><span>${esc(causalRelationLabels[edge.relationType] || edge.relationType)}</span><small>${esc(edge.strength)} · ${esc(edge.supportStatus)}</small></button>`;
}

function causalTopologicalOrder(nodes, edges) {
  const ids = new Set(nodes.map(node => node.nodeId)); const index = new Map(nodes.map((node, position) => [node.nodeId, position]));
  const causalEdges = edges.filter(edge => edge.relationType !== 'and-then' && ids.has(edge.sourceNodeId) && ids.has(edge.targetNodeId));
  const indegree = new Map(nodes.map(node => [node.nodeId, 0])); const outgoing = new Map(nodes.map(node => [node.nodeId, []]));
  causalEdges.forEach(edge => { indegree.set(edge.targetNodeId, indegree.get(edge.targetNodeId) + 1); outgoing.get(edge.sourceNodeId).push(edge.targetNodeId); });
  const queue = nodes.filter(node => indegree.get(node.nodeId) === 0).sort((a,b) => index.get(a.nodeId) - index.get(b.nodeId)); const ordered = [];
  while (queue.length) {
    const node = queue.shift(); ordered.push(node);
    outgoing.get(node.nodeId).forEach(targetId => { indegree.set(targetId, indegree.get(targetId) - 1); if (indegree.get(targetId) === 0) queue.push(nodes[index.get(targetId)]); });
    queue.sort((a,b) => index.get(a.nodeId) - index.get(b.nodeId));
  }
  const seen = new Set(ordered.map(node => node.nodeId)); return [...ordered, ...nodes.filter(node => !seen.has(node.nodeId))];
}

function causalFilteredProjection() {
  const graph = state.causalityGraph; if (!graph) return {nodes: [], edges: [], totalNodes: 0, truncated: false};
  let nodes = [...graph.nodes]; let edges = [...graph.edges]; const query = causalVisualState.search.trim().toLowerCase();
  if (query) {
    const matchedEdges = new Set(edges.filter(edge => `${edge.edgeId} ${edge.stableKey} ${edge.relationType} ${edge.strength} ${edge.supportStatus}`.toLowerCase().includes(query)).map(edge => edge.edgeId));
    const matchedNodeIds = new Set(nodes.filter(node => `${node.nodeId} ${node.stableKey} ${node.nodeType} ${node.truthStatus} ${causalNodeLabel(node)}`.toLowerCase().includes(query)).map(node => node.nodeId));
    edges.filter(edge => matchedEdges.has(edge.edgeId)).forEach(edge => { matchedNodeIds.add(edge.sourceNodeId); matchedNodeIds.add(edge.targetNodeId); });
    nodes = nodes.filter(node => matchedNodeIds.has(node.nodeId)); edges = edges.filter(edge => matchedEdges.has(edge.edgeId) || (matchedNodeIds.has(edge.sourceNodeId) && matchedNodeIds.has(edge.targetNodeId)));
  }
  if (causalVisualState.focus === 'selected' && state.selectedCausalityTarget) {
    const selected = state.selectedCausalityTarget; const neighborhood = new Set();
    if (selected.kind === 'node') neighborhood.add(selected.id);
    const selectedEdge = selected.kind === 'edge' ? graph.edges.find(edge => edge.edgeId === selected.id) : null;
    if (selectedEdge) { neighborhood.add(selectedEdge.sourceNodeId); neighborhood.add(selectedEdge.targetNodeId); }
    const seeds = new Set(neighborhood);
    graph.edges.forEach(edge => { if (seeds.has(edge.sourceNodeId) || seeds.has(edge.targetNodeId)) { neighborhood.add(edge.sourceNodeId); neighborhood.add(edge.targetNodeId); } });
    nodes = nodes.filter(node => neighborhood.has(node.nodeId)); edges = edges.filter(edge => neighborhood.has(edge.sourceNodeId) && neighborhood.has(edge.targetNodeId));
  } else if (causalVisualState.focus === 'attention') {
    const attentionEdges = edges.filter(edge => edge.relationType === 'and-then' || edge.strength === 'weak' || ['conflicting','unsupported','adjacency-only'].includes(edge.supportStatus));
    const attentionIds = new Set(attentionEdges.flatMap(edge => [edge.sourceNodeId, edge.targetNodeId]));
    nodes = nodes.filter(node => attentionIds.has(node.nodeId)); edges = attentionEdges;
  }
  const totalNodes = nodes.length; const selectedId = state.selectedCausalityTarget?.kind === 'node' ? state.selectedCausalityTarget.id : null;
  const ordered = causalTopologicalOrder(nodes, edges); let visible = ordered.slice(0, causalVisualState.limit);
  if (selectedId && nodes.some(node => node.nodeId === selectedId) && !visible.some(node => node.nodeId === selectedId)) visible = [...visible.slice(0, Math.max(0, causalVisualState.limit - 1)), nodes.find(node => node.nodeId === selectedId)];
  const visibleIds = new Set(visible.map(node => node.nodeId));
  return {nodes: visible, edges: edges.filter(edge => visibleIds.has(edge.sourceNodeId) && visibleIds.has(edge.targetNodeId)), totalNodes, truncated: totalNodes > visible.length};
}

function causalPlotMarkup(projection) {
  if (!projection.nodes.length) return causalEmptyMarkup('No matching plot-chain objects', 'Change the search or focus. The Studio will not invent a graph when the sealed projection has no match.');
  const steps = projection.nodes.map(node => {
    const links = projection.edges.filter(edge => edge.sourceNodeId === node.nodeId);
    return `<div class="causal-chain-step">${causalVisualNode(node)}${links.length ? `<div class="causal-chain-links">${links.map(causalVisualEdge).join('')}</div>` : ''}</div>`;
  }).join('');
  return `${projection.truncated ? `<p class="causal-truncation-note">Showing the first ${formatNumber(projection.nodes.length)} of ${formatNumber(projection.totalNodes)} matching stable objects. Selection is retained even outside the initial window.</p>` : ''}<div class="causal-plot-chain">${steps}</div>`;
}

function causalCharacterLanes(projection) {
  const characters = state.storyObjectIndex.filter(item => item.object_type === 'character');
  const lanes = characters.map(character => {
    const laneNodes = projection.nodes.filter(node => (causalSelection('node', node.nodeId)?.storyObjectIds || []).includes(character.id));
    return {id: character.id, label: character.payload?.name || character.stable_key, nodes: laneNodes};
  }).filter(lane => lane.nodes.length);
  if (!lanes.length) return causalEmptyMarkup('No exact character-bound graph nodes', 'Character arcs appear only when a sealed node selection names a Character Story Object. The Studio does not infer character ownership from prose or stable keys.');
  return `<div class="causal-lanes">${lanes.map(lane => `<section class="causal-lane-row"><header class="causal-lane-label"><strong>${esc(lane.label)}</strong><small>${esc(lane.id)} · exact Character Story Object reference</small></header><div class="causal-lane-track">${lane.nodes.map(node => causalVisualNode(node)).join('')}</div></section>`).join('')}</div>`;
}

function causalBraidLanes(projection) {
  const counts = new Map(); projection.nodes.forEach(node => (causalSelection('node', node.nodeId)?.storyObjectIds || []).forEach(id => counts.set(id, (counts.get(id) || 0) + 1)));
  const lanes = [...counts].sort((a,b) => b[1] - a[1] || a[0].localeCompare(b[0])).slice(0, 16).map(([id]) => {
    const record = state.storyObjectIndex.find(item => item.id === id); const nodes = projection.nodes.filter(node => (causalSelection('node', node.nodeId)?.storyObjectIds || []).includes(id));
    return {id, label: record?.payload?.name || record?.payload?.title || record?.stable_key || id, type: record?.object_type || 'unresolved story object', nodes};
  });
  if (!lanes.length) return causalEmptyMarkup('No exact story-object braid lanes', 'Subplot lanes require shared Story Object references in the sealed selection index. No subplot identity is inferred from sequence alone.');
  return `<div class="causal-lanes">${lanes.map(lane => `<section class="causal-lane-row"><header class="causal-lane-label"><strong>${esc(lane.label)}</strong><small>${esc(lane.type)} · ${esc(lane.id)} · exact reference lane, not an inferred subplot</small></header><div class="causal-lane-track">${lane.nodes.map(node => causalVisualNode(node, (causalSelection('node', node.nodeId)?.storyObjectIds || []).length > 1 ? 'is-shared' : '')).join('')}</div></section>`).join('')}</div>`;
}

function causalEmptyMarkup(title, message) {
  return `<div class="causal-visual-empty"><strong>${esc(title)}</strong><p>${esc(message)}</p></div>`;
}

function renderCausalVisuals() {
  const graph = state.causalityGraph; const visual = $('#causal-visual-content'); const explorer = $('.causality-explorer', $('#causality-workspace')); if (!visual || !explorer) return;
  $$('#causal-map-toolbar input,#causal-map-toolbar select,#causal-map-toolbar button').forEach(control => control.disabled = false);
  const records = causalVisualState.view === 'records'; explorer.hidden = !records; visual.hidden = records;
  $$('#causal-view-tabs [data-causal-view]').forEach(button => { const selected = button.dataset.causalView === causalVisualState.view; button.classList.toggle('active', selected); button.setAttribute('aria-pressed', String(selected)); });
  if (!graph) { $('#causal-map-count').textContent = 'No sealed graph loaded'; $('#causal-map-show-more').hidden = true; return; }
  const projection = causalFilteredProjection(); const labels = {
    plot: ['CAUSAL ORDER · BODY FREE', 'Plot chain', 'Solid lines are causal; double lines are qualified; amber links need attention; dashed violet links are sequence-only.'],
    arc: ['EXACT CHARACTER REFERENCES', 'Character arcs', 'Tracks appear only for graph nodes explicitly bound to Character Story Objects.'],
    braid: ['EXACT STORY-OBJECT LANES', 'Subplot braid', 'Shared references braid across lanes; lane identity is not an inferred subplot claim.'],
  };
  const [kicker, title, boundary] = labels[causalVisualState.view] || labels.plot;
  $('#causal-visual-kicker').textContent = kicker; $('#causal-visual-title').textContent = title; $('#causal-visual-boundary').textContent = boundary;
  $('#causal-visual-canvas').innerHTML = causalVisualState.view === 'arc' ? causalCharacterLanes(projection) : causalVisualState.view === 'braid' ? causalBraidLanes(projection) : causalPlotMarkup(projection);
  $('#causal-map-count').textContent = `${formatNumber(projection.nodes.length)} shown · ${formatNumber(projection.totalNodes)} matching · ${formatNumber(graph.nodes.length)} total`;
  $('#causal-map-show-more').hidden = !projection.truncated; $('#causal-map-reset').hidden = !causalVisualState.search && causalVisualState.focus === 'all' && causalVisualState.limit === 32;
}

function renderCausalVisualState(kind) {
  const controls = $$('#causal-map-toolbar input,#causal-map-toolbar select,#causal-map-toolbar button'); controls.forEach(control => control.disabled = kind === 'loading');
  if (kind === 'loading') $('#causal-map-count').textContent = 'Loading sealed graph…';
  if (kind === 'unavailable') { $('#causal-map-count').textContent = 'No sealed graph loaded'; $('#causal-visual-canvas').innerHTML = causalEmptyMarkup('Visualization unavailable', 'Load a validated sealed graph; no prose-derived fallback will be synthesized.'); }
}

function bindCausalVisualControls() {
  $$('#causal-view-tabs [data-causal-view]').forEach(button => button.addEventListener('click', () => { causalVisualState.view = button.dataset.causalView; renderCausalityGraph(); }));
  $('#causal-map-search')?.addEventListener('input', event => { causalVisualState.search = event.currentTarget.value; causalVisualState.limit = 32; renderCausalityGraph(); });
  $('#causal-map-focus')?.addEventListener('change', event => { causalVisualState.focus = event.currentTarget.value; causalVisualState.limit = 32; renderCausalityGraph(); });
  $('#causal-map-show-more')?.addEventListener('click', () => { causalVisualState.limit += 32; renderCausalityGraph(); focusSoon($('#causal-visual-title')); });
  $('#causal-map-reset')?.addEventListener('click', () => { causalVisualState.search = ''; causalVisualState.focus = 'all'; causalVisualState.limit = 32; $('#causal-map-search').value = ''; $('#causal-map-focus').value = 'all'; renderCausalityGraph(); });
}

window.renderCausalVisuals = renderCausalVisuals;
window.renderCausalVisualState = renderCausalVisualState;
document.addEventListener('DOMContentLoaded', bindCausalVisualControls);
