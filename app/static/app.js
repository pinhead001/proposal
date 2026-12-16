const API = '';
const API_KEY_STORAGE = 'proposalApiKey';
const MAX_UPLOAD_MB_DEFAULT = 10;
const MIN_RFP_CHARS = 20;
const TOAST_MS = 4000;

let uploadedProposals = false;
let generatedSections = [];
let selectedSections = [];
let generateController = null;
let maxUploadMb = MAX_UPLOAD_MB_DEFAULT;

// --- DOM refs ---
const fileInput = document.getElementById('file-input');
const uploadZone = document.getElementById('upload-zone');
const browseLink = document.getElementById('browse-link');
const fileList = document.getElementById('file-list');
const uploadStatus = document.getElementById('upload-status');
const rfpInput = document.getElementById('rfp-input');
const rfpCharCount = document.getElementById('rfp-char-count');
const btnGenerate = document.getElementById('btn-generate');
const btnCancel = document.getElementById('btn-cancel');
const btnExport = document.getElementById('btn-export');
const clientNameInput = document.getElementById('client-name');
const stepResults = document.getElementById('step-results');
const progressBar = document.getElementById('progress-bar');
const progressFill = document.getElementById('progress-fill');
const progressText = document.getElementById('progress-text');
const sectionsContainer = document.getElementById('sections-container');
const regenModal = document.getElementById('regen-modal');
const regenSectionName = document.getElementById('regen-section-name');
const regenInstructions = document.getElementById('regen-instructions');
const regenCancel = document.getElementById('regen-cancel');
const regenSubmit = document.getElementById('regen-submit');
const btnExpandAll = document.getElementById('btn-expand-all');
const btnCollapseAll = document.getElementById('btn-collapse-all');
const btnSave = document.getElementById('btn-save');
const btnHistory = document.getElementById('btn-history');
const historyPanel = document.getElementById('history-panel');
const historyList = document.getElementById('history-list');
const historyClose = document.getElementById('history-close');
const sectionCheckboxes = document.getElementById('section-checkboxes');
const btnSelectAll = document.getElementById('btn-select-all');
const btnDeselectAll = document.getElementById('btn-deselect-all');
const btnApiKey = document.getElementById('btn-api-key');
const apiKeyModal = document.getElementById('api-key-modal');
const apiKeyMessage = document.getElementById('api-key-message');
const apiKeyInput = document.getElementById('api-key-input');
const apiKeySave = document.getElementById('api-key-save');
const apiKeyCancel = document.getElementById('api-key-cancel');

let pendingFiles = [];
let regenTarget = null;

// --- Utilities ---
function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
}

function wordCount(text) {
    return text.trim().split(/\s+/).filter(w => w.length > 0).length;
}

function showToast(msg, type = 'info') {
    const container = document.getElementById('toast-container');
    const toast = document.createElement('div');
    toast.className = `toast ${type}`;
    toast.textContent = msg;
    container.appendChild(toast);
    setTimeout(() => toast.remove(), TOAST_MS);
}

// --- API access ---
// The key lives in sessionStorage: it survives a reload but not closing the tab.
function getApiKey() {
    try { return sessionStorage.getItem(API_KEY_STORAGE) || ''; } catch { return ''; }
}

function setApiKey(key) {
    try {
        if (key) sessionStorage.setItem(API_KEY_STORAGE, key);
        else sessionStorage.removeItem(API_KEY_STORAGE);
    } catch { /* storage unavailable: the key lasts until reload */ }
}

class ApiError extends Error {}

async function apiFetch(path, options = {}) {
    const headers = new Headers(options.headers || {});
    const key = getApiKey();
    if (key) headers.set('X-API-Key', key);

    const res = await fetch(`${API}${path}`, { ...options, headers });
    if (res.status === 401) {
        setApiKey('');
        openApiKeyModal(key ? 'That API key was rejected. Enter a valid key.' : undefined);
        throw new ApiError('An API key is required. Enter it and try again.');
    }
    return res;
}

