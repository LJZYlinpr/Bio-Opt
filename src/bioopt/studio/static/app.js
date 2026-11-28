const $ = (selector, root = document) => root.querySelector(selector);
const state = { quests: [], selected: null, log: "", presets: [], chosenPreset: null, polling: null };
const ACTIVE = new Set(["deploying", "running", "pausing", "paused"]);
const POLLING = new Set(["deploying", "running", "pausing"]);

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char]);
}

function first(...values) {
  return values.find((value) => value !== undefined && value !== null && value !== "");
}

function slug(value) {
  return String(value || "unknown").toLowerCase().replace(/[^a-z0-9]+/g, "-");
}

function repoName(quest) {
  const config = quest?.config || {};
  const repository = first(config.repository, quest?.repository, quest?.repo, "");
  if (repository) {
    const clean = String(repository).replace(/\.git\/?$/, "").replace(/\/$/, "");
    const last = clean.split(/[/:]/).filter(Boolean).pop();
    if (last) return last;
  }
  return first(quest?.title, quest?.name, quest?.project, quest?.id, "Optimization run");
}

function statusOf(quest) {
  return String(first(quest?.status, quest?.state, "created")).toLowerCase();
}

function roundsOf(quest) {
  const rounds = quest?.rounds || quest?.attempts || [];
  return Array.isArray(rounds) ? rounds : Object.values(rounds || {});
}

function niceStatus(status) {
  const labels = {
    created: "Setup ready", deploying: "Deploying", deployed: "Deployed", running: "Optimizing", pausing: "Pausing at checkpoint",
    paused: "Paused", completed: "Completed", failed: "Failed", interrupted: "Interrupted",
    baseline: "Measuring baseline", qualifying: "Qualifying baseline", optimizing: "Optimizing",
  };
  return labels[status] || status.replace(/[_-]+/g, " ").replace(/^./, (letter) => letter.toUpperCase());
}

function dateValue(value) {
  if (!value) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

function timeAgo(value) {
  const date = dateValue(value);
  if (!date) return "—";
  const seconds = Math.max(0, Math.floor((Date.now() - date.getTime()) / 1000));
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  if (seconds < 30 * 86400) return `${Math.floor(seconds / 86400)}d ago`;
  return date.toLocaleDateString();
}

function prettyNumber(value, suffix = "") {
  const num = Number(value);
  if (!Number.isFinite(num)) return "—";
  return `${new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(num)}${suffix}`;
}

function findNumber(source, keys) {
  if (!source || typeof source !== "object") return undefined;
  for (const key of keys) {
    const value = key.split(".").reduce((node, part) => node?.[part], source);
    if (value !== undefined && value !== null && value !== "" && Number.isFinite(Number(value))) return Number(value);
  }
  return undefined;
}

function speedupOf(record) {
  const attempt = record?.attempts?.at?.(-1);
  const source = attempt?.receipt || record?.receipt || record;
  const direct = findNumber(source, ["speedup", "speedup_factor", "performance.speedup", "comparison.speedup", "summary.median_paired_speedup"]);
  if (direct !== undefined) return direct;
  const baseline = findNumber(source, ["baseline_seconds", "baseline_wall_seconds", "baseline.runtime_seconds", "baseline.wall_seconds"]);
  const candidate = findNumber(source, ["candidate_seconds", "candidate_wall_seconds", "candidate.runtime_seconds", "candidate.wall_seconds"]);
  return baseline && candidate ? baseline / candidate : undefined;
}

function bestRecord(quest) {
  const rounds = roundsOf(quest);
  const accepted = rounds.filter((round) => round?.status === "promoted" || round?.accepted === true || round?.outcome === "accepted" || round?.decision === "accepted");
  return accepted.at(-1) || null;
}

function bestSpeedup(quest) {
  const record = bestRecord(quest);
  return record ? speedupOf(record) : findNumber(quest, ["latest_accepted_gain", "best_speedup"]);
}

function notify(message, kind = "") {
  const item = document.createElement("div");
  item.className = `toast ${kind}`;
  item.textContent = message;
  $("#toast-region").append(item);
  window.setTimeout(() => item.remove(), 4800);
}

async function loginAfterUnauthorized() {
  const token = window.prompt("BioOpt requires its local Studio access token. Paste the token shown by the running server to continue.");
  if (!token) return false;
  const response = await fetch("/api/login", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token }),
  });
  let result = {};
  try { result = await response.json(); } catch { /* empty response */ }
  if (!response.ok || result.ok !== true) throw new Error(result.error || "Login was rejected.");
  return true;
}

