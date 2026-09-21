(() => {
  const trigger = document.querySelector('#public-docs-button');
  const dialog = document.querySelector('#public-docs-dialog');
  const closeButton = document.querySelector('#public-docs-close');
  const retryButton = document.querySelector('#public-docs-retry');
  const nav = document.querySelector('#public-docs-nav');
  const title = document.querySelector('#public-docs-document-title');
  const source = document.querySelector('#public-docs-source');
  const status = document.querySelector('#public-docs-status');
  const bodyNode = document.querySelector('#public-docs-content');
  if (!trigger || !dialog || !closeButton || !retryButton || !nav || !title || !source || !status || !bodyNode) return;

  let index = null;
  let currentDocumentId = null;

  function setReaderState({heading, provenance, message, body, error = false, retry = false}) {
    title.textContent = heading;
    source.textContent = provenance;
    status.textContent = message;
    status.classList.toggle('is-error', error);
    bodyNode.textContent = body;
    retryButton.hidden = !retry;
  }

  function markCurrent(documentId) {
    nav.querySelectorAll('button[data-document-id]').forEach(button => {
      if (button.dataset.documentId === documentId) button.setAttribute('aria-current', 'page');
      else button.removeAttribute('aria-current');
    });
  }

  function renderIndex(documentIndex) {
    nav.replaceChildren();
    if (!documentIndex.documents.length) {
      const empty = document.createElement('div');
      empty.className = 'empty-state';
      empty.textContent = 'No public documents are packaged in this release.';
      nav.append(empty);
      setReaderState({
        heading: 'No packaged guides',
        provenance: 'EMPTY ALLOWLIST',
        message: 'The public documentation allowlist is empty.',
        body: 'No public documentation is available in this release.',
      });
      return;
    }
    documentIndex.documents.forEach(documentRecord => {
      const button = document.createElement('button');
      button.type = 'button';
      button.dataset.documentId = documentRecord.documentId;
      const strong = document.createElement('strong');
      strong.textContent = documentRecord.title;
      const small = document.createElement('small');
      small.textContent = documentRecord.description;
      button.append(strong, small);
      button.addEventListener('click', () => loadDocument(documentRecord.documentId, {focusBody: true}));
      nav.append(button);
    });
  }

  async function loadDocument(documentId, {focusBody = false} = {}) {
    currentDocumentId = documentId;
    markCurrent(documentId);
    const metadata = index?.documents.find(item => item.documentId === documentId);
    setReaderState({
      heading: metadata?.title || 'Loading guide…',
      provenance: 'LOADING PACKAGED SOURCE',
      message: 'Loading the selected read-only document…',
      body: 'Loading…',
    });
    try {
      const documentRecord = await api(`/v1/public-docs/${encodeURIComponent(documentId)}`);
      if (currentDocumentId !== documentId) return;
      setReaderState({
        heading: documentRecord.title,
        provenance: documentRecord.provenance.sourceId,
        message: `${documentRecord.byteCount.toLocaleString()} bytes · SHA-256 ${documentRecord.sha256.slice(0, 16)}… · read-only packaged source`,
        body: documentRecord.body,
      });
      if (focusBody) bodyNode.focus();
    } catch (error) {
      if (currentDocumentId !== documentId) return;
      setReaderState({
        heading: metadata?.title || 'Guide unavailable',
        provenance: 'PACKAGED SOURCE ERROR',
        message: error.message || 'The selected public document could not be loaded.',
        body: 'This reader did not fall back to another path or document. Retry the exact allowlisted document.',
        error: true,
        retry: true,
      });
    }
  }

  async function loadIndex() {
    setReaderState({
      heading: 'Loading guide…',
      provenance: 'LOADING ALLOWLIST',
      message: 'Loading the packaged public-document index…',
      body: 'Loading…',
    });
    try {
      index = await api('/v1/public-docs');
      renderIndex(index);
      if (index.documents.length) await loadDocument(index.defaultDocumentId || index.documents[0].documentId);
    } catch (error) {
      nav.replaceChildren();
      const failure = document.createElement('div');
      failure.className = 'empty-state';
      failure.textContent = 'The public-document index is unavailable.';
      nav.append(failure);
      setReaderState({
        heading: 'Guide unavailable',
        provenance: 'ALLOWLIST LOAD ERROR',
        message: error.message || 'The packaged documentation index could not be loaded.',
        body: 'Retry the authenticated allowlist request. No filesystem fallback is available.',
        error: true,
        retry: true,
      });
    }
  }

  trigger.addEventListener('click', () => {
    if (!dialog.open) dialog.showModal();
    closeButton.focus();
    loadIndex();
  });
  closeButton.addEventListener('click', () => dialog.close());
  retryButton.addEventListener('click', () => currentDocumentId ? loadDocument(currentDocumentId) : loadIndex());
  dialog.addEventListener('close', () => trigger.focus());
})();