// Pull a readable message out of an error response, whatever its shape.
async function readError(res, fallback) {
    try {
        const body = await res.json();
        if (typeof body.detail === 'string') return body.detail;
        if (Array.isArray(body.detail)) {
            return body.detail.map(d => [d.loc?.slice(1).join('.'), d.msg].filter(Boolean).join(': ')).join('; ');
        }
    } catch { /* not JSON */ }
    return `${fallback} (HTTP ${res.status})`;
}

function describeError(err, fallback) {
    if (err instanceof ApiError) return err.message;
    if (err.name === 'TypeError') return 'Network error — is the server running?';
    return err.message || fallback;
}

// --- API key dialog ---
function openApiKeyModal(message) {
    apiKeyMessage.textContent = message || 'This server requires an API key. Ask the person who runs it.';
    apiKeyInput.value = '';
    btnApiKey.classList.remove('hidden');
    apiKeyModal.classList.remove('hidden');
    apiKeyInput.focus();
}

function closeApiKeyModal() {
    apiKeyModal.classList.add('hidden');
}

apiKeySave.addEventListener('click', () => {
    const key = apiKeyInput.value.trim();
    if (!key) return;
    setApiKey(key);
    closeApiKeyModal();
    showToast('API key saved for this tab', 'success');
    loadSections();
});
apiKeyInput.addEventListener('keydown', e => { if (e.key === 'Enter') apiKeySave.click(); });
apiKeyCancel.addEventListener('click', closeApiKeyModal);
apiKeyModal.querySelector('.modal-backdrop').addEventListener('click', closeApiKeyModal);
btnApiKey.addEventListener('click', () => openApiKeyModal());

// Returns false when the server needs a key the page does not have yet.
async function checkServer() {
    try {
        const res = await fetch(`${API}/api/health`);
        const health = await res.json();
        if (health.max_upload_size_mb) {
            maxUploadMb = health.max_upload_size_mb;
            document.getElementById('upload-hint').textContent = `PDF, DOCX — max ${maxUploadMb}MB each`;
        }
        if (health.auth_required) {
            btnApiKey.classList.remove('hidden');
            if (!getApiKey()) {
                openApiKeyModal();
                return false;
            }
        }
    } catch { /* the first real request will report the problem */ }
    return true;
}

// --- Section selector ---
async function loadSections() {
    try {
        const res = await apiFetch('/available-sections');
        if (!res.ok) throw new Error(await readError(res, 'Could not load sections'));
        const data = await res.json();
        selectedSections = [...data.sections];
        renderSectionCheckboxes(data.sections);
    } catch (err) {
        if (!(err instanceof ApiError)) showToast(describeError(err, 'Could not load sections'), 'error');
    }
}

function renderSectionCheckboxes(sections) {
    sectionCheckboxes.innerHTML = '';
    sections.forEach(name => {
        const label = document.createElement('label');
        label.className = 'section-checkbox-label checked';

        const cb = document.createElement('input');
        cb.type = 'checkbox';
        cb.checked = true;
        cb.value = name;

        cb.addEventListener('change', () => {
            if (cb.checked) {
                if (!selectedSections.includes(name)) selectedSections.push(name);
                label.classList.add('checked');
            } else {
                selectedSections = selectedSections.filter(s => s !== name);
                label.classList.remove('checked');
            }
            updateGenerateBtn();
        });

        label.appendChild(cb);
        label.appendChild(document.createTextNode(name));
        sectionCheckboxes.appendChild(label);
    });
    updateGenerateBtn();
}

function setAllSections(checked) {
    sectionCheckboxes.querySelectorAll('input[type="checkbox"]').forEach(cb => {
        cb.checked = checked;
        cb.dispatchEvent(new Event('change'));
    });
}

btnSelectAll.addEventListener('click', () => setAllSections(true));
btnDeselectAll.addEventListener('click', () => setAllSections(false));

// --- File upload ---
browseLink.addEventListener('click', e => {
    e.preventDefault();
    fileInput.click();
});

uploadZone.addEventListener('click', () => fileInput.click());

uploadZone.addEventListener('dragover', e => {
    e.preventDefault();
    uploadZone.classList.add('drag-over');
});

uploadZone.addEventListener('dragleave', () => {
    uploadZone.classList.remove('drag-over');
});