async function api(path, options = {}, retry = true) {
  const response = await fetch(path, { credentials: "same-origin", ...options, headers: { ...(options.body ? { "Content-Type": "application/json" } : {}), ...(options.headers || {}) } });
  if (response.status === 401 && retry) {
    if (await loginAfterUnauthorized()) return api(path, options, false);
    throw new Error("Authentication was cancelled.");
  }
  let payload;
  try { payload = await response.json(); } catch { payload = {}; }
  if (!response.ok) throw new Error(payload.error || `Request failed (${response.status}).`);
  return payload;
}

function showService(online, label = "") {
  const node = $("#service-state");
  const dot = $(".online-dot");
  node.textContent = label || (online ? "BioOpt service connected" : "BioOpt service unavailable");
  dot.classList.toggle("offline", !online);
}

function renderSidebar() {
  const list = $("#quest-list");
  const sorted = [...state.quests].sort((a, b) => (dateValue(b.updated_at)?.getTime() || 0) - (dateValue(a.updated_at)?.getTime() || 0));
  $("#quest-count").textContent = String(sorted.length);
  list.innerHTML = sorted.map((quest) => {
    const status = statusOf(quest);
    const selected = state.selected?.id === quest.id;
    return `<button class="quest-link${selected ? " selected" : ""}" type="button" data-open-quest="${esc(quest.id)}" title="${esc(repoName(quest))}"><i class="quest-mini-dot ${esc(slug(status))}" aria-hidden="true"></i><span>${esc(repoName(quest))}</span></button>`;
  }).join("");
}

function renderOverview() {
  const quests = state.quests;
  const active = quests.filter((quest) => ACTIVE.has(statusOf(quest))).length;
  const completed = quests.filter((quest) => ["completed", "failed"].includes(statusOf(quest))).length;
  const accepted = quests.filter((quest) => Number(quest.promoted_count || 0) > 0 || roundsOf(quest).some((round) => round?.status === "promoted" || round?.accepted === true || round?.outcome === "accepted" || round?.decision === "accepted")).length;
  $("#active-count").textContent = String(active);
  $("#completed-count").textContent = String(completed);
  $("#accepted-count").textContent = String(accepted);
  const sorted = [...quests].sort((a, b) => (dateValue(b.updated_at)?.getTime() || 0) - (dateValue(a.updated_at)?.getTime() || 0));
  $("#empty-state").classList.toggle("hidden", sorted.length > 0);
  $("#runs-table-wrap").classList.toggle("hidden", sorted.length === 0);
  $("#runs-table").innerHTML = sorted.map((quest) => {
    const status = statusOf(quest);
    const rounds = roundsOf(quest);
    const roundsCompleted = first(quest.rounds_completed, rounds.length);
    const roundsTotal = first(quest.rounds_total, quest?.config?.rounds);
    const speedup = bestSpeedup(quest);
    const ref = first(quest?.config?.ref, quest?.ref);
    return `<tr><td><button class="row-button" type="button" data-open-quest="${esc(quest.id)}"><span class="table-run-name">${esc(repoName(quest))}</span><span class="table-run-repo">${esc(ref ? `ref: ${ref}` : first(quest?.config?.repository, quest?.repository, "repository not recorded"))}</span></button></td><td><span class="status-chip ${esc(slug(status))}">${esc(niceStatus(status))}</span></td><td>${esc(roundsCompleted)}${roundsTotal ? ` / ${esc(roundsTotal)}` : ""}</td><td><span class="best-speedup">${speedup === undefined ? "—" : `${prettyNumber(speedup, "×")}`}</span></td><td>${esc(timeAgo(first(quest.updated_at, quest.created_at)))}</td></tr>`;
  }).join("");
  $("#last-updated").textContent = `Updated ${new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`;
}

