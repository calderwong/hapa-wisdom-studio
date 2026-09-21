(() => {
  'use strict';

  const terminalStates = new Set(['partial', 'failed', 'completed', 'cancelled']);
  let projectId = null;
  let timer = null;
  let loading = false;
  let jobs = [];
  let telemetry = null;
  let avatarCouncils = [];
  let avatarCouncilLoadError = null;

  const idempotency = prefix => `${prefix}-${crypto.randomUUID?.() || `${Date.now()}-${Math.random().toString(16).slice(2)}`}`;
  const title = value => String(value || '').replaceAll('-', ' ').replace(/\b\w/g, letter => letter.toUpperCase());
  const latestCheckpoint = job => (job.checkpoints || []).filter(item => item.status === 'completed').at(-1);
  const nextUnit = job => (job.plan?.units || []).find(item => !(job.progress?.completedUnitIds || []).includes(item.unitId));
  const attentionStates = new Set(['partial', 'failed']);

  function lastHeartbeat(job) {
    const lease = job.activeLease || (job.leases || []).at(-1);
    return (lease?.heartbeats || []).at(-1)?.createdAt || lease?.acquiredAt || job.createdAt;
  }

  function relativeTime(value) {
    const timestamp = Date.parse(value || '');
    if (!Number.isFinite(timestamp)) return 'update time unavailable';
    const seconds = Math.max(0, Math.floor((Date.now() - timestamp) / 1000));
    if (seconds < 60) return `updated ${seconds}s ago`;
    if (seconds < 3600) return `updated ${Math.floor(seconds / 60)}m ago`;
    if (seconds < 86400) return `updated ${Math.floor(seconds / 3600)}h ago`;
    return `updated ${Math.floor(seconds / 86400)}d ago`;
  }

  function elapsedTime(value) {
    const timestamp = Date.parse(value || '');
    if (!Number.isFinite(timestamp)) return 'elapsed time unavailable';
    const seconds = Math.max(0, Math.floor((Date.now() - timestamp) / 1000));
    if (seconds < 60) return `${seconds}s elapsed`;
    if (seconds < 3600) return `${Math.floor(seconds / 60)}m elapsed`;
    if (seconds < 86400) return `${Math.floor(seconds / 3600)}h elapsed`;
    return `${Math.floor(seconds / 86400)}d elapsed`;
  }

  function sourceVersion(job) {
    return job.request?.input?.manuscriptVersionId || job.request?.input?.sourceVersionId || null;
  }

  function sourceIsStale(job) {
    const requested = sourceVersion(job);
    const current = state.manuscriptVersion?.id || state.hierarchy?.manuscriptVersionId || null;
    return Boolean(requested && current && requested !== current);
  }

  function jobStateCopy(job) {
    const progress = job.progress || {};
    if (sourceIsStale(job)) return {
      label: `Source changed · ${title(job.state)}`,
      guidance: 'This run is preserved against an older manuscript version. Inspect it as historical evidence; start fresh work for the current source.',
      intent: 'danger',
    };
    if (job.cancelRequested) return {
      label: 'Stop requested',
      guidance: 'Waiting for the local worker to acknowledge the request. Work is not labeled stopped yet.',
      intent: 'warning',
    };
    const states = {
      queued: [Number(job.attemptCount) > 1 ? 'Restart queued' : 'Queued', Number(job.attemptCount) > 1 ? 'A new attributable attempt will reuse completed checkpoints and run only remaining work.' : 'Waiting for local inference. The source and accepted head remain unchanged.', 'warning'],
      retry: ['Retry queued', 'Completed checkpoints will be reused; only remaining work runs again.', 'warning'],
      running: [Number(job.attemptCount) > 1 ? 'Restarted · Running' : 'Running', 'Exact persisted units are in progress. Leaving this screen does not duplicate the job.', 'active'],
      partial: [`Partial · ${formatNumber(progress.completedUnitCount)} saved · ${formatNumber(progress.failedUnitCount)} failed`, 'Successful checkpoints are preserved. Resume retries remaining or failed units only.', 'danger'],
      failed: ['Failed', 'No completed checkpoint is erased. Inspect the receipt before starting a new attempt.', 'danger'],
      cancelled: ['Stopped · saved work preserved', 'The local worker acknowledged cancellation. Resume creates a new attributable attempt.', 'resting'],
      completed: ['Proposal ready', 'Generation completed. No prose, accepted head, canon, or Card Experience was accepted automatically.', 'success'],
    };
    const [label, guidance, intent] = states[job.state] || [title(job.state), 'The durable ledger retains this exact state.', 'resting'];
    return {label, guidance, intent};
  }

  function panel() {
    return document.querySelector('#ai-job-panel');
  }

  function activityDialog() {
    return document.querySelector('#studio-activity-dialog');
  }

  function bindActivityDialog() {
    const dialog = activityDialog();
    const open = document.querySelector('#studio-activity-button');
    const close = document.querySelector('#studio-activity-close');
    const refreshButton = document.querySelector('#studio-activity-refresh');
    if (!dialog || !open || open.dataset.bound === 'true') return;
    open.dataset.bound = 'true';
    open.addEventListener('click', () => {
      renderActivity();
      if (!dialog.open) dialog.showModal();
      refresh(true);
    });
    close?.addEventListener('click', () => dialog.close());
    refreshButton?.addEventListener('click', () => refresh(true));
    dialog.addEventListener('click', event => {
      const action = event.target.closest('[data-ai-job-action]');
      const council = event.target.closest('[data-avatar-council-open]');
      if (action) act(action.dataset.aiJobAction, action.dataset.jobId, action);
      if (council) openAvatarCouncilRecovery(council.dataset.avatarCouncilOpen);
    });
  }

  function councilIsActive(council) {
    return council?.terminal === false;
  }

  function councilNeedsAttention(council) {
    if (!council?.terminal) return false;
    if (council.state === 'completed' && council.seal && council.completion?.allVerifiedExecuted === true) return false;
    return council.recovery?.state !== 'successor-created';
  }

  function councilActivityItems() {
    return avatarCouncils.filter(council => councilIsActive(council) || councilNeedsAttention(council));
  }

  function councilStateCopy(council) {
    if (councilIsActive(council)) {
      const cancelling = (council.seats || []).filter(seat => seat.status === 'cancel-requested').length;
      return {
        label: cancelling ? 'Cancellation requested · not stopped' : 'Council still running',
        guidance: cancelling
          ? 'The local executor recorded a request. This does not prove Hermes or another remote provider stopped.'
          : 'Wait for every seat to become terminal before linking any replacement attempt.',
        intent: 'warning',
      };
    }
    if (council.recovery?.state === 'materialization-pending') return {
      label: 'Recovery interrupted · local link pending',
      guidance: 'Finish the append-only local successor link. Prior attempts and partial outputs remain immutable.',
      intent: 'danger',
    };
    if (council.recovery?.retryEligible === true) return {
      label: 'Partial Council · recovery available',
      guidance: 'Link already-recorded replacement jobs. This screen does not launch or cancel Hermes.',
      intent: 'danger',
    };
    return {
      label: 'Incomplete Council · inspect recovery',
      guidance: avatarCouncilLoadError
        ? 'The recovery projection is unavailable. The incomplete attempt remains visible and is not treated as a verdict.'
        : 'No complete Council verdict exists. Inspect preserved seats and the exact recovery choices.',
      intent: 'danger',
    };
  }

  function renderCouncilActivity(council) {
    const completion = council.completion || {};
    const failure = council.councilFailure;
    const recovery = council.recovery;
    const copy = councilStateCopy(council);
    const failed = Number(completion.failed || 0) + Number(completion.cancelled || 0) + Number(completion['timed-out'] || 0);
    const seal = council.seal ? 'Council seal present' : 'No Council verdict seal';
    const recoveryState = recovery?.state ? title(recovery.state) : 'Recovery state unavailable';
    const nextAction = recovery?.state === 'materialization-pending'
      ? 'Finish interrupted local successor link'
      : recovery?.retryEligible === true
        ? 'Link existing replacement jobs'
        : councilIsActive(council)
          ? 'Wait, or request executor cancellation separately'
          : 'Inspect preserved attempt evidence';
    return `<article class="ai-job-card avatar-council-activity-card is-${esc(council.state)}" data-council-id="${esc(council.councilId)}" data-intent="${esc(copy.intent)}">
      <div class="ai-job-card-head"><div><span class="ai-job-kind">Avatar Council · proposal evidence</span><h4>${esc(copy.label)}</h4></div><button class="secondary compact" type="button" data-avatar-council-open="${esc(council.councilId)}">Open Council recovery</button></div>
      <p class="ai-job-guidance">${esc(copy.guidance)}</p>
      <p>${formatNumber(completion.verifiedExecuted || 0)} of ${formatNumber(council.seatCount || completion.requested || 0)} independently verified seats · ${formatNumber(failed)} failed/cancelled/timed out · partial results accepted No</p>
      ${failure ? `<p class="avatar-council-activity-failure" role="alert">${esc(failure.message)} Failed seats: ${esc((failure.seatIds || []).join(', ') || 'identity unavailable')}.</p>` : ''}
      <p class="ai-job-scope"><span>Council ID</span><strong>${esc(council.councilId)}</strong><span>Project</span><strong>${esc(council.projectId || 'No project binding')}</strong><span>Verdict</span><strong>${esc(seal)}</strong><span>Recovery</span><strong>${esc(recoveryState)}</strong><span>Next action</span><strong>${esc(nextAction)}</strong></p>
      <small>Accepted-head write No · canon write No · Card Experience write No · remote cancellation confirmed No.</small>
    </article>`;
  }

  function openAvatarCouncilRecovery(councilId) {
    activityDialog()?.close();
    if (typeof activateView === 'function') activateView('council');
    if (typeof loadAvatarCouncils === 'function') loadAvatarCouncils();
    if (typeof loadAvatarCouncilRecovery === 'function') loadAvatarCouncilRecovery();
    let attempts = 0;
    const focusRecovery = () => {
      const recovery = document.querySelector(`[data-recovery-card="${CSS.escape(councilId)}"]`);
      if (!recovery && attempts < 20) {
        attempts += 1;
        window.setTimeout(focusRecovery, 100);
        return;
      }
      const target = recovery || document.querySelector('#avatar-council-recovery-title');
      target?.scrollIntoView({behavior: 'smooth', block: 'start'});
      if (recovery instanceof HTMLElement) recovery.setAttribute('tabindex', '-1');
      target?.focus?.({preventScroll: true});
    };
    window.setTimeout(focusRecovery, 100);
  }

  function runtimeSummary() {
    const readiness = state.readiness;
    const selected = typeof selectedProvider === 'function' ? selectedProvider() : null;
    const stages = ['configured', 'reachable', 'compatible', 'verified'].map(name => {
      const result = typeof providerStage === 'function' ? providerStage(selected, name) : {state:'unknown', label:'Not checked'};
      return `<div class="studio-runtime-stage is-${esc(result.state)}"><span>${esc(title(name))}</span><strong>${esc(result.label)}</strong></div>`;
    }).join('');
    const operationValues = Object.values(readiness?.operations || {});
    const available = operationValues.filter(operation => operation?.available === true).length;
    const total = operationValues.length;
    const readinessCopy = {
      'provider-ready': ['Local AI ready for verified capabilities', 'success'],
      degraded: ['Local AI needs verification', 'warning'],
      deterministic: ['AI unavailable · deterministic writing tools remain available', 'resting'],
      unavailable: ['Studio execution unavailable', 'danger'],
    }[readiness?.state] || ['Readiness needs checking', 'warning'];
    const avatar = state.avatarExecutor;
    const avatarLabel = avatar?.available === true && Number(avatar?.readyBindingCount || 0) > 0
      ? `${formatNumber(avatar.readyBindingCount)} executable binding${Number(avatar.readyBindingCount) === 1 ? '' : 's'}`
      : 'No verified executable binding';
    return `<div class="studio-runtime-heading"><div><span class="studio-runtime-state" data-intent="${readinessCopy[1]}">${esc(readinessCopy[0])}</span><small>${total ? `${available} of ${total} provider-backed capabilities currently available` : 'Capability count unavailable'}</small></div><div><span>Avatar execution</span><strong>${esc(avatarLabel)}</strong><small>Literary quality · not measured by readiness</small></div></div><div class="studio-runtime-stages">${stages}</div><p>${esc(readiness?.message || 'The server has not returned a current readiness explanation.')}</p>`;
  }

  function renderActivity() {
    bindActivityDialog();
    const summary = document.querySelector('#studio-runtime-summary');
    const list = document.querySelector('#studio-activity-list');
    const open = document.querySelector('#studio-activity-button');
    const buttonState = document.querySelector('#studio-activity-button-state');
    const count = document.querySelector('#studio-activity-count');
    if (!summary || !list || !open || !buttonState || !count) return;
    summary.innerHTML = runtimeSummary();
    const councils = councilActivityItems();
    const active = jobs.filter(job => job.active).length + councils.filter(councilIsActive).length;
    const attention = jobs.filter(job => job.cancelRequested || attentionStates.has(job.state)).length + councils.filter(councilNeedsAttention).length;
    const buttonCount = jobs.filter(job => job.active || job.cancelRequested || attentionStates.has(job.state)).length + councils.length;
    count.textContent = String(buttonCount);
    const activityCountLabel = buttonCount ? `${buttonCount} active or attention-needed run${buttonCount === 1 ? '' : 's'}` : 'no active or attention-needed runs';
    count.setAttribute('aria-label', activityCountLabel[0].toUpperCase() + activityCountLabel.slice(1));
    if (attention) buttonState.textContent = `${attention} run${attention === 1 ? '' : 's'} need attention`;
    else if (active) buttonState.textContent = `${active} run${active === 1 ? '' : 's'} active`;
    else buttonState.textContent = state.readiness?.state === 'provider-ready' ? 'Local AI · ready' : 'Activity';
    open.setAttribute('aria-label', `Activity and recovery · ${activityCountLabel}`);
    renderTelemetry();
    const councilHtml = councils.map(renderCouncilActivity).join('');
    const jobHtml = projectId ? jobs.map(job => renderJob(job, {activity: true})).join('') : '';
    const loadWarning = avatarCouncilLoadError
      ? `<div class="empty-state is-warning">Council status unavailable: ${esc(avatarCouncilLoadError.message)} Incomplete Councils are not inferred complete.</div>`
      : '';
    list.innerHTML = councilHtml || jobHtml || loadWarning
      ? `${loadWarning}${councilHtml}${jobHtml}`
      : projectId
        ? '<div class="empty-state">No durable work has been recorded for this project, and no Council needs attention. Starting a verified workflow creates a persisted run here.</div>'
        : '<div class="empty-state">No Council needs attention. Choose a project to inspect its other persisted jobs.</div>';
  }

  function metric(value, suffix = '') {
    return value === null || value === undefined ? 'Unavailable' : `${formatNumber(value)}${suffix}`;
  }

  function renderTelemetry() {
    const node = document.querySelector('#studio-agent-telemetry');
    if (!node) return;
    if (!projectId) {
      node.innerHTML = '<div class="empty-state">Choose a project to inspect its body-free telemetry.</div>';
      return;
    }
    if (!telemetry) {
      node.innerHTML = '<div class="empty-state">Project telemetry is unavailable. No prompt or source body was requested.</div>';
      return;
    }
    const duration = telemetry.executions?.duration || {};
    const tokens = telemetry.executions?.tokens || {};
    const value = telemetry.costToGain || {};
    const calibration = telemetry.calibration || {};
    const regression = telemetry.regression || {};
    node.innerHTML = `<div class="studio-telemetry-grid">
      <article data-intent="${esc(telemetry.runtime?.state === 'ready' ? 'success' : telemetry.runtime?.state === 'slow' || telemetry.runtime?.state === 'degraded' ? 'warning' : 'danger')}"><span>Runtime</span><strong>${esc(title(telemetry.runtime?.state || 'unavailable'))}</strong><small>${formatNumber(telemetry.runtime?.availableOperationCount || 0)} of ${formatNumber(telemetry.runtime?.operationCount || 0)} operations · ${formatNumber(telemetry.runtime?.slowExecutionCount || 0)} slow</small></article>
      <article><span>Latency</span><strong>${metric(duration.meanMs, ' ms mean')}</strong><small>${formatNumber(duration.observedCount || 0)} of ${formatNumber(duration.totalCount || 0)} sealed runs measured · max ${metric(duration.maximumMs, ' ms')}</small></article>
      <article><span>Tokens</span><strong>${esc(title(tokens.state || 'unavailable'))}</strong><small>${esc(tokens.reason || 'No token receipt is available.')}</small></article>
      <article><span>Cost → gain</span><strong>${value.costPerPositiveGain === null || value.costPerPositiveGain === undefined ? 'Unavailable' : `${formatNumber(value.costPerPositiveGain)} cost units / gain`}</strong><small>${formatNumber(value.pairedObservationCount || 0)} paired project Experience observations · not currency</small></article>
      <article><span>Calibration</span><strong>${calibration.meanAbsoluteError === null || calibration.meanAbsoluteError === undefined ? 'Insufficient sample' : `${formatNumber(calibration.meanAbsoluteError)} mean error`}</strong><small>${formatNumber(calibration.sampleCount || 0)} samples · minimum ${formatNumber(calibration.minimumRecommendedSampleCount || 0)}</small></article>
      <article><span>Regression</span><strong>${regression.rate === null || regression.rate === undefined ? 'Unmeasured' : `${formatNumber(regression.rate * 100)}%`}</strong><small>${formatNumber(regression.regressionCount || 0)} of ${formatNumber(regression.assessedCount || 0)} assessed observations</small></article>
    </div><p class="studio-telemetry-boundary">Read-only project aggregates only. Prompt bodies, source prose, provider responses, credentials and custody paths are omitted. Technical metrics do not prove literary quality.</p>`;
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
    const versionInput = state.manuscriptVersion?.id
      ? {manuscriptVersionId: state.manuscriptVersion.id}
      : {};
    const input = kind === 'semantic-distillation'
      ? {...versionInput, unitType: 'scene'}
      : {...versionInput, cardsPerRequest: 20};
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

  function renderJob(job, options = {}) {
    const progress = job.progress || {};
    const percent = Math.max(0, Math.min(100, Number(progress.percent || 0)));
    const checkpoint = latestCheckpoint(job);
    const next = nextUnit(job);
    const copy = jobStateCopy(job);
    const stateLabel = copy.label;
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
    const heartbeat = relativeTime(lastHeartbeat(job));
    const elapsed = elapsedTime(job.createdAt);
    const scope = sourceVersion(job) || job.request?.input?.unitId || job.projectId;
    const currentVersion = state.manuscriptVersion?.id || state.hierarchy?.manuscriptVersionId || null;
    const staleNotice = sourceIsStale(job)
      ? `<p class="ai-job-stale" role="alert">Historical source ${esc(sourceVersion(job))} · current source ${esc(currentVersion)} · current acceptance is blocked</p>`
      : '';
    return `<article class="ai-job-card is-${esc(job.state)}" data-job-id="${esc(job.jobId)}" data-intent="${esc(copy.intent)}">
      <div class="ai-job-card-head"><div><span class="ai-job-kind">${esc(title(job.kind))}</span><h4>${esc(stateLabel)}</h4></div><div class="ai-job-card-actions">${action}</div></div>
      <p class="ai-job-guidance">${esc(copy.guidance)}</p>
      <div class="ai-job-progress-line"><progress value="${percent}" max="100" aria-label="${esc(title(job.kind))} progress">${percent}%</progress><strong>${percent.toFixed(percent % 1 ? 1 : 0)}%</strong></div>
      <p>${formatNumber(progress.completedUnitCount)} completed · ${formatNumber(progress.failedUnitCount)} failed · ${formatNumber(progress.totalUnitCount)} exact units · attempt ${formatNumber(job.attemptCount)}</p>
      <p class="ai-job-next">${unitLabel}</p>${staleNotice}${options.activity ? `<p class="ai-job-scope"><span>Run ID</span><strong>${esc(job.jobId)}</strong><span>Scope / version</span><strong>${esc(scope || 'Recorded project scope')}</strong><span>Elapsed</span><strong>${esc(elapsed)}</strong><span>Heartbeat</span><strong>${esc(heartbeat)}</strong></p>` : ''}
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
      renderActivity();
      return;
    }
    const active = jobs.filter(job => !terminalStates.has(job.state)).length;
    summary.textContent = active ? `${active} active · ${jobs.length} recorded` : `${jobs.length} recorded · none active`;
    summary.className = `status-dot${active ? ' amber' : ''}`;
    list.innerHTML = jobs.length
      ? jobs.map(renderJob).join('')
      : '<div class="empty-state">No durable AI work yet. Start a background pass when the matching provider is verified.</div>';
    renderActivity();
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
      telemetry = null;
      force = true;
    }
    if (loading) {
      render();
      schedule(1500);
      return;
    }
    loading = true;
    try {
      const councilResult = api('/v1/avatar-councils?limit=25')
        .then(async value => {
          const items = value.items || [];
          const projected = await Promise.all(items.map(async council => {
            if (!council.terminal || (council.state === 'completed' && council.seal)) return council;
            try {
              const recovery = await api(`/v1/avatar-councils/${encodeURIComponent(council.councilId)}/recovery`);
              return {...council, recovery};
            } catch (error) {
              return {...council, recoveryError: error.message};
            }
          }));
          return {value: projected};
        })
        .catch(error => ({error}));
      const [result, telemetryResult, councilsResult] = await Promise.all([
        projectId ? api(`/v1/projects/${encodeURIComponent(projectId)}/ai-jobs`) : Promise.resolve({items: []}),
        projectId ? api(`/v1/projects/${encodeURIComponent(projectId)}/agent-telemetry`)
          .then(value => ({value}))
          .catch(error => ({error})) : Promise.resolve({value: null}),
        councilResult,
      ]);
      jobs = result.items || [];
      telemetry = telemetryResult.value || null;
      if (councilsResult.value) avatarCouncils = councilsResult.value;
      avatarCouncilLoadError = councilsResult.error || null;
      render();
      if (force && telemetryResult.error) {
        toast(`Project telemetry unavailable: ${telemetryResult.error.message}`);
      }
      if (force && councilsResult.error) {
        toast(`Council status unavailable: ${councilsResult.error.message}`);
      }
    } catch (error) {
      if (force) toast(error.message);
      const list = document.querySelector('#ai-job-list');
      if (list) list.innerHTML = `<div class="empty-state">Could not load durable work: ${esc(error.message)}</div>`;
      const activityList = document.querySelector('#studio-activity-list');
      if (activityList) activityList.innerHTML = `<div class="empty-state">Could not refresh persisted work: ${esc(error.message)} <button class="ghost compact" type="button" id="studio-activity-inline-retry">Retry</button></div>`;
      document.querySelector('#studio-activity-inline-retry')?.addEventListener('click', () => refresh(true));
    } finally {
      loading = false;
      schedule(jobs.some(job => job.active) || avatarCouncils.some(councilIsActive) ? 1200 : 5000);
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    bindActivityDialog();
    injectPanel();
    render();
    schedule(250);
  });
})();