uploadZone.addEventListener('drop', e => {
    e.preventDefault();
    uploadZone.classList.remove('drag-over');
    addFiles(e.dataTransfer.files);
});

fileInput.addEventListener('change', () => {
    addFiles(fileInput.files);
    fileInput.value = '';
});

function addFiles(files) {
    for (const f of files) {
        const ext = f.name.split('.').pop().toLowerCase();
        if (ext !== 'pdf' && ext !== 'docx') {
            showToast(`${f.name}: Only PDF and DOCX are supported`, 'error');
            continue;
        }
        if (f.size > maxUploadMb * 1024 * 1024) {
            showToast(`${f.name}: File exceeds ${maxUploadMb}MB limit`, 'error');
            continue;
        }
        if (!pendingFiles.find(pf => pf.name === f.name)) {
            pendingFiles.push(f);
        }
    }
    renderFileList();
    if (pendingFiles.length > 0) uploadFiles();
}

function renderFileList() {
    fileList.innerHTML = '';
    pendingFiles.forEach((f, i) => {
        const ext = f.name.split('.').pop().toUpperCase();
        const size = (f.size / 1024).toFixed(0) + ' KB';

        const item = document.createElement('div');
        item.className = 'file-item';

        const nameSpan = document.createElement('span');
        nameSpan.className = 'file-name';

        const extBadge = document.createElement('span');
        extBadge.className = 'file-ext';
        extBadge.textContent = ext;

        nameSpan.appendChild(extBadge);
        nameSpan.appendChild(document.createTextNode(' ' + f.name));

        const sizeSpan = document.createElement('span');
        sizeSpan.className = 'file-size';
        sizeSpan.textContent = size;

        const removeBtn = document.createElement('button');
        removeBtn.className = 'file-remove';
        removeBtn.innerHTML = '&times;';
        removeBtn.setAttribute('aria-label', `Remove ${f.name}`);
        removeBtn.addEventListener('click', e => {
            e.stopPropagation();
            pendingFiles.splice(i, 1);
            renderFileList();
            // Keep the server in step: the stored set is what shapes the style analysis.
            if (pendingFiles.length > 0) uploadFiles();
            else clearServerProposals();
        });

        item.appendChild(nameSpan);
        item.appendChild(sizeSpan);
        item.appendChild(removeBtn);
        fileList.appendChild(item);
    });

    updateGenerateBtn();
}

async function uploadFiles() {
    const formData = new FormData();
    pendingFiles.forEach(f => formData.append('files', f));

    uploadedProposals = false;
    updateGenerateBtn();
    uploadStatus.textContent = 'Uploading and extracting text...';
    uploadStatus.className = 'status-msg';

    try {
        const res = await apiFetch('/upload-proposals', { method: 'POST', body: formData });
        if (!res.ok) throw new Error(await readError(res, 'Upload failed'));

        const data = await res.json();
        uploadedProposals = true;
        uploadStatus.textContent = `${data.file_count} proposal(s) analyzed successfully.`;
        uploadStatus.className = 'status-msg success';
    } catch (err) {
        uploadStatus.textContent = describeError(err, 'Upload failed');
        uploadStatus.className = 'status-msg error';
    }
    updateGenerateBtn();
}

async function clearServerProposals() {
    uploadedProposals = false;
    uploadStatus.textContent = '';
    uploadStatus.className = 'status-msg';
    updateGenerateBtn();
    try {
        const res = await apiFetch('/proposals', { method: 'DELETE' });
        if (!res.ok) throw new Error(await readError(res, 'Could not remove proposals'));
    } catch (err) {
        showToast(describeError(err, 'Could not remove proposals'), 'error');
    }
}

// --- RFP input ---
rfpInput.addEventListener('input', () => {
    rfpCharCount.textContent = `${rfpInput.value.length.toLocaleString()} characters`;
    updateGenerateBtn();
});

function updateGenerateBtn() {
    btnGenerate.disabled = Boolean(generateController)
        || !(uploadedProposals && rfpInput.value.trim().length > MIN_RFP_CHARS && selectedSections.length > 0);
}

// --- Generate proposal ---
btnGenerate.addEventListener('click', generateProposal);
btnCancel.addEventListener('click', () => generateController?.abort());