function getBaseline(quest) {
  const qualification = quest?.baseline_qualification;
  if (qualification && typeof qualification === "object") {
    const attempts = Array.isArray(qualification.attempts) ? qualification.attempts : [];
    const attempt = [...attempts].reverse().find((item) => item.status === "pass") || attempts.at(-1);
    return { ...qualification, attempt, receipt: attempt?.receipt };
  }
  return first(quest?.baseline, quest?.qualification, quest?.deployment?.baseline, null);
}

function baselineMetrics(baseline) {
  const source = baseline?.receipt || baseline?.metrics || baseline?.timing || baseline?.result || baseline || {};
  const seconds = findNumber(source, ["wall_seconds", "runtime_seconds", "elapsed_seconds", "seconds", "median_seconds", "duration_seconds", "baseline_seconds", "summary.baseline.median_seconds"]);
  const memoryGb = findNumber(source, ["peak_memory_gb", "memory_gb", "max_rss_gb", "peak_rss_gb"]);
  const memoryKib = findNumber(source, ["summary.baseline.max_observed_rss_kib"]);
  const cpu = findNumber(source, ["cpu_cores", "cores", "cpu_count"]);
  const samples = findNumber(source, ["repeats", "n_repeats", "sample_count", "runs"]);
  return { seconds, memory: memoryGb ?? (memoryKib === undefined ? undefined : memoryKib / (1024 * 1024)), cpu, samples };
}

function verificationOf(source) {
  return first(source?.receipt?.status, source?.verification, source?.verification_result, source?.checks, source?.acceptance, source?.status, null);
}

function verificationLabel(value) {
  if (value === true) return "Passed";
  if (value === false) return "Failed";
  if (typeof value === "string") {
    const normalized = value.toLowerCase();
    if (["pass", "passed", "success", "promoted"].includes(normalized)) return "Passed";
    if (["fail", "failed", "rejected", "performance_failed", "validation_failed"].includes(normalized)) return "Failed";
    if (["pending", "running", "interrupted", "no_change"].includes(normalized)) return normalized.replace(/[_-]+/g, " ").replace(/^./, (letter) => letter.toUpperCase());
    return value.replace(/[_-]+/g, " ");
  }
  if (value && typeof value === "object") return verificationLabel(first(value.status, value.result, value.summary, value.passed === true ? "Passed" : value.passed === false ? "Failed" : "Recorded"));
  return "Pending";
}

function currentPhase(quest) {
  const status = statusOf(quest);
  if (status === "created") return 0;
  if (status === "deploying") return 1;
  if (status === "deployed") return getBaseline(quest) ? 2 : 1;
  if (status === "running" || status === "pausing" || status === "paused" || status === "interrupted") {
    return quest?.incumbent ? 3 : 2;
  }
  return 4;
}

function phaseTrack(quest) {
  const current = currentPhase(quest);
  const labels = ["Setup", "Deploy", "Baseline", "Optimize", "Review"];
  return `<div class="phase-track" aria-label="Optimization stages">${labels.map((label, index) => `${index ? '<span class="phase-connector"></span>' : ""}<div class="phase-step ${index < current ? "done" : index === current ? "current" : ""}"><span class="phase-node">${index < current ? "✓" : index + 1}</span><span>${label}</span></div>`).join("")}</div>`;
}

function roundState(round) {
  const attempt = round?.attempts?.at?.(-1);
  const decision = String(first(round?.outcome, round?.decision, round?.status, attempt?.status, "recorded")).toLowerCase();
  if (round?.accepted === true || decision.includes("accept") || decision === "promoted") return "accepted";
  if (round?.accepted === false || decision.includes("reject") || decision.includes("fail")) return "rejected";
  return "";
}

function roundDescription(round) {
  const attempt = round?.attempts?.at?.(-1);
  return first(attempt?.hypothesis, round?.hypothesis, round?.summary, round?.change, round?.description, round?.candidate?.summary, round?.result?.summary, "No hypothesis or outcome recorded yet.");
}

function roundVerification(round) {
  const attempt = round?.attempts?.at?.(-1);
  const receipt = attempt?.receipt || round?.receipt;
  const verdict = verificationLabel(first(receipt?.status, verificationOf(round)));
  const speedup = speedupOf(round);
  const outcome = first(round?.outcome, round?.decision, round?.status, attempt?.status, "in progress");
  return `${outcome}${verdict !== "Pending" ? ` · verification ${verdict}` : ""}${speedup !== undefined ? ` · ${prettyNumber(speedup, "×")}` : ""}`;
}

