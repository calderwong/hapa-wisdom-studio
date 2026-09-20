(() => {
  'use strict';

  const terminalStates = new Set(['partial', 'failed', 'completed', 'cancelled']);
  let projectId = null;
  let timer = null;
  let loading = false;
  let jobs = [];

  const idempotency = prefix => `${prefix}-${crypto.randomUUID?.() || `${Date.now()}-${Math.random().toString(16).slice(2)}`}`;
  const title = value => String(value || '').replaceAll('-', ' ').replace(/\b\w/g, letter => letter.toUpperCase());
  const latestCheckpoint = job => (job.checkpoints || []).filter(item => item.status === 'completed').at(-1);
  const nextUnit = job => (job.plan?.units || []).find(item => !(job.progress?.completedUnitIds || []).includes(item.unitId));

  function panel() {
    return document.querySelector('#ai-job-panel');
  }

  function injectPanel() {
    if (panel()) return;
    const studio = document.querySelector('#view-studio');
    const metrics = document.querySelector('#studio-metrics');
    if (!studio || !metrics) return;
    const section = document.createElement('section');
    section.className = 'panel hapa-panel ai-job-panel';
    section.id = 'ai-job-panel';
    section.setAttribute('aria-labelledby', 'ai-job-title');
    section.innerHTML = `
      <div class="panel-heading ai-job-heading">
        <div><p class="kicker">DURABLE AI WORK · RESTART SAFE</p><h3 id="ai-job-title">Studio work queue</h3></div>
        <div class="ai-job-actions"><span class="status-dot amber" id="ai-job-summary" role="status" aria-live="polite">Choose a project</span><button class="ghost compact" id="ai-job-refresh" type="button">Refresh</button></div>
      </div>
      <p class="ai-job-boundary"><strong>Long work survives a restart.</strong> Each pass records exact units, worker leases, heartbeats, attempts, checkpoints, and result lineage. Cancelling rejects late local results; it does not claim a remote provider was stopped. Completion never accepts prose, moves the manuscript head, changes canon, appends Card Experience, or proves Avatar participation.</p>
      <div class="ai-job-starters" aria-label="Start common background work">
        <button class="secondary compact" type="button" data-ai-job-start="semantic-distillation">Distill manuscript in background</button>
        <button class="secondary compact" type="button" data-ai-job-start="card-answers">Answer all Wisdom Cards in background</button>
        <span>Memory import, compaction, RGB inference, benchmarks, actor/scene work, Card councils, storyboards, and rewrites appear here when started from their bounded Studio workflow, API, or CLI.</span>
      </div>
      <div class="ai-job-list" id="ai-job-list" aria-live="polite"><div class="empty-state">No project is selected.</div></div>`;
    metrics.insertAdjacentElement('afterend', section);
    section.querySelector('#ai-job-refresh').addEventListener('click', () => refresh(true));
    section.querySelectorAll('[data-ai-job-start]').forEach(button => {
      button.addEventListener('click', () => startCommonJob(button.dataset.aiJobStart, button));
    });
    section.addEventListener('click', event => {
      const action = event.target.closest('[data-ai-job-action]');
      if (action) act(action.dataset.aiJobAction, action.dataset.jobId, action);
    });
  }

  function readinessFor(kind) {
    const operation = kind === 'semantic-distillation'
      ? state.readiness?.operations?.semanticDistillation
      : state.readiness?.operations?.cardAnswerCoverage;
    return operation?.available === true;
  }

  function updateStarterState() {
    panel()?.querySelectorAll('[data-ai-job-start]').forEach(button => {
      const ready = readinessFor(button.dataset.aiJobStart);
      button.disabled = !projectId || !ready;
      button.title = !projectId
        ? 'Create or choose a project first.'
        : ready
          ? 'Submit a restart-safe background job.'
          : 'Verify the selected provider for this exact workflow first.';
    });
  }

  async function startCommonJob(kind, button) {
    if (!projectId || loading) return;
    const prior = button.textContent;
    button.disabled = true;
    button.textContent = 'Queuing…';
    const input = kind === 'semantic-distillation'
      ? {unitType: 'scene'}
      : {cardsPerRequest: 20};
    try {
      const result = await api(`/v1/projects/${encodeURIComponent(projectId)}/ai-jobs`, {
        method: 'POST',
        body: JSON.stringify({kind, idempotencyKey: idempotency(`ui-${kind}`), input}),
      });
      toast(`${title(kind)} queued · exact progress will remain here after a restart`);
      jobs = [result.job, ...jobs.filter(item => item.jobId !== result.job.jobId)];
      render();
      schedule(500);
    } catch (error) {
      toast(error.message, {assertive: true});
    } finally {
      button.textContent = prior;
      updateStarterState();
    }
  }

  async function act(action, jobId, button) {
    if (!projectId || !jobId) return;
    const prior = button.textContent;
    button.disabled = true;
    button.textContent = action === 'cancel' ? 'Requesting…' : 'Resuming…';
    try {
      const result = await api(
        `/v1/projects/${encodeURIComponent(projectId)}/ai-jobs/${encodeURIComponent(jobId)}/${action}`,
        {
          method: 'POST',
          body: JSON.stringify({
            idempotencyKey: idempotency(`ui-${action}`),
            reason: action === 'cancel'
              ? 'Human requested cancellation from the Studio work queue.'
              : 'Human requested an exact checkpoint-preserving resume from the Studio work queue.',
          }),
        },
      );
      jobs = jobs.map(item => item.jobId === jobId ? result.job : item);
      toast(action === 'cancel'
        ? (result.job.cancelRequested ? 'Cancellation recorded · waiting for local worker acknowledgement' : 'Job cancelled')
        : 'New retry attempt queued · completed units will not repeat');
      render();
      schedule(350);
    } catch (error) {
      toast(error.message, {assertive: true});
      button.disabled = false;
      button.textContent = prior;
    }
  }

  function participantLine(checkpoint) {
    const participant = checkpoint?.publicResult?.providerParticipation;
    if (participant?.participated === true) {
      return `Verified result: ${esc(participant.providerId || 'provider')} · ${esc(participant.modelId || 'model')} · Avatar not invoked`;
    }
    const implementation = checkpoint?.publicResult?.implementationParticipant;
    if (implementation) {
      return `Implementation: ${esc(implementation.participantType || 'validated participant')} · Avatar not invoked`;
    }
    return 'The job ledger itself claims no provider or Avatar participation.';
  }

  function renderJob(job) {
    const progress = job.progress || {};
    const percent = Math.max(0, Math.min(100, Number(progress.percent || 0)));
    const checkpoint = latestCheckpoint(job);
    const next = nextUnit(job);
    const stateLabel = job.cancelRequested ? 'Cancellation requested' : title(job.state);
    const action = job.active
      ? `<button class="ghost compact" type="button" data-ai-job-action="cancel" data-job-id="${esc(job.jobId)}">Cancel</button>`
      : job.resumable
        ? `<button class="secondary compact" type="button" data-ai-job-action="resume" data-job-id="${esc(job.jobId)}">Resume exact work</button>`
        : '';
    const unitLabel = next
      ? `Next: ${esc(next.label)} · ${esc((next.affectedUnitIds || []).slice(0, 4).join(', '))}`
      : job.state === 'completed'
        ? 'All exact units completed.'
        : 'No pending unit is currently projected.';
    return `<article class="ai-job-card is-${esc(job.state)}" data-job-id="${esc(job.jobId)}">
      <div class="ai-job-card-head"><div><span class="ai-job-kind">${esc(title(job.kind))}</span><h4>${esc(stateLabel)}</h4></div><div class="ai-job-card-actions">${action}</div></div>
      <div class="ai-job-progress-line"><progress value="${percent}" max="100" aria-label="${esc(title(job.kind))} progress">${percent}%</progress><strong>${percent.toFixed(percent % 1 ? 1 : 0)}%</strong></div>
      <p>${formatNumber(progress.completedUnitCount)} completed · ${formatNumber(progress.failedUnitCount)} failed · ${formatNumber(progress.totalUnitCount)} exact units · attempt ${formatNumber(job.attemptCount)}</p>
      <p class="ai-job-next">${unitLabel}</p>
      <small>${participantLine(checkpoint)}</small>
      <details><summary>Lease, attempt, and checkpoint lineage</summary><div class="ai-job-lineage">${(job.leases || []).map(lease => `<span>Lease · ${esc(lease.disposition || 'unreleased')} · ${lease.heartbeatCount || 0} heartbeats · expires ${esc(lease.expiresAt)}</span>`).join('')}${(job.attempts || []).map(attempt => `<span>Attempt ${attempt.attemptNumber} · ${esc(attempt.trigger)} · ${esc(attempt.attemptId)}</span>`).join('') || '<span>No attempt record.</span>'}${(job.checkpoints || []).slice(-8).map(item => `<span>${esc(item.status)} · ${esc(item.unitId)} · attempt ${item.attemptNumber}</span>`).join('')}</div></details>
    </article>`;
  }

  function render() {
    injectPanel();
    const list = document.querySelector('#ai-job-list');
    const summary = document.querySelector('#ai-job-summary');
    if (!list || !summary) return;
    updateStarterState();
    if (!projectId) {
      summary.textContent = 'Choose a project';
      summary.className = 'status-dot amber';
      list.innerHTML = '<div class="empty-state">Create or choose a writing project to start durable AI work.</div>';
      return;
    }
    const active = jobs.filter(job => !terminalStates.has(job.state)).length;
    summary.textContent = active ? `${active} active · ${jobs.length} recorded` : `${jobs.length} recorded · none active`;
    summary.className = `status-dot${active ? ' amber' : ''}`;
    list.innerHTML = jobs.length
      ? jobs.map(renderJob).join('')
      : '<div class="empty-state">No durable AI work yet. Start a background pass when the matching provider is verified.</div>';
  }

  function schedule(delay) {
    clearTimeout(timer);
    timer = window.setTimeout(() => refresh(), delay);
  }

  async function refresh(force = false) {
    injectPanel();
    const nextProject = state.projectId || null;
    if (nextProject !== projectId) {
      projectId = nextProject;
      jobs = [];
      force = true;
    }
    if (!projectId || loading) {
      render();
      schedule(1500);
      return;
    }
    loading = true;
    try {
      const result = await api(`/v1/projects/${encodeURIComponent(projectId)}/ai-jobs`);
      jobs = result.items || [];
      render();
    } catch (error) {
      if (force) toast(error.message);
      const list = document.querySelector('#ai-job-list');
      if (list) list.innerHTML = `<div class="empty-state">Could not load durable work: ${esc(error.message)}</div>`;
    } finally {
      loading = false;
      schedule(jobs.some(job => job.active) ? 1200 : 5000);
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    injectPanel();
    render();
    schedule(250);
  });
})();