function setGenerating(active) {
    btnCancel.classList.toggle('hidden', !active);
    if (active) {
        btnGenerate.innerHTML = '<span class="spinner"></span>Generating...';
    } else {
        btnGenerate.textContent = 'Generate Proposal';
    }
    updateGenerateBtn();
}

// Read server-sent events from the response body and hand each one to onEvent.
async function readEventStream(res, onEvent) {
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    const handleLine = line => {
        if (!line.startsWith('data: ')) return;
        const raw = line.slice(6).trim();
        if (!raw || raw === '[DONE]') return;
        try {
            onEvent(JSON.parse(raw));
        } catch (err) {
            console.warn('Skipping malformed stream event', raw, err);
        }
    };

    while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop();
        lines.forEach(handleLine);
    }
    handleLine(buffer);
}

async function generateProposal() {
    generateController?.abort();
    const controller = new AbortController();
    generateController = controller;

    setGenerating(true);
    stepResults.classList.remove('hidden');
    progressBar.classList.remove('hidden');
    progressFill.style.width = '0%';
    sectionsContainer.innerHTML = '';
    generatedSections = [];
    btnExport.disabled = true;
    btnSave.disabled = true;

    let streamError = null;
    let finished = false;

    try {
        const res = await apiFetch('/stream-pipeline', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ rfp_text: rfpInput.value, sections: selectedSections }),
            signal: controller.signal,
        });
        if (!res.ok) throw new Error(await readError(res, 'Generation failed'));

        await readEventStream(res, event => {
            if (event.type === 'error') streamError = event.message;
            if (event.type === 'done') finished = true;
            handleStreamEvent(event);
        });

        if (streamError) {
            showToast(`Generation stopped: ${streamError}`, 'error');
        } else if (!finished) {
            showToast('The connection closed before generation finished.', 'error');
        } else {
            showToast('Proposal generated successfully!', 'success');
        }
    } catch (err) {
        if (err.name === 'AbortError') {
            showToast('Generation cancelled', 'info');
        } else {
            showToast(describeError(err, 'Generation failed'), 'error');
        }
    } finally {
        if (generateController === controller) generateController = null;
        progressBar.classList.add('hidden');
        // Whatever was generated before a failure or cancel is still usable.
        const hasSections = generatedSections.length > 0;
        btnExport.disabled = !hasSections;
        btnSave.disabled = !hasSections;
        if (hasSections && !finished) {
            showToast(`${generatedSections.length} of ${selectedSections.length} sections were generated.`, 'info');
        }
        setGenerating(false);
    }
}

function handleStreamEvent(event) {
    switch (event.type) {
        case 'progress':
            progressFill.style.width = event.percent + '%';
            progressText.textContent = event.message;
            break;
        case 'section':
            generatedSections.push(event.data);
            appendSectionCard(generatedSections.length - 1);
            break;
        case 'done':
            progressFill.style.width = '100%';
            progressText.textContent = 'Complete!';
            break;
    }
}