function renderRounds(quest) {
  const rounds = roundsOf(quest);
  if (!rounds.length) return '<div class="log-empty">No optimization rounds have been recorded. Deploy the repository to establish its baseline.</div>';
  const best = bestRecord(quest);
  return `<div class="round-list">${rounds.map((round, index) => {
    const decision = roundState(round);
    const speedup = speedupOf(round);
    const attempt = round?.attempts?.at?.(-1);
    const title = first(round?.round, round?.number, round?.index, index + 1);
    const active = quest.active_round !== undefined && (String(quest.active_round) === String(title) || quest.active_round === `round:${title}`);
    const isBest = best === round;
    const recordLabel = typeof title === "number" ? `Round ${title}` : String(title).toLowerCase().includes("round") ? title : `Round ${index + 1}`;
    const outcome = first(round?.outcome, round?.decision, round?.status, attempt?.status, "Recorded");
    return `<article class="round-card ${decision}${active ? " active" : ""}"><div class="round-head"><span class="round-name">${esc(recordLabel)}${active ? " · current" : ""}</span><span class="round-summary">${isBest ? '<span class="current-best">Latest accepted</span>' : ""}<span class="round-speedup">${speedup === undefined ? "" : `${prettyNumber(speedup, "×")}`}</span><span class="status-chip ${decision}">${esc(outcome)}</span></span></div><p>${esc(roundDescription(round))}</p><div class="round-foot"><span>${esc(roundVerification(round))}</span><span>${esc(timeAgo(first(attempt?.ended_at, attempt?.started_at, round?.updated_at, round?.created_at)))}</span></div></article>`;
  }).join("")}</div>`;
}

function actionButtons(quest) {
  const status = statusOf(quest);
  const buttons = [];
  if (status === "created") buttons.push(["deploy", "Deploy workflow", "button-primary"]);
  if ((status === "failed" || status === "interrupted") && !quest.deployment) buttons.push(["deploy", "Retry deployment", "button-primary"]);
  if (status === "deployed") buttons.push(["start", "Start optimization", "button-primary"]);
  if (status === "running") buttons.push(["pause", "Pause", "button-secondary"]);
  if (status === "paused" || (status === "interrupted" && quest.deployment)) buttons.push(["resume", "Resume", "button-primary"]);
  return buttons.map(([action, label, style]) => `<button class="button ${style}" type="button" data-quest-action="${action}" data-quest-id="${esc(quest.id)}">${label}</button>`).join("");
}

