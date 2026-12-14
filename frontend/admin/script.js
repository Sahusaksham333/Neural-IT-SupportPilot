/* SupportPilot production-style frontend integration.
 * This UI uses the FastAPI + SQLite backend; it does not store tickets in localStorage
 * and does not substitute keyword rules when a trained model is missing.
 */
const API_BASE = "http://127.0.0.1:8000";
const $ = (id) => document.getElementById(id);
let tickets = [];
let activeTicketId = null;
let toastTimer = null;
let lastHealth = null;
let performanceReport = null;

async function api(path, options = {}) {
  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = payload.detail || payload.message || response.statusText;
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return payload;
}

function escapeHTML(value = "") {
  return String(value).replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;",
  })[char]);
}

function titleCase(value) {
  if (!value || value === "—") return value || "—";
  return String(value).replace(/[_-]+/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

function normalizeStatus(raw) {
  const value = raw?.workflow_status || raw?.workflowStatus;
  if (["Open", "In Progress", "Resolved"].includes(value)) return value;
  return "Open";
}

function normalizeTicket(raw) {
  const predictions = raw.predictions || {};
  const queuePrediction = predictions.queue || {};
  const typePrediction = predictions.type || {};
  const priorityPrediction = predictions.priority || {};
  const rawTags = raw.tags || [];
  const tags = rawTags.map((item) => typeof item === "string" ? { tag: item, confidence: null } : item);
  const priority = raw.priority || priorityPrediction.label || "Unavailable";
  return {
    id: raw.ticket_id || raw.id,
    requesterName: raw.requester_name || raw.requesterName || "Requester not provided",
    requesterEmail: raw.requester_email || raw.requesterEmail || "—",
    subject: raw.subject || "Untitled ticket",
    description: raw.body || raw.description || "",
    category: raw.queue || queuePrediction.label || "Unclassified",
    type: raw.ticket_type || raw.type || typePrediction.label || "Unclassified",
    priority: titleCase(priority),
    priorityConfidence: priorityPrediction.confidence ?? raw.priority_confidence ?? null,
    queueConfidence: queuePrediction.confidence ?? null,
    typeConfidence: typePrediction.confidence ?? null,
    severity: titleCase(raw.business_impact || raw.impact || "Medium"),
    impact: raw.business_impact || raw.impact || "medium",
    status: normalizeStatus(raw),
    processingStatus: raw.status || "unknown",
    contact: raw.contact_method || raw.contact || "Email",
    language: raw.language || "auto",
    createdAt: raw.created_at || raw.createdAt || new Date().toISOString(),
    reasoning: buildReasoning(predictions, raw),
    tags,
    predictions,
    escalated: Boolean(raw.escalated),
    escalationReasons: raw.escalation_reasons || [],
    responseDraft: raw.response_draft || raw.responseDraft || "",
    sources: raw.sources || [],
    modelHealth: raw.model_health || {},
    jiraTicket: raw.jira_ticket || null,
    escalation: raw.escalation || null,
    agentTrace: raw.agent_trace || [],
    confidenceScore: raw.confidence_score ?? null,
  };
}

function buildReasoning(predictions, raw) {
  const available = Object.entries(predictions)
    .filter(([, result]) => result && result.available && result.label)
    .map(([key, result]) => `${titleCase(key)}: ${result.label} (${Math.round((result.confidence || 0) * 100)}% confidence)`);
  const unavailable = Object.entries(predictions)
    .filter(([, result]) => result && result.available === false)
    .map(([key]) => titleCase(key));
  const reasons = raw.escalation_reasons || [];
  let text = available.length ? available.join(" · ") : "No trained classifier prediction was available for this ticket.";
  if (unavailable.length) text += ` Models unavailable: ${unavailable.join(", ")}.`;
  if (reasons.length) text += ` Escalation flags: ${reasons.join(", ")}.`;
  return text;
}

function formatDate(iso) {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}
function formatDateTime(iso) {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}
function statusClass(status) { return String(status || "open").toLowerCase().replace(/\s+/g, "-"); }
function priorityClass(priority) { return String(priority || "unknown").toLowerCase().replace(/\s+/g, "-"); }
function categoryIcon(category) {
  const text = String(category || "").toLowerCase();
  if (/network|outage|maintenance|connect/.test(text)) return "⌁";
  if (/software|product|bug|application/.test(text)) return "▣";
  if (/access|account|identity|security/.test(text)) return "♙";
  if (/hardware|device/.test(text)) return "▰";
  if (/billing|payment|finance/.test(text)) return "$";
  return "✧";
}

function ticketRow(ticket) {
  return `<tr>
    <td><span class="ticket-id">${escapeHTML(String(ticket.id).slice(0, 20))}</span></td>
    <td><div class="subject-cell"><span class="subject-icon">${categoryIcon(ticket.category)}</span><div><div class="subject-text" title="${escapeHTML(ticket.subject)}">${escapeHTML(ticket.subject)}</div><span class="requester-line">${escapeHTML(ticket.requesterName)}</span></div></div></td>
    <td><span class="category-label"><span class="category-dot"></span>${escapeHTML(ticket.category)}</span></td>
    <td><span class="priority-badge ${priorityClass(ticket.priority)}">${escapeHTML(ticket.priority)}</span></td>
    <td><span class="status-badge ${statusClass(ticket.status)}">${escapeHTML(ticket.status)}</span></td>
    <td>${formatDate(ticket.createdAt)}</td>
    <td><button class="row-menu" data-open-ticket="${escapeHTML(ticket.id)}" aria-label="View ${escapeHTML(ticket.id)}">⋯</button></td>
  </tr>`;
}

function renderTable(tbodyId, emptyId, summaryId, list) {
  const tbody = $(tbodyId);
  if (!tbody) return;
  tbody.innerHTML = list.map(ticketRow).join("");
  const empty = $(emptyId);
  if (empty) empty.classList.toggle("hidden", list.length > 0);
  if (summaryId && $(summaryId)) $(summaryId).textContent = `Showing ${list.length} ticket${list.length === 1 ? "" : "s"}`;
}

function filteredTickets(search, status) {
  const q = (search || "").trim().toLowerCase();
  return [...tickets]
    .filter((ticket) => status === "all" || ticket.status === status)
    .filter((ticket) => !q || [ticket.id, ticket.subject, ticket.requesterName, ticket.requesterEmail, ticket.category, ticket.type]
      .some((value) => String(value || "").toLowerCase().includes(q)))
    .sort((a, b) => new Date(b.createdAt) - new Date(a.createdAt));
}

function renderCategoryBars() {
  if (!$('categoryBars')) return;
  const counts = new Map();
  tickets.forEach((ticket) => counts.set(ticket.category || "Unclassified", (counts.get(ticket.category || "Unclassified") || 0) + 1));
  const top = [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 5);
  if (!top.length) top.push(["No categories yet", 0]);
  const max = Math.max(1, ...top.map((item) => item[1]));
  $("categoryBars").innerHTML = top.map(([category, count]) => `
    <div><div class="bar-label"><span>${escapeHTML(category)}</span><strong>${count}</strong></div>
    <div class="bar-track"><div class="bar-fill" style="width:${(count / max) * 100}%"></div></div></div>`).join("");
}

function renderDashboard() {
  const openCount = tickets.filter((ticket) => ticket.status !== "Resolved").length;
  $("totalMetric").textContent = tickets.length;
  $("openMetric").textContent = openCount;
  $("highMetric").textContent = tickets.filter((ticket) => ["High", "Critical"].includes(ticket.priority) && ticket.status !== "Resolved").length;
  $("resolvedMetric").textContent = tickets.filter((ticket) => ticket.status === "Resolved").length;
  $("navTicketCount").textContent = tickets.length;
  const homeSearch = $("ticketSearch")?.value || "";
  const homeStatus = $("statusFilter")?.value || "all";
  renderTable("ticketTableBody", "emptyState", "tableSummary", filteredTickets(homeSearch, homeStatus).slice(0, 6));
  renderTable("allTicketTableBody", "allEmptyState", "allTableSummary", filteredTickets($("allTicketSearch")?.value, $("allStatusFilter")?.value || "all"));
  const priorityList = [...tickets].filter((ticket) => ["High", "Critical", "Urgent"].includes(ticket.priority) && ticket.status !== "Resolved");
  renderTable("priorityTableBody", "priorityEmptyState", null, priorityList);
  renderCategoryBars();
}

function showToast(message, isError = false) {
  const toast = $("toast");
  if (!toast) return;
  toast.textContent = message;
  toast.classList.toggle("error-toast", isError);
  toast.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove("show", "error-toast"), 3800);
}

function setApiStatus(ok, label) {
  const pill = $("apiStatusPill");
  if (!pill) return;
  pill.innerHTML = `<span></span>${escapeHTML(label)}`;
  pill.classList.toggle("connection-error", !ok);
  pill.title = ok ? "FastAPI backend is responding" : "The API connection failed. Start the FastAPI server.";
}

async function refreshTickets() {
  const payload = await api("/tickets?limit=500");
  tickets = (Array.isArray(payload) ? payload : payload.tickets || []).map(normalizeTicket);
  renderDashboard();
}

async function refreshHealth() {
  try {
    lastHealth = await api("/health");
    setApiStatus(true, "API connected");
  } catch (error) {
    lastHealth = null;
    setApiStatus(false, "API unavailable");
    throw error;
  }
}

function confidenceText(value) {
  return typeof value === "number" ? `${(value * 100).toFixed(1)}%` : "—";
}

function openTicket(id) {
  const ticket = tickets.find((item) => String(item.id) === String(id));
  if (!ticket) return;
  activeTicketId = ticket.id;
  $("modalTitle").textContent = ticket.subject;
  $("modalId").textContent = `${ticket.id} · Created ${formatDateTime(ticket.createdAt)}`;
  const p = ticket.predictions || {};
  const queue = p.queue || {};
  const type = p.type || {};
  const priority = p.priority || {};
  const availability = [queue, type, priority, p.textcnn_queue || {}].some((x) => x.available);
  $("modalResults").innerHTML = `
    <div class="result-box"><span>Predicted queue</span><strong>${escapeHTML(queue.label || ticket.category || "Unavailable")}</strong><div class="confidence-line">Confidence: ${confidenceText(queue.confidence)}</div></div>
    <div class="result-box"><span>Ticket type</span><strong>${escapeHTML(type.label || ticket.type || "Unavailable")}</strong><div class="confidence-line">Confidence: ${confidenceText(type.confidence)}</div></div>
    <div class="result-box"><span>Predicted priority</span><strong><span class="priority-badge ${priorityClass(priority.label || ticket.priority)}">${escapeHTML(titleCase(priority.label || ticket.priority))}</span></strong><div class="confidence-line">Confidence: ${confidenceText(priority.confidence)}</div></div>
    <div class="result-box"><span>TextCNN queue benchmark</span><strong>${escapeHTML((p.textcnn_queue || {}).label || "Unavailable")}</strong><div class="confidence-line">Confidence: ${confidenceText((p.textcnn_queue || {}).confidence)} · comparison only</div></div>
    <div class="result-box"><span>Workflow status</span><strong>${escapeHTML(ticket.status)}</strong></div>
    <div class="result-box"><span>Business impact</span><strong>${escapeHTML(titleCase(ticket.impact))}</strong><div class="confidence-line">User-provided input, not a trained severity label</div></div>
    <div class="result-box"><span>Escalation review</span><strong>${ticket.escalated ? "Review recommended" : "No automatic flag"}</strong></div>`;
  const tagContainer = $("modalTags");
  if (tagContainer) tagContainer.innerHTML = ticket.tags.length ? ticket.tags.map((tag) => `<span class="tag-pill">${escapeHTML(tag.tag)}${typeof tag.confidence === "number" ? ` · ${(tag.confidence * 100).toFixed(1)}%` : ""}</span>`).join("") : '<span class="model-source-note">No tag predictions available. Check that artifacts/tags is configured.</span>';
  $("modalDescription").textContent = ticket.description;
  $("modalReasoning").textContent = availability ? ticket.reasoning : "No trained prediction was available. Check Model performance for artifact status and configure SUPPORTPILOT_ARTIFACTS_DIR to the directory containing your trained checkpoints.";
  $("modalRequester").textContent = `${ticket.requesterName} · ${ticket.requesterEmail} · Preferred contact: ${ticket.contact || "Email"} · Language: ${ticket.language || "auto"}`;
  $("modalStatus").value = ticket.status;
  renderResolution(ticket);
  renderIntegrationsModal(ticket);
  const resolutionButton = $("generateResolution");
  resolutionButton.disabled = false;
  resolutionButton.textContent = ticket.responseDraft ? "↻ Regenerate AI response" : "✧ Draft AI response";
  $("resolutionStatus").textContent = ticket.responseDraft ? "Saved draft available" : "Retrieval and Ollama must be configured";
  $("ticketModal").classList.remove("hidden");
}

function renderResolution(ticket) {
  const section = $("resolutionSection");
  if (!section) return;
  const hasDraft = Boolean(ticket.responseDraft);
  section.classList.toggle("hidden", !hasDraft);
  $("modalResponse").textContent = ticket.responseDraft || "";
  const sources = ticket.sources || [];
  $("modalSources").innerHTML = sources.length ? sources.map((source) => `
    <div class="source-item"><strong>${escapeHTML(source.source || source.title || "Knowledge source")}</strong>
    ${escapeHTML((source.text || "").slice(0, 900))}</div>`).join("") : (hasDraft ? '<p class="model-source-note">No retrieved source was attached. Review the draft carefully before sending.</p>' : "");
}

function closeModal() {
  $("ticketModal").classList.add("hidden");
  activeTicketId = null;
}
function resetTicketForm() {
  $("ticketForm").reset();
  $("requesterName").focus();
}

async function handleTicketSubmit(event) {
  event.preventDefault();
  const submit = $("ticketForm").querySelector('button[type="submit"]');
  const requesterName = $("requesterName").value.trim();
  const requesterEmail = $("requesterEmail").value.trim();
  const subject = $("ticketSubject").value.trim();
  const body = $("ticketDescription").value.trim();
  if (!requesterName || !requesterEmail || subject.length < 3 || body.length < 5) {
    showToast("Please complete all required fields.", true);
    return;
  }
  const payload = {
    requester_name: requesterName,
    requester_email: requesterEmail,
    subject,
    body,
    language: $("ticketLanguage")?.value || "auto",
    business_impact: $("businessImpact").value,
    contact_method: $("contactMethod").value,
  };
  submit.disabled = true;
  submit.dataset.originalText = submit.innerHTML;
  submit.textContent = "Analyzing with trained models…";
  try {
    const result = await api("/tickets/predict", { method: "POST", body: JSON.stringify(payload) });
    await refreshTickets();
    resetTicketForm();
    showView("dashboard");
    openTicket(result.ticket_id);
    const preds = result.predictions || {};
    const available = Object.values(preds).some((item) => item && item.available);
    showToast(available ? "Ticket saved and analyzed by available model artifacts." : "Ticket saved; trained artifacts were not found, so predictions are unavailable.", !available);
  } catch (error) {
    showToast(`Ticket submission failed: ${error.message}`, true);
  } finally {
    submit.disabled = false;
    submit.innerHTML = submit.dataset.originalText || "＋ Submit & classify ticket";
  }
}

async function saveStatus() {
  if (!activeTicketId) return;
  const status = $("modalStatus").value;
  $("saveStatus").disabled = true;
  try {
    await api(`/tickets/${encodeURIComponent(activeTicketId)}/status`, { method: "PATCH", body: JSON.stringify({ status }) });
    await refreshTickets();
    closeModal();
    showToast(`Ticket status updated to ${status}.`);
  } catch (error) {
    showToast(`Status update failed: ${error.message}`, true);
  } finally {
    $("saveStatus").disabled = false;
  }
}

async function generateResolution() {
  if (!activeTicketId) return;
  const ticket = tickets.find((item) => String(item.id) === String(activeTicketId));
  if (!ticket) return;
  const button = $("generateResolution");
  button.disabled = true;
  button.textContent = "Drafting response…";
  $("resolutionStatus").textContent = "Querying knowledge sources and local LLM";
  try {
    const result = await api("/tickets/resolve", {
      method: "POST",
      body: JSON.stringify({
        ticket_id: ticket.id,
        requester_name: ticket.requesterName,
        requester_email: ticket.requesterEmail === "—" ? null : ticket.requesterEmail,
        subject: ticket.subject,
        body: ticket.description,
        language: ticket.language || "auto",
        business_impact: ticket.impact,
        contact_method: ticket.contact,
      }),
    });
    await refreshTickets();
    const updated = tickets.find((item) => String(item.id) === String(activeTicketId));
    if (updated) {
      // Return payload may contain a just-created draft before the following GET finishes.
      updated.responseDraft = result.response_draft || updated.responseDraft;
      updated.sources = result.sources || updated.sources;
      updated.escalated = Boolean(result.escalated);
    }
    if (updated) {
      renderResolution(updated);
      $("modalReasoning").textContent = updated.reasoning;
      $("resolutionStatus").textContent = result.generation_error ? `Fallback used: ${result.generation_error}` : (result.sources?.length ? `${result.sources.length} source(s) retrieved · review before sending` : "No knowledge sources retrieved · human review required");
    }
    showToast(result.generation_error ? "Fallback response returned. Review carefully." : "AI response draft created; human review is required.", Boolean(result.generation_error));
  } catch (error) {
    $("resolutionStatus").textContent = error.message;
    showToast(`Could not draft resolution: ${error.message}`, true);
  } finally {
    button.disabled = false;
    const current = tickets.find((item) => String(item.id) === String(activeTicketId));
    button.textContent = current?.responseDraft ? "↻ Regenerate AI response" : "✧ Draft AI response";
  }
}

function renderModelPerformance(report) {
  performanceReport = report;
  const models = report.models || [];
  const primaryCards = ["queue", "priority", "type", "tags"].map((key) => models.find((model) => model.key === key)).filter(Boolean);
  $("modelMetricCards").innerHTML = primaryCards.map((model) => {
    const isTags = model.key === "tags";
    const score = isTags ? model.top3_hit_rate : model.accuracy;
    const scoreLabel = isTags ? "Top-3 hit rate" : "Held-out accuracy";
    const f1 = typeof model.macro_f1 === "number" ? `Macro-F1 ${(model.macro_f1 * 100).toFixed(1)}%` : `Overlap ${(model.top3_overlap_ratio * 100).toFixed(1)}%`;
    const iconClass = score >= 0.8 ? "green" : score >= 0.5 ? "orange" : "purple";
    return `<article class="metric-card">
      <div class="metric-top"><span>${escapeHTML(model.name)}</span><span class="metric-icon ${iconClass}">◈</span></div>
      <div class="metric-value">${(score * 100).toFixed(1)}%</div>
      <div class="metric-foot"><span class="metric-neutral">${scoreLabel} · ${f1}</span></div>
    </article>`;
  }).join("");
  $("testSetSize").textContent = `Test set: ${(report.test_samples || 0).toLocaleString()} rows`;
  $("modelMetricsSource").textContent = report.source || "Source: uploaded training logs";
  $("modelMetricsBody").innerHTML = models.map((model) => {
    const isTags = model.key === "tags";
    const primary = isTags ? `${(model.top3_hit_rate * 100).toFixed(2)}% top-3 hit` : `${(model.accuracy * 100).toFixed(1)}% accuracy`;
    const f1 = typeof model.macro_f1 === "number" ? `${(model.macro_f1 * 100).toFixed(1)}%` : "Not applicable";
    const rightMetric = typeof model.weighted_f1 === "number" ? `${(model.weighted_f1 * 100).toFixed(1)}% weighted F1` : `${(model.top3_overlap_ratio * 100).toFixed(2)}% overlap`;
    const available = Boolean(model.artifact_available);
    const artifact = `<span class="model-status-chip ${available ? "available" : "missing"}">${available ? "Found" : "Not found"}</span><div class="confidence-line">${escapeHTML(model.artifact_path || "")}</div>`;
    const scorePct = isTags ? model.top3_hit_rate : model.accuracy;
    return `<tr>
      <td><strong>${escapeHTML(model.name)}</strong><div class="confidence-line">${escapeHTML(model.source_log || "Recorded report")}</div></td>
      <td>${escapeHTML(model.architecture)}</td>
      <td><span class="model-primary-score">${primary}</span><div class="model-mini-meter"><span style="width:${Math.max(0, Math.min(100, scorePct * 100))}%"></span></div></td>
      <td>${f1}</td><td>${rightMetric}</td><td>${artifact}</td>
    </tr>`;
  }).join("");
  $("modelInsights").innerHTML = models.map((model) => `<div class="model-insight"><strong>${escapeHTML(model.name)} · ${escapeHTML(model.architecture)}</strong>${escapeHTML(model.assessment || "No interpretation supplied.")}</div>`).join("");
}

async function refreshModels() {
  const button = $("refreshModels");
  if (button) { button.disabled = true; button.textContent = "Checking artifacts…"; }
  try {
    const report = await api("/models/performance");
    renderModelPerformance(report);
  } catch (error) {
    $("modelMetricsBody").innerHTML = `<tr><td colspan="6">Could not load metrics: ${escapeHTML(error.message)}</td></tr>`;
    showToast(`Could not refresh models: ${error.message}`, true);
  } finally {
    if (button) { button.disabled = false; button.textContent = "↻ Refresh model status"; }
  }
}

function showView(view) {
  const views = { dashboard: "dashboardView", create: "createView", tickets: "ticketsView", priority: "priorityView", models: "modelsView", integrations: "integrationsView", escalations: "escalationsView", analytics: "analyticsView" };
  Object.entries(views).forEach(([key, id]) => $(id)?.classList.toggle("hidden", key !== view));
  document.querySelectorAll(".nav-item").forEach((button) => button.classList.toggle("active", button.dataset.view === view));
  const names = { dashboard: "Overview", create: "Create ticket", tickets: "All tickets", priority: "Priority queue", models: "Model performance", integrations: "Integrations & Agents", escalations: "Escalations & Logs", analytics: "Analytics & SLA" };
  $("breadcrumbCurrent").textContent = names[view] || "Overview";
  $("sidebar").classList.remove("open");
  if (view !== "create") renderDashboard();
  if (view === "models") refreshModels();
  if (view === "integrations") refreshIntegrations();
  if (view === "escalations") refreshEscalations();
  if (view === "analytics") refreshAnalyticsView();
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function bindEvents() {
  document.querySelectorAll(".nav-item").forEach((button) => button.addEventListener("click", () => showView(button.dataset.view)));
  ["createTicketTop", "emptyCreateButton", "createFromTickets", "createFromPriority"].forEach((id) => $(id)?.addEventListener("click", () => showView("create")));
  $("viewAllTickets").addEventListener("click", () => showView("tickets"));
  $("cancelCreate").addEventListener("click", () => showView("dashboard"));
  $("resetForm").addEventListener("click", resetTicketForm);
  $("ticketForm").addEventListener("submit", handleTicketSubmit);
  $("ticketSearch").addEventListener("input", renderDashboard);
  $("statusFilter").addEventListener("change", renderDashboard);
  $("allTicketSearch").addEventListener("input", renderDashboard);
  $("allStatusFilter").addEventListener("change", renderDashboard);
  $("modalClose").addEventListener("click", closeModal);
  $("ticketModal").addEventListener("click", (event) => { if (event.target === $("ticketModal")) closeModal(); });
  $("saveStatus").addEventListener("click", saveStatus);
  $("generateResolution")?.addEventListener("click", generateResolution);
  $("refreshModels")?.addEventListener("click", refreshModels);
  $("refreshIntegrations")?.addEventListener("click", refreshIntegrations);
  $("refreshEscalations")?.addEventListener("click", refreshEscalations);
  $("refreshAnalyticsBtn")?.addEventListener("click", refreshAnalyticsView);
  $("seedDemoBtn")?.addEventListener("click", handleSeedDemoData);
  $("modalCreateJira")?.addEventListener("click", handleModalCreateJira);
  $("modalSyncJira")?.addEventListener("click", handleModalSyncJira);
  $("modalSendEmail")?.addEventListener("click", handleModalSendEmail);
  $("clearSearch").addEventListener("click", () => {
    $("ticketSearch").value = "";
    $("allTicketSearch").value = "";
    $("statusFilter").value = "all";
    $("allStatusFilter").value = "all";
    renderDashboard();
    showToast("Search filters cleared.");
  });
  $("mobileMenu").addEventListener("click", () => $("sidebar").classList.toggle("open"));
  document.addEventListener("click", (event) => {
    const button = event.target.closest("[data-open-ticket]");
    if (button) openTicket(button.dataset.openTicket);
  });
  document.addEventListener("keydown", (event) => { if (event.key === "Escape") closeModal(); });
}

async function init() {
  bindEvents();
  renderDashboard();
  try {
    await refreshHealth();
    await refreshTickets();
    await refreshModels();
  } catch (error) {
    setApiStatus(false, "API unavailable");
    showToast(`SupportPilot API is unavailable: ${error.message}. Start uvicorn and open this app through http://127.0.0.1:8000/`, true);
  }
}


function renderIntegrationsModal(ticket) {
  const traceSection = $("agentTraceSection");
  const traceList = $("modalAgentTrace");
  const trace = ticket.agentTrace || [];
  if (traceSection && traceList) {
    traceSection.classList.toggle("hidden", !trace.length);
    traceList.innerHTML = trace.map((step) => `
      <div class="source-item"><strong>${escapeHTML(step.agent || "Agent")} · ${escapeHTML(step.status || "")}</strong>
      ${escapeHTML(step.message || "")}</div>`).join("");
  }
  const jiraBadge = $("modalJiraBadge");
  const syncBtn = $("modalSyncJira");
  const createBtn = $("modalCreateJira");
  if (ticket.jiraTicket && ticket.jiraTicket.jira_issue_key) {
    const key = escapeHTML(ticket.jiraTicket.jira_issue_key);
    const url = escapeHTML(ticket.jiraTicket.jira_url || "#");
    const jStatus = escapeHTML(ticket.jiraTicket.jira_status || "To Do");
    jiraBadge.innerHTML = `Linked Jira Issue: <a href="${url}" target="_blank" rel="noopener" style="color:#4169e1;font-weight:700;">${key}</a> · Status: <strong>${jStatus}</strong>`;
    syncBtn?.classList.remove("hidden");
    if (createBtn) createBtn.textContent = "⇄ Linked in Jira";
  } else {
    jiraBadge.textContent = "Not yet pushed to Jira. Click Push to Jira to create an issue.";
    syncBtn?.classList.add("hidden");
    if (createBtn) createBtn.textContent = "⇄ Push to Jira";
  }
  const emailInput = $("modalEmailRecipient");
  if (emailInput) emailInput.value = ticket.requesterEmail && ticket.requesterEmail !== "—" ? ticket.requesterEmail : "";
}

async function handleModalCreateJira() {
  if (!activeTicketId) return;
  const btn = $("modalCreateJira");
  btn.disabled = true;
  btn.textContent = "Creating Jira issue…";
  try {
    const res = await api("/integrations/jira", { method: "POST", body: JSON.stringify({ ticket_id: activeTicketId }) });
    await refreshTickets();
    const updated = tickets.find((t) => String(t.id) === String(activeTicketId));
    if (updated) renderIntegrationsModal(updated);
    showToast(res.already_exists ? `Already linked to Jira ${res.key}.` : `Created Jira issue ${res.key}.`);
  } catch (error) {
    showToast(`Jira failed: ${error.message}`, true);
  } finally {
    btn.disabled = false;
  }
}

async function handleModalSyncJira() {
  if (!activeTicketId) return;
  const btn = $("modalSyncJira");
  btn.disabled = true;
  btn.textContent = "Syncing…";
  try {
    const res = await api(`/integrations/jira/${encodeURIComponent(activeTicketId)}/sync`, { method: "POST" });
    await refreshTickets();
    const updated = tickets.find((t) => String(t.id) === String(activeTicketId));
    if (updated) {
      renderIntegrationsModal(updated);
      $("modalStatus").value = updated.status;
    }
    showToast(`Synced ${res.jira_issue_key}: ${res.jira_status} (SupportPilot: ${res.workflow_status}).`);
  } catch (error) {
    showToast(`Jira sync failed: ${error.message}`, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "↻ Sync Jira status";
  }
}

async function handleModalSendEmail() {
  if (!activeTicketId) return;
  const recipient = $("modalEmailRecipient")?.value.trim() || null;
  const eventType = $("modalEmailEvent")?.value || "resolution_draft";
  const btn = $("modalSendEmail");
  btn.disabled = true;
  btn.textContent = "Sending…";
  try {
    const res = await api("/integrations/email", {
      method: "POST",
      body: JSON.stringify({ ticket_id: activeTicketId, recipient, event_type: eventType }),
    });
    showToast(`Email (${res.event_type}) sent to ${res.recipient}.`);
  } catch (error) {
    showToast(`Email failed: ${error.message}`, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "✉ Send email";
  }
}

async function syncJiraFromTable(ticketId) {
  try {
    const res = await api(`/integrations/jira/${encodeURIComponent(ticketId)}/sync`, { method: "POST" });
    showToast(`Synced ${res.jira_issue_key}: ${res.jira_status}`);
    await refreshIntegrations();
    await refreshTickets();
  } catch (error) {
    showToast(`Sync failed: ${error.message}`, true);
  }
}

async function refreshIntegrations() {
  try {
    const data = await api("/integrations/status");
    const jira = data.jira || {};
    const smtp = data.smtp || {};
    const jiraChip = $("jiraStatusChip");
    if (jiraChip) {
      jiraChip.textContent = jira.configured ? "Connected" : "Not configured";
      jiraChip.className = `model-status-chip ${jira.configured ? "available" : "missing"}`;
    }
    $("jiraStatusDetails").innerHTML = `
      <div class="model-insight"><strong>Project &amp; Issue Type</strong>${escapeHTML(jira.project_key || "Unset")} · ${escapeHTML(jira.issue_type || "Task")}</div>
      <div class="model-insight"><strong>Automation &amp; Sync</strong>Auto-escalate: ${jira.auto_escalate ? "Enabled" : "Manual"} · Synced tickets: ${jira.synced_tickets || 0}</div>`;

    const smtpChip = $("smtpStatusChip");
    if (smtpChip) {
      smtpChip.textContent = smtp.configured ? "Connected" : "Not configured";
      smtpChip.className = `model-status-chip ${smtp.configured ? "available" : "missing"}`;
    }
    $("smtpStatusDetails").innerHTML = `
      <div class="model-insight"><strong>SMTP Server</strong>${escapeHTML(smtp.host || "Unset")}:${escapeHTML(String(smtp.port || 587))}</div>
      <div class="model-insight"><strong>Delivery Metrics</strong>Auto-email: ${smtp.auto_email ? "Enabled" : "Manual"} · Sent today: ${smtp.emails_sent_today || 0} (Total: ${smtp.emails_sent_total || 0})</div>`;

    const jiraRows = data.recent_jira_tickets || [];
    $("jiraTicketsBody").innerHTML = jiraRows.length ? jiraRows.map((row) => `
      <tr>
        <td><span class="ticket-id">${escapeHTML(row.ticket_id)}</span></td>
        <td>${escapeHTML(row.subject || "")}</td>
        <td><a href="${escapeHTML(row.jira_url || "#")}" target="_blank" rel="noopener" style="color:#4169e1;font-weight:700;">${escapeHTML(row.jira_issue_key)}</a></td>
        <td><span class="status-badge in-progress">${escapeHTML(row.jira_status)}</span></td>
        <td><span class="status-badge ${statusClass(row.workflow_status)}">${escapeHTML(row.workflow_status)}</span></td>
        <td><button class="secondary-button" style="padding:5px 9px;font-size:10px;" onclick="syncJiraFromTable('${escapeHTML(row.ticket_id)}')">↻ Sync</button></td>
      </tr>`).join("") : '<tr><td colspan="6">No linked Jira tickets yet. Open any ticket to push it to Jira.</td></tr>';

    const emailRows = data.recent_emails || [];
    $("emailLogsBody").innerHTML = emailRows.length ? emailRows.map((row) => `
      <tr>
        <td><span class="ticket-id">${escapeHTML(row.ticket_id)}</span></td>
        <td>${escapeHTML(row.recipient)}</td>
        <td>${escapeHTML(row.event_type)}</td>
        <td><span class="status-badge ${row.status === "sent" ? "resolved" : "open"}">${escapeHTML(row.status)}</span></td>
        <td>${formatDateTime(row.sent_at)}</td>
      </tr>`).join("") : '<tr><td colspan="5">No email notifications dispatched yet.</td></tr>';
  } catch (error) {
    showToast(`Could not load integrations: ${error.message}`, true);
  }
}

async function refreshEscalations() {
  try {
    const [escRes, actRes] = await Promise.all([api("/escalations"), api("/activity")]);
    const escRows = escRes.escalations || [];
    $("escalationsBody").innerHTML = escRows.length ? escRows.map((row) => `
      <tr>
        <td><span class="ticket-id">${escapeHTML(row.ticket_id)}</span></td>
        <td>${escapeHTML(row.subject || "")}</td>
        <td><strong>${escapeHTML(row.assigned_team)}</strong></td>
        <td>${escapeHTML(row.escalation_reason)}</td>
        <td>${row.jira_issue_key ? `<a href="${escapeHTML(row.jira_url || "#")}" target="_blank" rel="noopener" style="color:#4169e1;font-weight:700;">${escapeHTML(row.jira_issue_key)}</a>` : "—"}</td>
        <td><span class="status-badge ${statusClass(row.workflow_status || row.status)}">${escapeHTML(row.workflow_status || row.status)}</span></td>
        <td>${row.status === "Resolved" ? "✓ Done" : `<button class="secondary-button" style="padding:5px 9px;font-size:10px;" onclick="resolveEscalation(${row.escalation_id})">✓ Resolve</button>`}</td>
      </tr>`).join("") : '<tr><td colspan="6">No escalated tickets recorded yet.</td></tr>';

    const actRows = actRes.activities || [];
    $("activityLogsBody").innerHTML = actRows.length ? actRows.map((row) => `
      <tr>
        <td>${formatDateTime(row.timestamp)}</td>
        <td><span class="ticket-id">${escapeHTML(row.ticket_id)}</span></td>
        <td><strong>${escapeHTML(row.performed_by)}</strong></td>
        <td>${escapeHTML(row.action)}</td>
      </tr>`).join("") : '<tr><td colspan="4">No activity logged yet.</td></tr>';
  } catch (error) {
    showToast(`Could not load escalations: ${error.message}`, true);
  }
}


async function resolveEscalation(escalationId) {
  try {
    await api(`/escalations/${escalationId}`, { method: "PATCH", body: JSON.stringify({ status: "Resolved" }) });
    showToast(`Escalation #${escalationId} marked Resolved.`);
    await refreshEscalations();
    await refreshTickets();
  } catch (error) {
    showToast(`Could not resolve escalation: ${error.message}`, true);
  }
}

function renderTrendSVG(daily) {
  const container = $("m4TrendChart");
  if (!container) return;
  if (!daily.length) {
    container.innerHTML = '<p class="model-source-note">No data yet. Click Load Demo Data to populate charts.</p>';
    return;
  }
  const W = 540, H = 220, padL = 34, padR = 16, padT = 18, padB = 30;
  const maxV = Math.max(4, ...daily.map((d) => Math.max(d.received || 0, d.resolved || 0)));
  const stepX = (W - padL - padR) / Math.max(1, daily.length - 1);
  const yOf = (v) => H - padB - ((v / maxV) * (H - padT - padB));
  const xOf = (i) => padL + i * stepX;

  const recPts = daily.map((d, i) => `${xOf(i).toFixed(1)},${yOf(d.received || 0).toFixed(1)}`);
  const resPts = daily.map((d, i) => `${xOf(i).toFixed(1)},${yOf(d.resolved || 0).toFixed(1)}`);
  const recArea = `${padL},${H - padB} ${recPts.join(" ")} ${xOf(daily.length - 1).toFixed(1)},${H - padB}`;
  const resArea = `${padL},${H - padB} ${resPts.join(" ")} ${xOf(daily.length - 1).toFixed(1)},${H - padB}`;

  let grid = "";
  for (let g = 0; g <= 4; g++) {
    const val = Math.round((maxV / 4) * g);
    const y = yOf(val).toFixed(1);
    grid += `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="#1e2a3f" stroke-dasharray="3 4"/>`;
    grid += `<text x="${padL - 8}" y="${Number(y) + 4}" text-anchor="end" fill="#8b9bb4" font-size="10">${val}</text>`;
  }

  const dotsRec = daily.map((d, i) => `<circle cx="${xOf(i).toFixed(1)}" cy="${yOf(d.received || 0).toFixed(1)}" r="4.5" fill="#2f81f7" stroke="#0d131f" stroke-width="2"><title>${escapeHTML(d.label)}: ${d.received} received</title></circle>`).join("");
  const dotsRes = daily.map((d, i) => `<circle cx="${xOf(i).toFixed(1)}" cy="${yOf(d.resolved || 0).toFixed(1)}" r="4.5" fill="#10b981" stroke="#0d131f" stroke-width="2"><title>${escapeHTML(d.label)}: ${d.resolved} resolved</title></circle>`).join("");
  const labels = daily.map((d, i) => `<text x="${xOf(i).toFixed(1)}" y="${H - 8}" text-anchor="middle" fill="#8b9bb4" font-size="10">${escapeHTML(d.label)}</text>`).join("");

  container.innerHTML = `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto;display:block;">
    <defs>
      <linearGradient id="recGrad" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#2f81f7" stop-opacity="0.32"/><stop offset="100%" stop-color="#2f81f7" stop-opacity="0.02"/></linearGradient>
      <linearGradient id="resGrad" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#10b981" stop-opacity="0.28"/><stop offset="100%" stop-color="#10b981" stop-opacity="0.02"/></linearGradient>
    </defs>
    ${grid}
    <polygon points="${recArea}" fill="url(#recGrad)"/>
    <polygon points="${resArea}" fill="url(#resGrad)"/>
    <polyline points="${recPts.join(" ")}" fill="none" stroke="#2f81f7" stroke-width="2.5" stroke-linejoin="round"/>
    <polyline points="${resPts.join(" ")}" fill="none" stroke="#10b981" stroke-width="2.5" stroke-linejoin="round"/>
    ${dotsRec}${dotsRes}${labels}
  </svg>`;
}

function donutSVG(pct, color, label, sublabel) {
  const clamped = Math.max(0, Math.min(100, Number(pct) || 0));
  const r = 38, c = 2 * Math.PI * r;
  const dash = ((clamped / 100) * c).toFixed(1);
  return `<div style="background:#090f1a;border:1px solid #1e2a3f;border-radius:12px;padding:16px 10px;">
    <svg viewBox="0 0 100 100" style="width:94px;height:94px;display:block;margin:0 auto 10px;">
      <circle cx="50" cy="50" r="${r}" fill="none" stroke="#162033" stroke-width="9"/>
      <circle cx="50" cy="50" r="${r}" fill="none" stroke="${color}" stroke-width="9" stroke-linecap="round"
              stroke-dasharray="${dash} ${c.toFixed(1)}" transform="rotate(-90 50 50)"/>
      <text x="50" y="54" text-anchor="middle" fill="#ffffff" font-size="18" font-weight="800">${Math.round(clamped)}%</text>
    </svg>
    <div style="font-size:12px;font-weight:700;color:#f8fafc;">${escapeHTML(label)}</div>
    <div style="font-size:10px;color:#8b9bb4;margin-top:4px;">${escapeHTML(sublabel)}</div>
  </div>`;
}

async function handleSeedDemoData() {
  const btn = $("seedDemoBtn");
  if (btn) { btn.disabled = true; btn.textContent = "Loading 35 demo tickets…"; }
  try {
    const res = await api("/admin/seed-demo", { method: "POST" });
    await refreshTickets();
    await refreshAnalyticsView();
    showToast(`Loaded ${res.tickets} demo tickets, ${res.jira_tickets} Jira links, and ${res.feedback} ratings!`);
  } catch (error) {
    showToast(`Demo seed failed: ${error.message}`, true);
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "✦ Load Demo Data (35 Tickets)"; }
  }
}

async function refreshAnalyticsView() {
  try {
    const m = await api("/analytics");
    $("m4TodayMetric").textContent = String(m.tickets_today ?? 0);
    $("m4TotalFoot").textContent = `Total processed: ${m.total_tickets ?? 0} · Resolved: ${m.resolved_tickets ?? 0}`;
    $("m4AiRateMetric").textContent = `${m.ai_resolution_rate ?? 0}%`;
    $("m4LatencyMetric").textContent = `${m.avg_processing_time_sec ?? 0}s`;
    $("m4SlaFoot").textContent = `Target SLA: <5.0s · ${m.sla_under_5s_pct ?? 100}% within SLA`;
    $("m4SatisfactionMetric").textContent = m.user_satisfaction_pct !== null && m.user_satisfaction_pct !== undefined ? `${m.user_satisfaction_pct}%` : "No ratings";
    $("m4FeedbackFoot").textContent = m.feedback_count ? `${m.feedback_count} rating(s) · Avg ${m.avg_rating}/5 (Target ≥85%)` : "Click Load Demo Data to populate ratings";

    renderTrendSVG(m.daily_volume || []);

    const donutGrid = $("m4DonutGrid");
    if (donutGrid) {
      const satPct = m.user_satisfaction_pct ?? 0;
      const slaPct = m.sla_under_5s_pct ?? 100;
      const aiPct = m.ai_resolution_rate ?? 0;
      donutGrid.innerHTML =
        donutSVG(aiPct, "#2f81f7", "AI Resolution", "Automated fixes") +
        donutSVG(slaPct, "#7bb6ff", "SLA (<5s)", `Avg ${m.avg_processing_time_sec ?? 0}s`) +
        donutSVG(satPct, "#10b981", "Satisfaction", m.feedback_count ? `${m.feedback_count} reviews` : "Target ≥85%");
    }

    const queues = m.queues || [];
    const maxQ = Math.max(1, ...queues.map((q) => q.count || 0));
    const qBox = $("m4QueueChart");
    if (qBox) {
      qBox.innerHTML = queues.length ? queues.map((q) => {
        const pct = Math.round(((q.count || 0) / maxQ) * 100);
        return `<div>
          <div class="bar-label"><span>${escapeHTML(q.queue)}</span><strong>${q.count} tickets</strong></div>
          <div class="bar-track"><div class="bar-fill" style="width:${pct}%"></div></div>
        </div>`;
      }).join("") : '<p class="model-source-note">No queue data yet.</p>';
    }

    const wf = m.escalation_workflow || {};
    const stages = [
      ["01", "AI Classification", `${wf.ai_classified ?? 0} tickets classified`],
      ["02", "AI Resolution Attempt", `${wf.ai_resolution_attempt ?? 0} resolved automatically`],
      ["03", "Human Agent Review", `${wf.human_agent_review ?? 0} escalated to support teams`],
      ["04", "Resolution Validation", `${wf.resolution_validation ?? 0} tickets in progress`],
    ];
    $("m4FunnelList").innerHTML = stages.map(([num, title, desc]) => `
      <div class="workflow-step">
        <span class="step-number">${num}</span>
        <span class="step-check">✓</span>
        <div class="milestone-info"><strong>${escapeHTML(title)}</strong><small>${escapeHTML(desc)}</small></div>
      </div>`).join("");
  } catch (error) {
    showToast(`Could not load analytics: ${error.message}`, true);
  }
}

init();