function appendSectionCard(index) {
    const section = generatedSections[index];
    const card = document.createElement('div');
    card.className = 'section-card';
    card.dataset.index = index;

    card.innerHTML = `
        <div class="section-card-header">
            <h3>${escapeHtml(section.title)}</h3>
            <div class="section-card-actions">
                <button class="btn-icon copy-btn" title="Copy to clipboard" aria-label="Copy section">&#128203;</button>
                <button class="btn-icon edit-btn" title="Edit section" aria-label="Edit section">&#9998;</button>
                <button class="btn-icon regen-btn" title="Regenerate with instructions" aria-label="Regenerate section">&#x21bb;</button>
                <span class="collapse-icon" aria-hidden="true">&#9660;</span>
            </div>
        </div>
        <div class="section-card-body"></div>
        <div class="edit-actions hidden">
            <button class="btn btn-sm btn-primary save-edit-btn">Save</button>
            <button class="btn btn-sm btn-outline cancel-edit-btn">Cancel</button>
        </div>
        <div class="section-word-count"></div>
    `;

    const header = card.querySelector('.section-card-header');
    const body = card.querySelector('.section-card-body');
    const editActions = card.querySelector('.edit-actions');
    renderSectionBody(card, section.content);

    header.addEventListener('click', e => {
        if (e.target.closest('.regen-btn, .edit-btn, .copy-btn')) return;
        card.classList.toggle('collapsed');
    });

    // Read the current content at click time: regenerate and edit replace it.
    card.querySelector('.copy-btn').addEventListener('click', () => {
        navigator.clipboard.writeText(generatedSections[index].content)
            .then(() => showToast('Copied to clipboard', 'success'))
            .catch(() => showToast('Could not copy to clipboard', 'error'));
    });

    // Strip HTML on paste into the editable body.
    body.addEventListener('paste', e => {
        if (body.contentEditable !== 'true') return;
        e.preventDefault();
        const text = (e.clipboardData || window.clipboardData).getData('text/plain');
        document.execCommand('insertText', false, text);
    });

    card.querySelector('.edit-btn').addEventListener('click', () => {
        body.contentEditable = 'true';
        body.focus();
        editActions.classList.remove('hidden');
    });

    card.querySelector('.save-edit-btn').addEventListener('click', () => {
        body.contentEditable = 'false';
        editActions.classList.add('hidden');
        // innerText keeps the line breaks the browser inserts as <div>/<br> while editing.
        const newContent = body.innerText.trim();
        generatedSections[index] = { ...generatedSections[index], content: newContent };
        renderSectionBody(card, newContent);
        showToast('Section updated', 'success');
    });

    card.querySelector('.cancel-edit-btn').addEventListener('click', () => {
        body.contentEditable = 'false';
        editActions.classList.add('hidden');
        renderSectionBody(card, generatedSections[index].content);
    });

    card.querySelector('.regen-btn').addEventListener('click', () => {
        regenTarget = index;
        regenSectionName.textContent = `Refining: "${generatedSections[index].title}"`;
        regenInstructions.value = '';
        regenModal.classList.remove('hidden');
        regenInstructions.focus();
    });

    sectionsContainer.appendChild(card);
}

function renderSectionBody(card, content) {
    card.querySelector('.section-card-body').textContent = content;
    card.querySelector('.section-word-count').textContent = `${wordCount(content)} words`;
}

function renderAllSections() {
    sectionsContainer.innerHTML = '';
    generatedSections.forEach((_, i) => appendSectionCard(i));
}

// --- Expand/Collapse All ---
btnExpandAll.addEventListener('click', () => {
    sectionsContainer.querySelectorAll('.section-card').forEach(c => c.classList.remove('collapsed'));
});

btnCollapseAll.addEventListener('click', () => {
    sectionsContainer.querySelectorAll('.section-card').forEach(c => c.classList.add('collapsed'));
});

// --- Regenerate section ---
regenCancel.addEventListener('click', () => regenModal.classList.add('hidden'));
regenModal.querySelector('.modal-backdrop').addEventListener('click', () => regenModal.classList.add('hidden'));
regenSubmit.addEventListener('click', submitRegen);

async function submitRegen() {
    // Capture the target now: another regenerate can start while this one is in flight.
    const index = regenTarget;
    regenTarget = null;
    if (index === null) return;

    const section = generatedSections[index];
    const otherSections = generatedSections.filter((_, i) => i !== index);
    const instructions = regenInstructions.value.trim();
    regenModal.classList.add('hidden');

    const card = sectionsContainer.querySelector(`[data-index="${index}"]`);
    if (!card) {
        showToast('Section not found', 'error');
        return;
    }
    card.classList.add('generating');
    card.querySelector('.section-card-body').textContent = 'Regenerating...';

    try {
        const res = await apiFetch('/regenerate-section', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                section_title: section.title,
                rfp_text: rfpInput.value,
                instructions: instructions,
                current_content: section.content,
                other_sections: otherSections,
            }),
        });
        if (!res.ok) throw new Error(await readError(res, 'Regeneration failed'));

        const data = await res.json();
        generatedSections[index] = data;
        renderSectionBody(card, data.content);
        showToast(`"${section.title}" regenerated`, 'success');
    } catch (err) {
        renderSectionBody(card, generatedSections[index].content);
        showToast(describeError(err, 'Regeneration failed'), 'error');
    } finally {
        card.classList.remove('generating');
    }
}