function renderDetail() {
  const quest = state.selected;
  if (!quest) return;
  const config = quest.config || {};
  const status = statusOf(quest);
  const baseline = getBaseline(quest);
  const metrics = baselineMetrics(baseline);
  const verification = verificationLabel(verificationOf(baseline));
  const deployment = quest.deployment || {};
  const best = bestRecord(quest);
  const speedup = best ? speedupOf(best) : undefined;
  const rounds = roundsOf(quest);
  const budget = findNumber(config, ["rounds", "max_rounds"]);
  const progress = budget ? Math.min(100, (rounds.length / budget) * 100) : rounds.length ? 100 : 0;
  const repo = first(config.repository, quest.repository, "Repository not recorded");
  const ref = first(config.ref, quest.ref, "default ref");
  const phaseMessage = first(quest.phase, quest.current_phase, status === "pausing" ? "Pause requested. BioOpt is finishing the current verification checkpoint." : null, "Changes are tracked against the deployed repository and its declared test inputs.");
  const baselineStatus = baseline ? verification : ["running", "completed", "failed"].includes(status) ? "Not recorded" : "Pending";
  const logs = state.log || first(deployment.log, quest.log, "");
  const deploymentText = first(deployment.status, deployment.state, status === "created" ? "Not deployed" : niceStatus(status));
  $("#overview-view").classList.add("hidden");
  $("#detail-view").classList.remove("hidden");
  $("#crumb-current").textContent = repoName(quest);
  $("#detail-view").innerHTML = `
    <button id="back-to-overview" class="detail-back" type="button"><span aria-hidden="true">←</span> All optimization runs</button>
    <div class="detail-title-row"><div><div class="eyebrow"><span class="eyebrow-rule"></span>Optimization workspace</div><h1>${esc(repoName(quest))}</h1><div class="detail-subtitle">${esc(repo)} · ${esc(ref)}</div></div><div class="detail-actions"><span class="status-chip ${esc(slug(status))}">${esc(niceStatus(status))}</span>${actionButtons(quest)}</div></div>
    ${quest.error ? `<div class="quest-error" role="alert"><strong>Attention</strong><span>${esc(quest.error)}</span></div>` : ""}
    ${phaseTrack(quest)}
    <p class="deployment-note">${esc(phaseMessage)}</p>
    <div class="detail-grid"><div>
      <section class="panel"><div class="panel-heading"><h2>Baseline &amp; verification</h2><span class="panel-kicker">${baseline ? "Recorded measurements" : "Waiting for deployment"}</span></div>
        <div class="baseline-values"><div class="metric-tile"><span>Wall time</span><strong>${metrics.seconds === undefined ? "—" : prettyNumber(metrics.seconds, " s")}</strong><small>Baseline run</small></div><div class="metric-tile"><span>Peak memory</span><strong>${metrics.memory === undefined ? "—" : prettyNumber(metrics.memory, " GB")}</strong><small>Measured if available</small></div><div class="metric-tile"><span>Paired repeats</span><strong>${metrics.samples === undefined ? "—" : prettyNumber(metrics.samples)}</strong><small>${metrics.cpu === undefined ? "CPU not recorded" : `${prettyNumber(metrics.cpu)} CPU cores`}</small></div></div>
        <div class="verification-line ${baselineStatus.toLowerCase().includes("fail") ? "fail" : ""}"><span class="verification-mark" aria-hidden="true">${baselineStatus === "Passed" ? "✓" : baselineStatus === "Failed" ? "!" : "◷"}</span><span>Baseline qualification: <b>${esc(baselineStatus)}</b>${baseline?.summary ? ` · ${esc(baseline.summary)}` : ""}</span></div>
      </section>
      <section class="panel"><div class="panel-heading"><h2>Optimization rounds</h2><span class="panel-kicker">${rounds.length}${budget ? ` / ${budget}` : ""} recorded</span></div><progress class="progress-bar" max="100" value="${progress}" aria-label="Round budget used"></progress><div class="round-list-wrap">${renderRounds(quest)}</div></section>
    </div><div>
      <section class="panel"><div class="panel-heading"><h2>Latest accepted candidate</h2><span class="panel-kicker">Current incumbent</span></div><div class="candidate-area"><div class="best-candidate"><small>Gain vs prior implementation</small><strong>${speedup === undefined ? "Awaiting comparison" : prettyNumber(speedup, "×")}</strong></div><div class="detail-meta"><div class="meta-row"><span>Verification</span><span>${esc(best ? verificationLabel(speedupOf(best) !== undefined ? "pass" : verificationOf(best)) : "Pending")}</span></div><div class="meta-row"><span>Decision</span><span>${esc(best ? first(best.status, best.outcome, best.decision, "Recorded") : "No candidate yet")}</span></div><div class="meta-row"><span>Updated</span><span>${esc(timeAgo(first(quest.updated_at, quest.created_at)))}</span></div><div class="meta-row"><span>Data input</span><span>${esc(first(config.data, config.test_data, "Not specified"))}</span></div><div class="meta-row"><span>Task guidance</span><span>${esc(first(config.hint, "Not specified"))}</span></div></div></div></section>
      <section class="panel"><div class="panel-heading"><h2>Deployment status</h2><span class="panel-kicker">${esc(deploymentText)}</span></div><p class="deployment-note">${esc(first(deployment.message, deployment.summary, "Repository setup and workflow logs appear here as deployment progresses."))}</p><div class="detail-meta"><div class="meta-row"><span>Repository</span><span>${esc(repo)}</span></div><div class="meta-row"><span>Reference</span><span>${esc(ref)}</span></div><div class="meta-row"><span>Deployed revision</span><span>${esc(first(deployment.revision, "Not prepared"))}</span></div><div class="meta-row"><span>Equivalence contract</span><span>${esc(first(deployment.equivalence_contract, "Not recorded"))}</span></div><div class="meta-row"><span>Declared outputs</span><span>${esc(Array.isArray(deployment.outputs) ? deployment.outputs.join(", ") : "Not recorded")}</span></div><div class="meta-row"><span>Round limit</span><span>${budget === undefined ? "Not set" : budget}</span></div></div></section>
      <section class="panel"><div class="panel-heading"><h2>Activity log</h2><span class="panel-kicker">Latest output</span></div><pre class="live-log">${logs ? esc(logs) : '<span class="log-empty">No log output yet.</span>'}</pre></section>
    </div></div>`;
}

function render() {
  renderSidebar();
  renderOverview();
  if (state.selected) renderDetail();
}

function showOverview() {
  state.selected = null;
  state.log = "";
  $("#detail-view").classList.add("hidden");
  $("#overview-view").classList.remove("hidden");
  $("#crumb-current").textContent = "Optimization runs";
  render();
  window.history.replaceState({}, "", window.location.pathname);
}

async function selectQuest(id, updateUrl = true) {
  try {
    const quest = await api(`/api/quests/${encodeURIComponent(id)}`);
    state.selected = quest;
    state.quests = [quest, ...state.quests.filter((item) => item.id !== quest.id)];
    state.log = "";
    render();
    if (updateUrl) window.history.replaceState({}, "", `?quest=${encodeURIComponent(id)}`);
    refreshSelectedLog();
  } catch (error) { notify(error.message, "error"); }
}

async function refreshSelectedLog() {
  if (!state.selected?.id) return;
  try {
    const result = await api(`/api/quests/${encodeURIComponent(state.selected.id)}/log`);
    state.log = typeof result.log === "string" ? result.log : JSON.stringify(result.log ?? "", null, 2);
    if (state.selected) renderDetail();
  } catch (error) {
    if (!String(error.message).includes("404")) console.warn("Unable to refresh quest log", error);
  }
}

async function refreshWorkspace(showErrors = false) {
  try {
    const [health, quests] = await Promise.all([api("/api/health"), api("/api/quests")]);
    const list = Array.isArray(quests) ? quests : first(quests.quests, quests.items, []);
    state.quests = Array.isArray(list) ? list : [];
    showService(true, first(health.service, health.message, "BioOpt service connected"));
    if (state.selected?.id) {
      const latest = state.quests.find((item) => item.id === state.selected.id);
      if (latest) {
        const fetched = await api(`/api/quests/${encodeURIComponent(state.selected.id)}`);
        state.selected = fetched;
        state.quests = [fetched, ...state.quests.filter((item) => item.id !== fetched.id)];
        await refreshSelectedLog();
      } else {
        state.selected = null;
      }
    }
    render();
  } catch (error) {
    showService(false);
    if (showErrors) notify(error.message, "error");
  }
}

function openDialog() {
  $("#form-error").classList.add("hidden");
  $("#new-run-dialog").showModal();
  $("#repository").focus();
}

function renderPresets() {
  const section = $("#presets-section");
  if (!state.presets.length) { section.classList.add("hidden"); return; }
  section.classList.remove("hidden");
  $("#preset-list").innerHTML = state.presets.map((preset) => `<button class="preset-button" type="button" data-preset="${esc(preset.id)}" title="${esc(preset.description || preset.title || "Apply example settings")}">${esc(preset.title || preset.id)}</button>`).join("");
}

function applyPreset(preset) {
  state.chosenPreset = preset.id;
  $("#repository").value = preset.repository || "";
  $("#ref").value = preset.ref || "";
  $("#data").value = preset.data || "";
  $("#hint").value = preset.hint || "";
  document.querySelectorAll(".preset-button").forEach((button) => button.classList.toggle("selected", button.dataset.preset === preset.id));
  notify(`${preset.title || "Example"} settings loaded. Review them before creating the workspace.`);
}

function clearPresetOnEdit(field) {
  if (!state.chosenPreset) return;
  const preset = state.presets.find((item) => item.id === state.chosenPreset);
  if (preset && $(`#${field}`).value === (preset[field] || "")) return;
  state.chosenPreset = null;
  document.querySelectorAll(".preset-button").forEach((button) => button.classList.remove("selected"));
  notify("Repository settings changed; this workspace will use a custom setup.");
}