// --- Keyboard shortcuts ---
document.addEventListener('keydown', e => {
    if (e.key === 'Escape') {
        regenModal.classList.add('hidden');
        closeApiKeyModal();
    }
    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter' && !regenModal.classList.contains('hidden')) {
        e.preventDefault();
        submitRegen();
    }
});

// --- Save & History ---
btnSave.addEventListener('click', async () => {
    if (generatedSections.length === 0) return;
    btnSave.disabled = true;

    try {
        const res = await apiFetch('/save-proposal', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ rfp_text: rfpInput.value, sections: generatedSections }),
        });
        if (!res.ok) throw new Error(await readError(res, 'Save failed'));
        showToast('Proposal saved!', 'success');
    } catch (err) {
        showToast(describeError(err, 'Save failed'), 'error');
    } finally {
        btnSave.disabled = false;
    }
});

btnHistory.addEventListener('click', openHistory);
historyClose.addEventListener('click', () => historyPanel.classList.add('hidden'));
historyPanel.querySelector('.side-panel-backdrop').addEventListener('click', () => historyPanel.classList.add('hidden'));

async function openHistory() {
    historyPanel.classList.remove('hidden');
    historyList.innerHTML = '<p class="text-muted">Loading...</p>';

    try {
        const res = await apiFetch('/history');
        if (!res.ok) throw new Error(await readError(res, 'Failed to load history'));
        const data = await res.json();

        if (data.length === 0) {
            historyList.innerHTML = '<p class="text-muted">No saved proposals yet.</p>';
            return;
        }

        historyList.innerHTML = '';
        data.reverse().forEach(entry => historyList.appendChild(renderHistoryItem(entry)));
    } catch (err) {
        historyList.innerHTML = '';
        const msg = document.createElement('p');
        msg.className = 'text-muted';
        msg.textContent = describeError(err, 'Failed to load history');
        historyList.appendChild(msg);
    }
}

function renderHistoryItem(entry) {
    const item = document.createElement('div');
    item.className = 'history-item';

    const date = new Date(entry.timestamp);
    const dateStr = date.toLocaleDateString() + ' ' + date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });

    item.innerHTML = `
        <div class="history-date">${escapeHtml(dateStr)}</div>
        <div class="history-preview">${escapeHtml(entry.rfp_preview)}</div>
        <div class="history-sections">${entry.sections.length} sections</div>
    `;

    item.addEventListener('click', () => {
        generatedSections = entry.sections.map(s => ({ ...s }));
        // Restore the RFP too: regenerate and save send it with each request.
        rfpInput.value = entry.rfp_text || entry.rfp_preview || '';
        rfpInput.dispatchEvent(new Event('input'));
        renderAllSections();
        stepResults.classList.remove('hidden');
        btnExport.disabled = false;
        btnSave.disabled = false;
        historyPanel.classList.add('hidden');
        showToast('Proposal loaded from history', 'success');
    });
    return item;
}

// --- Export ---
// The server names the file after the client; use its name rather than repeating the rule here.
function filenameFromDisposition(header) {
    const match = /filename="?([^";]+)"?/.exec(header || '');
    return match ? match[1] : null;
}

btnExport.addEventListener('click', async () => {
    if (generatedSections.length === 0) return;

    btnExport.disabled = true;
    btnExport.innerHTML = '<span class="spinner"></span>Exporting...';

    try {
        const res = await apiFetch('/export', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ sections: generatedSections, client_name: clientNameInput.value.trim() || null }),
        });
        if (!res.ok) throw new Error(await readError(res, 'Export failed'));

        const blob = await res.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = filenameFromDisposition(res.headers.get('Content-Disposition')) || 'proposal.docx';
        a.click();
        URL.revokeObjectURL(url);
        showToast('Proposal exported!', 'success');
    } catch (err) {
        showToast(describeError(err, 'Export failed'), 'error');
    } finally {
        btnExport.disabled = false;
        btnExport.textContent = 'Export .docx';
    }
});

// --- Startup ---
checkServer().then(ready => { if (ready) loadSections(); });