function setFormError(message) {
  const box = $("#form-error");
  box.textContent = message;
  box.classList.remove("hidden");
}

async function createQuest(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const values = new FormData(form);
  const body = {
    repository: String(values.get("repository") || "").trim(),
    rounds: Number(values.get("rounds") || 3),
    repeats: Number(values.get("repeats") || 3),
    timeout_seconds: Number(values.get("timeout_seconds") || 300),
  };
  for (const name of ["ref", "data", "hint"]) {
    const value = String(values.get(name) || "").trim();
    if (value) body[name] = value;
  }
  const minimum = String(values.get("min_speedup") || "").trim();
  if (minimum) body.min_speedup = Number(minimum);
  if (state.chosenPreset) body.preset = state.chosenPreset;
  const button = $("#create-button");
  button.disabled = true;
  button.textContent = "Creating workspace…";
  $("#form-error").classList.add("hidden");
  try {
    const quest = await api("/api/quests", { method: "POST", body: JSON.stringify(body) });
    $("#new-run-dialog").close();
    form.reset();
    state.chosenPreset = null;
    document.querySelectorAll(".preset-button").forEach((presetButton) => presetButton.classList.remove("selected"));
    await refreshWorkspace();
    await selectQuest(quest.id);
    notify("Workspace created. Deploy it when you are ready to begin.");
  } catch (error) { setFormError(error.message); }
  finally { button.disabled = false; button.innerHTML = 'Create workspace <span aria-hidden="true">↗</span>'; }
}

async function performAction(id, action, button) {
  if (button) { button.disabled = true; button.dataset.originalText = button.textContent; button.textContent = "Working…"; }
  try {
    const quest = await api(`/api/quests/${encodeURIComponent(id)}/${action}`, { method: "POST", body: "{}" });
    state.selected = quest;
    state.quests = [quest, ...state.quests.filter((item) => item.id !== id)];
    await refreshSelectedLog();
    render();
    notify(`${action[0].toUpperCase()}${action.slice(1)} request recorded.`);
  } catch (error) { notify(error.message, "error"); }
  finally { if (button) { button.disabled = false; button.textContent = button.dataset.originalText || button.textContent; } }
}

document.addEventListener("click", (event) => {
  const trigger = event.target.closest("[data-open-quest]");
  if (trigger) { selectQuest(trigger.dataset.openQuest); return; }
  const action = event.target.closest("[data-quest-action]");
  if (action) { performAction(action.dataset.questId, action.dataset.questAction, action); return; }
  const presetButton = event.target.closest("[data-preset]");
  if (presetButton) { const preset = state.presets.find((item) => item.id === presetButton.dataset.preset); if (preset) applyPreset(preset); }
});

$("#new-run-button").addEventListener("click", openDialog);
$("#empty-new-button").addEventListener("click", openDialog);
$("#close-dialog").addEventListener("click", () => $("#new-run-dialog").close());
$("#new-run-form").addEventListener("submit", createQuest);
$("#refresh-button").addEventListener("click", () => refreshWorkspace(true));
$("#nav-projects").addEventListener("click", showOverview);
$("#detail-view").addEventListener("click", (event) => { if (event.target.closest("#back-to-overview")) showOverview(); });
$("#new-run-dialog").addEventListener("click", (event) => { if (event.target === event.currentTarget) event.currentTarget.close(); });
$("#repository").addEventListener("input", () => clearPresetOnEdit("repository"));
$("#ref").addEventListener("input", () => clearPresetOnEdit("ref"));

async function init() {
  try {
    const presets = await api("/api/presets");
    state.presets = Array.isArray(presets) ? presets : first(presets.presets, presets.items, []);
    if (!Array.isArray(state.presets)) state.presets = [];
    renderPresets();
  } catch (error) { console.warn("Example presets are unavailable", error); }
  await refreshWorkspace(true);
  const initialId = new URLSearchParams(window.location.search).get("quest");
  if (initialId) await selectQuest(initialId, false);
  state.polling = window.setInterval(() => {
    const hasActive = state.quests.some((quest) => POLLING.has(statusOf(quest)));
    if (hasActive || state.selected) refreshWorkspace();
  }, 5000);
}

init();
