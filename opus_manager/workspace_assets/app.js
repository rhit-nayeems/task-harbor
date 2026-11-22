
const $ = (id) => document.getElementById(id);
const token = document.querySelector('meta[name="harbor-token"]').content;
const groups = { attention: "Needs attention", review: "Ready for review", active: "In progress",
  queued: "Queued", waiting: "Waiting for prerequisites", done: "Complete" };
const views = { overview: "Overview", changes: "Changes", activity: "Activity", context: "Context" };
const names = { claude: "Claude Code", codex: "Codex" };
const decisions = { accepted: "Accepted", needs_changes: "Changes requested", rejected: "Rejected" };
const labels = {
  RUN_STARTED: "Run started", PLAN_APPROVED: "Plan approved", IMPLEMENTATION_CHECKPOINT: "Implemented checkpoint saved",
  QA_STARTED: "Independent verification started", QA_FAILED: "Verification needs changes", QA_PASSED: "Verification passed",
  RUN_PAUSED: "Run paused", RUN_RESUMED: "Run resumed", HUMAN_TAKEOVER: "Engineer took over",
  HUMAN_HANDBACK: "Engineer handed back the checkout", AGENT_HANDOFF: "Agent switched", TASK_MERGED: "Verified checkout integrated",
  DRAFT_PR_READY: "Draft pull request opened", TASK_COMPLETE: "Task completed",
  CLARIFICATION_REQUESTED: "Question raised", OPERATOR_ANSWER: "Answer saved",
  REVIEW_REVISION_PREPARED: "Review revision prepared",
  DRAFT_PR_UPDATED: "Draft pull request updated",
};
let state, selected, filter = "all", view = "overview", request = 0, submit, timer, recentError;
const dialog = $("dialog");
const rendered = new Map();

function escape(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[char]);
}

function ticketReference(item) {
  // Roadmap tickets created before readable RM-### IDs carry a hash-based ID; label those "Roadmap".
  if (item.source_id?.startsWith("roadmap:")) return item.id?.startsWith("ROADMAP-") ? "Roadmap" : item.id;
  return item.source_id || item.id;
}

function safeUrl(value) {
  try {
    const url = new URL(value);
    return ["https:", "http:"].includes(url.protocol) && !url.username && !url.password ? escape(url.href) : "";
  } catch { return ""; }
}

function toggle(id, text, active, kind) {
  return `<button class="${kind}" type="button" data-${kind}="${id}" aria-pressed="${active}">${text}</button>`;
}

function statusLabel(item) {
  if (item.human) return "Engineer in control";
  if (item.review && ["review", "done"].includes(item.category)) return decisions[item.review];
  if (item.active) return "Agent running";
  if (item.publication) return "Publication pending";
  if (item.category === "attention") return item.paused ? "Paused" : "Needs attention";
  return groups[item.category];
}

function pill(item) {
  return `<span class="pill ${escape(item.category)}"><span class="dot ${escape(item.category)}"></span>${statusLabel(item)}</span>`;
}

function renderQueue() {
  const search = $("search").value.trim().toLowerCase();
  const rows = state?.rows ?? [];
  $("queue-count").textContent = `${rows.length} ${rows.length === 1 ? "ticket" : "tickets"}`;
  const ledger = state?.ledger;
  const waiting = ledger?.awaiting_review?.length ?? 0;
  const parts = [];
  if (waiting) parts.push(`${waiting} awaiting your review${state.review_queue_limit ? ` (new work pauses at ${state.review_queue_limit})` : ""}`);
  if (ledger?.accepted) parts.push(`${ledger.human_minutes_per_accepted_change.toFixed(1)} min per accepted change`);
  $("ledger").textContent = parts.join(" · ");
  $("ledger").hidden = !parts.length;
  const filters = { all: "All", attention: "Attention", review: "Review", active: "Running", queued: "Queued", waiting: "Waiting", done: "Done" };
  setHTML("filters", Object.entries(filters).filter(([key]) => key === "all" || key === filter || rows.some((row) => row.category === key))
    .map(([key, name]) => toggle(key, name, filter === key, "filter")).join(""));
  const matches = rows.filter((item) => (filter === "all" || item.category === filter)
    && (!search || [item.id, item.source_id, item.title].some((word) => String(word ?? "").toLowerCase().includes(search))));
  setHTML("tickets", Object.entries(groups).map(([key, name]) => {
    const items = matches.filter((item) => item.category === key);
    if (!items.length) return "";
    return `<section><h2 class="group-label">${name} <span class="muted">· ${items.length}</span></h2><div class="ticket-list">${items.map((item) =>
      `<button type="button" class="ticket-row" data-ticket="${escape(item.id)}" aria-current="${selected === item.id}"><span class="row-meta"><span class="dot ${key}"></span>${escape(ticketReference(item))}${key === "review" && waitingFor(item.id) ? `<span class="waiting-age">${escape(waitingFor(item.id))}</span>` : ""}${item.nudge ? `<span class="nudge-tag" title="${escape(item.nudge.text)}">${item.nudge.kind === "stalled" ? "Stalled" : "Waiting long"}</span>` : ""}</span><span class="row-title">${escape(item.title)}</span></button>`
    ).join("")}</div></section>`;
  }).join("") || '<p class="empty">No matching tickets.</p>');
}

function waitingFor(id) {
  const since = state?.ledger?.waiting_since?.[id];
  const hours = since ? (Date.now() - new Date(since).valueOf()) / 3_600_000 : NaN;
  if (!Number.isFinite(hours)) return "";
  return hours < 1 ? "waiting <1 h" : hours < 48 ? `waiting ${Math.round(hours)} h` : `waiting ${Math.round(hours / 24)} days`;
}

function setHTML(id, html) {
  const node = $(id);
  if (rendered.get(id) !== html) {
    node.innerHTML = html;
    rendered.set(id, html);
  }
}

function card(title, markup, extra = "") {
  return `<section class="card"><header class="card-title"><h3>${title}</h3>${extra}</header>${markup}</section>`;
}

function checkRow(label, info, pass) {
  const known = pass !== null;
  return `<div class="check-row"><span class="result ${known ? (pass ? "pass" : "fail") : ""}" aria-hidden="true">${known ? (pass ? "✓" : "!") : "·"}</span><div>${label}${info ? `<span class="check-notes">${info}</span>` : ""}</div><span class="result-text">${known ? (pass ? "Passed" : "Needs work") : "Pending"}</span></div>`;
}

function checkDetails(check, matches) {
  const passed = check.exit_code === 0 && !check.timed_out;
  const duration = Number.isFinite(check.duration_seconds) ? ` · ${check.duration_seconds.toFixed(2)} s` : "";
  const info = (check.timed_out ? "Timed out" : `Exit ${escape(check.exit_code)}`) + duration;
  const result = matches ? (passed ? "Passed" : "Failed") : "Earlier checkpoint";
  return `<details class="check-detail">
    <summary><span class="result ${matches ? (passed ? "pass" : "fail") : ""}" aria-hidden="true">${passed ? "✓" : "!"}</span>
      <span class="check-label"><code>${escape(check.command)}</code><span class="check-notes">${info}</span></span>
      <span class="result-text">${result}</span><span class="chevron" aria-hidden="true">›</span>
    </summary>
    ${check.output_truncated ? '<p class="output-note">Showing the recorded tail of the output.</p>' : ""}
    <pre>${escape(check.output || "This check produced no recorded output.")}</pre>
  </details>`;
}

function questionsCard(item) {
  const questions = Object.entries(item.questions ?? {});
  if (!questions.length) return "";
  return card("Questions for you", `<div class="card-body" id="questions">${questions.map(([key, question]) =>
    `<div class="question"><span>${escape(question)}${(item.question_options?.[key] ?? []).length
      ? `<span class="micro muted question-options">Suggested: ${item.question_options[key].map(escape).join(" · ")}</span>` : ""}</span>${!item.active ? `<button type="button" class="button secondary" data-action="answer" data-question="${escape(key)}">Answer</button>` : ""}</div>`
  ).join("")}</div>`, `<span class="micro muted">${questions.length} open</span>`);
}

function reviewCard(item, actions = true) {
  if (item.status !== "COMPLETE" && !item.reviews?.length) return "";
  const reviews = [...(item.reviews ?? [])].reverse();
  const history = reviews.map((review) => {
    const date = new Date(review.time);
    const time = Number.isNaN(date.valueOf()) ? "" : date.toLocaleString([], {dateStyle: "medium", timeStyle: "short"});
    const checkpoint = review.checkpoint === item.checkpoint && item.checkpoint ? "Current checkpoint" : review.checkpoint ? `Earlier checkpoint ${review.checkpoint.slice(0, 12)}` : "No recorded checkpoint";
    return `<div class="review-entry"><div class="review-meta"><strong>${escape(decisions[review.outcome] ?? review.outcome)}</strong>
      <span class="micro muted">${escape([checkpoint, time, `${review.active_review_minutes} min`].filter(Boolean).join(" · "))}</span></div>
      ${review.note ? `<p class="review-note">${escape(review.note)}</p>` : ""}</div>`;
  }).join("");
  const canReview = item.can_review;
  const empty = canReview ? "No decision recorded for this ticket." : "Review requires evidence for a completed checkpoint.";
  return card("Human review", `<div class="card-body">${history || `<p>${empty}</p>`}</div>`,
    canReview && actions ? `<div class="onboarding-actions">${item.review === "accepted" ? actionButton("remember", "Save lesson") : ""}${actionButton("feedback", "Record decision")}</div>` : "");
}

function prerequisiteCard(item) {
  const rows = state.rows;
  const lookup = new Map(rows.map((row) => [row.id, row]));
  const direct = new Set(item.dependencies ?? []);
  const indirect = (item.waiting_for ?? []).filter((id) => !direct.has(id));
  const dependents = rows.filter((row) => row.id !== item.id && row.dependencies?.includes(item.id));
  if (!direct.size && !indirect.length && !dependents.length) return "";

  const entries = (ids, waiting = false) => ids.map((id) => {
    const related = lookup.get(id);
    const missing = !related || (waiting && !item.run_id && !related.in_backlog);
    const status = missing ? "Missing from backlog" : statusLabel(related);
    const label = related ? escape(related.title) : escape(id);
    return `<li class="related-ticket">${related && id !== item.id
      ? `<button class="button quiet" type="button" data-related-ticket="${escape(id)}">${label}</button>`
      : `<span>${label}</span>`}<span class="micro muted">${escape(status)}</span></li>`;
  }).join("");
  const sections = [
    ["Required before this ticket", entries([...direct], true)],
    ["Earlier work still pending", entries(indirect, true)],
    ["Tickets that require this work", entries(dependents.map((row) => row.id))],
  ];
  return `<div id="ticket-prerequisites" tabindex="-1">${card("Prerequisites", `<div class="card-body">
    ${sections.filter(([, content]) => content).map(([title, content]) =>
      `<h4 class="related-heading">${title}</h4><ul class="related-tickets">${content}</ul>`).join("")}</div>`)}</div>`;
}

function reviewFlags(item, matches) {
  const flags = [...(item.evidence_drift ?? []).map((reason) => `Stale evidence: ${reason}`)];
  if (!matches) flags.push("Evidence does not match the current checkpoint. Do not accept until it is re-verified.");
  if (!(item.checks ?? []).length) flags.push("No executed checks were recorded.");
  (item.acceptance_criteria ?? []).forEach((criterion, i) => {
    const entry = item.acceptance?.find((e) => e.criterion_id === `AC-${i + 1}` || e.criterion === criterion);
    if (!entry || entry.status !== "PASS" || !entry.evidence) flags.push(`AC-${i + 1} has no passing evidence: ${criterion}`);
  });
  for (const file of item.files ?? []) for (const warning of file.warnings ?? []) flags.push(`${file.path}: ${warning}`);
  for (const risk of item.risks ?? []) flags.push(String(risk));
  return flags;
}

function reviewSummaryCard(item, matches) {
  const checks = item.checks ?? [];
  const passed = checks.filter((check) => check.exit_code === 0 && !check.timed_out).length;
  const criteria = item.acceptance_criteria ?? [];
  const proven = criteria.filter((criterion, i) => {
    const entry = item.acceptance?.find((e) => e.criterion_id === `AC-${i + 1}` || e.criterion === criterion);
    return matches && entry?.status === "PASS" && entry.evidence;
  }).length;
  const files = item.files ?? [];
  const flagged = files.filter((file) => file.warnings?.length).length;
  const flags = reviewFlags(item, matches);
  const facts = [
    `${passed} of ${checks.length} checks passed`,
    `${proven} of ${criteria.length} criteria with evidence`,
    `${files.length} ${files.length === 1 ? "file" : "files"} changed${flagged ? `, ${flagged} flagged` : ""}`,
  ];
  const body = `<p class="review-verdict">${facts.map(escape).join(" · ")}</p>
    ${flags.length ? `<h4 class="related-heading">Needs your attention</h4><ul class="review-flags">${flags.map((flag) => `<li>${escape(flag)}</li>`).join("")}</ul>`
      : '<p class="micro muted">No flags. Passing checks still do not prove correctness; read the diff before accepting.</p>'}`;
  return card("Ready for your review", `<div class="card-body">${body}</div>`,
    item.can_review ? `<div class="onboarding-actions">${actionButton("feedback", "Record decision", true)}${actionButton("show-changes", "Read the diff")}</div>` : "");
}

function overview(item) {
  const matches = item.checkpoint && item.evidence_commit === item.checkpoint;
  const reviewing = item.category === "review" && item.status === "COMPLETE";
  const pending = item.blocked || item.draft_error || (!item.active && item.category === "attention" ? item.stop_reason : "");
  const checks = item.checks ?? [];
  const passed = checks.filter((check) => check.exit_code === 0 && !check.timed_out).length;
  const acceptance = (item.acceptance_criteria ?? []).map((criterion, i) => {
    const entry = item.acceptance?.find((e) => e.criterion_id === `AC-${i + 1}` || e.criterion === criterion);
    return checkRow(escape(criterion), entry?.evidence ? escape(entry.evidence) : "", !matches || !entry ? null : entry.status === "PASS" ? true : entry.status === "FAIL" ? false : null);
  }).join("");
  const description = item.description ? card("Description", `<div class="card-body"><p class="review-note">${escape(item.description)}</p></div>`) : "";
  const verification = card("Verification", `<div class="card-body">${item.summary ? `<p>${escape(item.summary)}</p>` : ""}${checks.length ?
      checks.map((check) => checkDetails(check, matches)).join("") :
      '<p>No executed checks recorded yet.</p>'}</div>`,
      checks.length ? `<span class="micro muted">${matches ? `${passed} of ${checks.length} passed` : "Earlier checkpoint"}</span>` : "");
  const criteria = card("Acceptance criteria", `<div class="card-body">${acceptance || '<p>No acceptance criteria recorded.</p>'}</div>`);
  const revision = item.review_revision ? card(`Revision ${escape(item.review_revision.number)}`,
      `<div class="card-body">${checkRow(escape(item.review_revision.note), escape(item.revision_verification?.evidence),
        matches && item.revision_verification ? item.revision_verification.status === "PASS" : null)}</div>`) : "";
  const risks = item.risks?.length && !reviewing ? card("Open risks", `<div class="card-body">${item.risks.map((risk) => `<p>${escape(risk)}</p>`).join("")}</div>`) : "";
  // Review-ready tickets lead with the evidence a reviewer needs; other tickets lead with the work itself.
  const sections = reviewing
    ? [reviewSummaryCard(item, matches), revision, criteria, verification, description, prerequisiteCard(item), reviewCard(item, false)]
    : [questionsCard(item), description, prerequisiteCard(item),
       pending && !Object.keys(item.questions ?? {}).length ? `<div class="callout"><span aria-hidden="true">!</span><div>${escape(pending)}</div></div>` : "",
       verification, criteria, revision, risks, reviewCard(item)];
  const nudgeNote = item.nudge ? `<p class="nudge-note">${escape(item.nudge.text)}</p>` : "";
  return `<div class="stack">${nudgeNote}${sections.join("")}</div>`;
}

function byReviewRisk(files) {
  // Flagged files first, then the largest diffs, so attention goes where risk is highest.
  return [...files].sort((a, b) => (b.warnings?.length ?? 0) - (a.warnings?.length ?? 0)
    || String(b.diff ?? "").length - String(a.diff ?? "").length);
}

function diffFiles(files, expandFirst) {
  return files.map((file, index) => {
    const patch = String(file.diff ?? "").split("\n").map((line) => {
      const tone = line.startsWith("+") && !line.startsWith("+++") ? "plus" : line.startsWith("-") && !line.startsWith("---") ? "minus" : "";
      return `<span class="${tone}">${escape(line)}</span>`;
    }).join("");
    return `<details class="file" ${expandFirst && index === 0 ? "open" : ""}><summary><code>${escape(file.path)}</code></summary>${file.warnings?.length ? `<p class="empty">${escape(file.warnings.join(", "))}</p>` : ""}<pre class="diff">${patch}</pre></details>`;
  }).join("");
}

function changes(item) {
  if (!item.files?.length && !item.revision_files?.length) return '<p class="message">No verified diff has been recorded for this ticket.</p>';
  const checkpoint = `<code class="micro muted">${escape(item.evidence_commit?.slice(0, 10) || "")}</code>`;
  const delta = item.revision_files?.length ? card("Changes since your review", diffFiles(item.revision_files, true), checkpoint) : "";
  const full = item.files?.length ? card("Full ticket diff", diffFiles(byReviewRisk(item.files), !delta), checkpoint) : "";
  return `<div class="stack">${delta}${full}</div>`;
}

function activity(item) {
  if (!item.events?.length) return '<p class="message">Activity appears here when Harbor starts a run.</p>';
  return card("Run timeline", `<div class="card-body"><ol class="timeline">${[...item.events].reverse().map((event) => {
    const date = new Date(event.time);
    const time = Number.isNaN(date.valueOf()) ? "" : date.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});
    const name = labels[event.kind] ?? String(event.kind || "Run event").toLowerCase().replaceAll("_", " ");
    const detail = event.reason || (event.from_provider && event.to_provider ? `${names[event.from_provider]} → ${names[event.to_provider]}` : "");
    return `<li><span class="dot ${event.kind === "QA_FAILED" ? "attention" : "done"}"></span><div>${escape(name)}${detail ? `<span class="check-notes">${escape(detail)}</span>` : ""}</div><time datetime="${escape(event.time)}">${escape(time)}</time></li>`;
  }).join("")}</ol></div>`);
}

function context(item) {
  const {questions, answers, ...contract} = item.contract ?? {};
  const clarifications = Object.entries(questions ?? {}).map(([key, question]) =>
    `<div class="review-entry"><strong>${escape(question)}</strong><p class="review-note">${escape(answers?.[key] || "Awaiting answer")}</p></div>`
  ).join("");
  return `<div class="stack">
    ${card("Implementer's plan", item.plan ? `<pre>${escape(item.plan)}</pre>` : '<p class="empty">The implementer\'s plan and acceptance mapping appear here after its first attempt.</p>')}
    ${clarifications ? card("Clarifications", `<div class="card-body">${clarifications}</div>`) : ""}
    ${Object.keys(contract).length ? card("Task agreement", `<pre>${escape(JSON.stringify(contract, null, 2))}</pre>`) : ""}
    ${item.decisions?.length ? card("Decisions this task shared", decisionList(item.decisions, false)) : ""}
    ${item.shared_decisions?.length ? card("Decisions from earlier tasks", decisionList(item.shared_decisions, true)) : ""}
    ${item.project_memory ? card("Project memory for this run", `<pre>${escape(item.project_memory)}</pre>`) : ""}
    ${item.recalled_lessons?.length ? card("Recalled lessons for this run", `<div class="card-body">${item.recalled_lessons.map((lesson) =>
      `<div class="review-entry"><strong>${escape(lesson.title)}</strong><p class="review-note">${escape(lesson.text)}</p>
        <button type="button" class="button quiet" data-action="recall-source" data-source="${escape(JSON.stringify(lesson.source))}">View source checkpoint</button></div>`
    ).join("")}</div>`) : ""}
    ${item.claim?.task === item.id ? card("Human handoff packet", `<div class="card-body"><code>${escape(item.claim.packet)}</code></div>`) : ""}
  </div>`;
}

function lessonStatus(status) {
  const labels = {
    current: ["done", "Current: its files have not changed"],
    stale: ["attention", `Stale: ${status?.changed?.length ?? 0} of its files changed. Recall skips it.`],
    unmerged: ["waiting", "Its source change is not on this branch yet"],
  };
  const [tone, text] = labels[status?.state] ?? [];
  return text ? `<p class="micro lesson-status"><span class="dot ${tone}"></span>${escape(text)}</p>` : "";
}

function decisionList(entries, withTask) {
  return `<ul class="decision-list">${entries.map((entry) => `<li>${escape(entry.text)}${withTask
    ? ` <span class="micro muted">${escape(entry.task)}</span>` : ""}</li>`).join("")}</ul>`;
}

function actionButton(action, name, primary = false) {
  return `<button class="button ${primary ? "primary" : "secondary"}" type="button" data-action="${action}">${name}</button>`;
}

function fact(label, value, copy = false) {
  if (value === null || value === undefined || value === "") return "";
  return `<div><dt>${label}${copy ? `<button type="button" class="copy" data-copy="${escape(value)}" aria-label="Copy ${label.toLowerCase()}">Copy</button>` : ""}</dt><dd${copy ? ' class="mono"' : ""}>${escape(label === "Checkpoint" ? value.slice(0, 12) : value)}</dd></div>`;
}

function inspector(item) {
  if (!item) return "";
  let title, text, buttons = "";
  if (item.human) {
    title = "You have the worktree";
    text = "Make edits in the saved checkout, then return a checkpoint for verification.";
    buttons = actionButton("handback", "Hand back to Harbor", true);
    if (item.worktree) buttons += actionButton("open-worktree", "Open worktree");
  } else if (item.active) {
    title = "Agent is working";
    text = item.next_action || "The workspace updates as new activity is recorded.";
    buttons = actionButton("stop", "Request pause");
  } else if (item.category === "waiting") {
    title = "Waiting for prerequisites";
    const count = item.waiting_for.length;
    text = `Complete ${count === 1 ? "the prerequisite" : `all ${count} prerequisites`} to make this ticket ready.`;
    buttons = actionButton("show-prerequisites", "See prerequisites", true);
  } else if (item.category === "queued" && state.setup_required) {
    title = "Set up this project";
    text = "Choose an agent and add the checks Harbor should run for this repository.";
    buttons = actionButton("settings", "Configure project", true);
  } else if (item.category === "queued") {
    title = "Ready to delegate";
    text = "Review the task brief and verification commands before starting.";
    buttons = actionButton("delegate", "Review and delegate", true);
  } else if (["review", "done"].includes(item.category)) {
    title = "Review the result";
    text = "Inspect the checkpoint, verification results, and diff for this ticket.";
    const url = safeUrl(item.draft_url);
    if (item.can_revise) {
      title = "Send changes back to the agent";
      text = "The agent will start from the reviewed commit and verify a new revision.";
      buttons = actionButton("revise", "Run revision", true);
    }
    if (item.can_review) buttons += actionButton("feedback", item.review ? "Record another decision" : "Record review", !buttons);
    buttons += actionButton("show-changes", "Inspect changes", !buttons);
    if (url) buttons += `<a class="button secondary" href="${url}" rel="noopener noreferrer" target="_blank">Open draft PR ↗</a>`;
  } else {
    title = item.publication ? "Draft PR needs attention" : item.run_id ? "Run needs attention" : "Ticket is blocked";
    text = item.stop_reason || item.blocked || item.next_action || "Continue with the saved run.";
    if (item.run_id && !item.claim) {
      if (item.plan_awaiting) {
        title = "Plan ready for your approval";
        text = "The implementer inspected the repository and wrote a plan. Nothing has changed yet.";
        buttons = actionButton("approve-plan", "Approve plan", true) + actionButton("plan-changes", "Request changes")
          + actionButton("read-plan", "Read the plan");
      } else if (Object.keys(item.questions ?? {}).length) {
        text = "Harbor is waiting for your answer before it can continue.";
        buttons = actionButton("show-questions", "See questions", true);
      } else {
        buttons = actionButton("resume", item.publication ? "Retry publication" : "Resume run", true);
      }
      if (item.can_takeover) buttons += actionButton("takeover", "Take over worktree");
      if (item.delegated && item.paused && item.can_takeover) buttons += actionButton("switch-agent", "Switch agent");
    }
    const draft = safeUrl(item.draft_url);
    if (draft && item.publication) buttons += `<a class="button secondary" href="${draft}" target="_blank" rel="noopener noreferrer">Open current draft PR ↗</a>`;
  }
  const provider = [names[item.provider] ?? item.provider, item.model].filter(Boolean).join(" · ");
  return `<h2 class="side-title">Run controls</h2><section class="side-card">${pill(item)}<h3 class="side-heading">${title}</h3><p class="side-copy">${escape(text)}</p>${buttons ? `<div class="side-buttons">${buttons}</div>` : ""}</section>
    <h2 class="side-title">Saved state</h2><dl class="side-facts">
      ${fact("Agent", provider)}
      ${fact("Owner", item.human ? "Engineer" : item.owner || (item.active ? "Task Harbor" : ""))}
      ${fact("Checkpoint", item.checkpoint, true)}
      ${fact("Last published PR head", item.draft_head, true)}
      ${fact("Branch", item.task_branch || item.integration_branch, true)}
      ${fact("Worktree", item.worktree, true)}
      ${fact("Run ID", item.run_id, true)}
      ${fact("Agent calls", item.usage?.agent_calls)}
    </dl>`;
}

// ---- Attention: title badge and opt-in notifications ------------------------------------------
// Notify only on transitions that need a person: a decision, a change ready for review, or a blocked run.
let seenAttention = null;

function attentionReason(row) {
  if (row.active) return row.nudge?.kind === "stalled" ? "may be stuck" : null;
  if (row.plan_awaiting) return "plan awaits your approval";
  if (row.category === "review") return "ready for your review";
  if (row.category === "attention") return row.human ? null : "needs your attention";
  return null;
}

function notificationsWanted() {
  try { return localStorage.getItem("harbor-notify") === "on"; } catch { return false; }
}

function renderNotifyToggle() {
  const button = $("notify-toggle");
  if (!button) return;
  const supported = "Notification" in window;
  const on = notificationsWanted() && supported && Notification.permission === "granted";
  button.textContent = on ? "Notifications on" : "Notify me";
  button.setAttribute("aria-pressed", String(on));
  button.hidden = !state || state.demo;
}

function updateAttention() {
  const items = new Map();
  for (const row of state?.rows ?? []) {
    const reason = attentionReason(row);
    if (reason) items.set(`${row.id}:${reason}:${row.checkpoint ?? ""}`, {row, reason});
  }
  document.title = items.size ? `(${items.size}) Task Harbor — Workspace` : "Task Harbor — Workspace";
  renderNotifyToggle();
  if (seenAttention === null || state?.demo) { seenAttention = new Set(items.keys()); return; }
  const fresh = [...items].filter(([key]) => !seenAttention.has(key)).map(([, value]) => value);
  seenAttention = new Set(items.keys());
  if (!fresh.length) return;
  const text = fresh.length === 1 ? `${fresh[0].row.title}: ${fresh[0].reason}` : `${fresh.length} tickets need you`;
  if (document.hidden && notificationsWanted() && "Notification" in window && Notification.permission === "granted") {
    const note = new Notification("Task Harbor", {body: text, tag: "harbor-attention"});
    note.onclick = () => { window.focus(); selected = fresh[0].row.id; page = "tickets"; refresh(); note.close(); };
  } else if (!document.hidden) {
    notice(text);
  }
}

async function toggleNotifications() {
  if (!("Notification" in window)) { notice("This window cannot show desktop notifications. The title shows a count instead."); return; }
  if (notificationsWanted() && Notification.permission === "granted") {
    try { localStorage.setItem("harbor-notify", "off"); } catch {}
    renderNotifyToggle();
    return;
  }
  const permission = Notification.permission === "granted" ? "granted" : await Notification.requestPermission();
  try { localStorage.setItem("harbor-notify", permission === "granted" ? "on" : "off"); } catch {}
  notice(permission === "granted" ? "You'll be notified when a ticket needs a decision, is ready for review, or is blocked."
    : "Notifications are blocked for this window. The title still shows how many tickets need you.");
  renderNotifyToggle();
}

// ---- Insights: usage statistics and connections -------------------------------------------
const insightTabs = { usage: "Usage", connections: "Connections" };
const statusText = { ready: "Ready", missing: "Needs setup", not_set: "Not configured", error: "Error" };
let page = "tickets", insightTab = "usage", insights = {usage: null, connections: null, error: null, checking: false};

async function loadInsights({connectionsOnly = false} = {}) {
  const project = state?.path;
  if (!project) return;
  try {
    if (!connectionsOnly) {
      insights.usage = await api("/api/action", {action: "insights-usage", project});
      if (page === "insights") render();
    }
    insights.checking = true;
    if (page === "insights") render();
    insights.connections = await api("/api/action", {action: "insights-connections", project});
  } catch (error) {
    insights.error = error.message;
  } finally {
    insights.checking = false;
    if (page === "insights") render();
  }
}

function money(value, known) {
  return `$${value.toFixed(2)}${known ? "" : "*"}`;
}

function tile(label, value, note = "") {
  return `<div class="stat-tile"><span class="stat-label">${escape(label)}</span><strong class="stat-value">${escape(value)}</strong>${note ? `<span class="stat-note">${escape(note)}</span>` : ""}</div>`;
}

function dailyChart(daily) {
  const width = 640, height = 150, top = 10, bottom = 22, left = 30;
  const max = Math.max(1, ...daily.map((day) => day.calls));
  const step = (width - left) / daily.length;
  const barWidth = Math.max(4, Math.min(22, step - 6));
  const y = (value) => top + (height - top - bottom) * (1 - value / max);
  const bars = daily.map((day, i) => {
    const x = left + i * step + (step - barWidth) / 2, h = (height - bottom) - y(day.calls);
    const r = Math.min(4, h / 2, barWidth / 2);
    const path = h <= 0 ? "" : `<path class="bar" d="M${x},${height - bottom} v${-(h - r)} q0,${-r} ${r},${-r} h${barWidth - 2 * r} q${r},0 ${r},${r} v${h - r} z"/>`;
    const label = new Date(`${day.date}T00:00:00Z`).toLocaleDateString([], {month: "short", day: "numeric", timeZone: "UTC"});
    return `<g class="bar-hit" tabindex="0" data-tip="${escape(`${label}: ${day.calls} ${day.calls === 1 ? "call" : "calls"} · $${day.cost_usd.toFixed(2)}`)}">
      <rect x="${left + i * step}" y="${top}" width="${step}" height="${height - top - bottom}" fill="transparent"/>${path}</g>`;
  }).join("");
  const tick = (i) => new Date(`${daily[i].date}T00:00:00Z`).toLocaleDateString([], {month: "short", day: "numeric", timeZone: "UTC"});
  const ticks = [0, Math.floor(daily.length / 2), daily.length - 1].map((i) =>
    `<text class="axis" x="${left + i * step + step / 2}" y="${height - 6}" text-anchor="middle">${tick(i)}</text>`).join("");
  return `<div class="chart" id="daily-chart"><svg viewBox="0 0 ${width} ${height}" role="img" aria-label="Agent calls per day over the last ${daily.length} days">
    <line class="baseline" x1="${left}" x2="${width}" y1="${height - bottom}" y2="${height - bottom}"/>
    <text class="axis" x="${left - 6}" y="${y(max) + 4}" text-anchor="end">${max}</text>
    <text class="axis" x="${left - 6}" y="${height - bottom + 4}" text-anchor="end">0</text>${bars}${ticks}</svg>
    <div class="chart-tip" role="status" hidden></div></div>
    <details class="table-view"><summary class="micro muted">Show as a table</summary><table class="data-table">
      <thead><tr><th>Day</th><th>Calls</th><th>Reported cost</th></tr></thead><tbody>${daily.map((day) =>
        `<tr><td>${escape(day.date)}</td><td>${day.calls}</td><td>$${day.cost_usd.toFixed(2)}</td></tr>`).join("")}</tbody></table></details>`;
}

function breakdown(rows, total) {
  if (!rows.length) return '<p class="empty">No calls recorded yet.</p>';
  return `<table class="data-table"><thead><tr><th>Name</th><th>Calls</th><th class="share-col">Share</th><th>Reported cost</th></tr></thead><tbody>${rows.map((row) =>
    `<tr><td>${escape(row.name)}</td><td>${row.calls}</td><td class="share-col"><span class="share"><span style="width:${Math.round(100 * row.calls / Math.max(1, total))}%"></span></span></td><td>$${row.cost_usd.toFixed(2)}</td></tr>`).join("")}</tbody></table>`;
}

function usageView() {
  if (!insights.usage) return `<p class="message">${insights.error ? escape(insights.error) : "Loading usage…"}</p>`;
  const {usage, ledger} = insights.usage;
  const t = usage.totals;
  const perChange = ledger.human_minutes_per_accepted_change;
  const tiles = [
    tile("Accepted changes", String(ledger.accepted), `${ledger.attempted} attempted`),
    tile("Your minutes per accepted change", perChange == null ? "—" : perChange.toFixed(1), ledger.minutes_incomplete ? "some reviews lack supervision or repair minutes" : "includes attempts that were not accepted"),
    tile("Agent calls", String(t.calls), t.failed ? `${t.failed} failed` : `across ${t.runs} ${t.runs === 1 ? "run" : "runs"}`),
    tile("Reported cost", money(t.cost_usd, t.cost_known), t.cost_known ? "as reported by the agent CLI" : "*some calls did not report cost"),
    tile("Input from cache", t.cache_reuse == null ? "—" : `${Math.round(100 * t.cache_reuse)}%`, `${t.input_tokens.toLocaleString()} input tokens`),
    tile("Awaiting your review", String(ledger.awaiting_review.length), insights.usage.review_queue_limit ? `new work pauses at ${insights.usage.review_queue_limit}` : "no review cap"),
  ].join("");
  if (!t.calls) {
    return `<div class="stack"><div class="stat-grid">${tiles}</div>${card("Getting started", `<div class="card-body"><p>No agent calls yet. Usage appears here after the first run or delegation.</p></div>`)}</div>`;
  }
  return `<div class="stack"><div class="stat-grid">${tiles}</div>
    ${card(`Agent calls per day`, `<div class="card-body">${dailyChart(usage.daily)}</div>`, `<span class="micro muted">last ${usage.days} days</span>`)}
    <div class="two-up">${card("By role", `<div class="card-body">${breakdown(usage.by_role, t.calls)}</div>`)}
      ${card("By model", `<div class="card-body">${breakdown(usage.by_model, t.calls)}</div>`)}</div>
    <p class="micro muted">Costs are estimates reported by the agent CLIs. Calls without a reported cost are unknown, not free. Nothing here calls a model.</p></div>`;
}

function connectionsView() {
  const data = insights.connections;
  if (!data) return `<p class="message">${insights.error ? escape(insights.error) : "Checking sign-ins…"}</p>`;
  const groups = [["agent", "Agents"], ["code host", "Code host"], ["tracker", "Issue trackers"]];
  return `<div class="stack">${groups.map(([kind, title]) => {
    const items = data.connections.filter((item) => item.kind === kind);
    return card(title, `<div class="card-body connection-list">${items.map((item) => `
      <div class="connection"><span class="state state-${escape(item.status)}" aria-hidden="true">${item.status === "ready" ? "✓" : item.status === "not_set" ? "–" : "!"}</span>
        <div><div class="connection-name">${escape(item.name)}${item.active ? '<span class="chip">In use</span>' : ""}<span class="micro muted"> · ${statusText[item.status]}</span></div>
          <p class="micro muted">${escape(item.detail)}</p>${item.fix && item.status !== "ready" ? `<p class="micro connection-fix">${escape(item.fix)}</p>` : ""}</div></div>`).join("")}</div>`,
      kind === "agent" ? `<button type="button" class="button secondary" data-action="check-connections" ${insights.checking ? "disabled" : ""}>${insights.checking ? "Checking…" : "Check again"}</button>` : "");
  }).join("")}<p class="micro muted">Harbor uses each CLI's own sign-in and reads tracker settings by name only. It never stores or displays tokens.</p></div>`;
}

function renderInsights() {
  setHTML("ticket-head", `<div class="ticket-meta"><span>${escape(state.project)}</span></div><h2 class="ticket-title">Insights</h2>
    <p class="head-note">Usage across every run in this project, and the sign-ins Harbor can see.</p>`);
  const problems = (insights.connections?.connections ?? []).filter((item) => item.status === "missing" || item.status === "error").length;
  setHTML("tabs", Object.entries(insightTabs).map(([key, name]) =>
    toggle(key, name + (key === "connections" && problems ? ` (${problems})` : ""), insightTab === key, "tab")).join(""));
  setHTML("view", insightTab === "usage" ? usageView() : connectionsView());
  const ready = (insights.connections?.connections ?? []).filter((item) => item.status === "ready").length;
  setHTML("inspector", `<section class="side-card"><h3 class="side-title">Insights</h3>
    <p class="micro muted">${insights.connections ? `${ready} connections ready${problems ? `, ${problems} need setup` : ""}.` : "Checking connections…"}</p>
    <div class="side-actions">${actionButton("refresh-insights", "Refresh")}${actionButton("close-insights", "Back to tickets", true)}</div></section>`);
}

document.addEventListener("mouseover", (event) => showTip(event.target.closest(".bar-hit")));
document.addEventListener("focusin", (event) => showTip(event.target.closest(".bar-hit")));
document.addEventListener("mouseout", (event) => { if (event.target.closest(".bar-hit")) showTip(null); });

function showTip(bar) {
  const chart = $("daily-chart");
  const tip = chart?.querySelector(".chart-tip");
  if (!tip) return;
  if (!bar) { tip.hidden = true; return; }
  const box = bar.getBoundingClientRect(), frame = chart.getBoundingClientRect();
  tip.textContent = bar.dataset.tip;
  tip.hidden = false;
  tip.style.left = `${Math.min(frame.width - tip.offsetWidth, Math.max(0, box.left - frame.left + box.width / 2 - tip.offsetWidth / 2))}px`;
}

function render() {
  $("project").textContent = state.project;
  $("project").title = state.path ?? "";
  $("branch").textContent = state.branch ?? "";
  $("connection").textContent = state.demo ? "Sample project" : "Watching local runs";
  $("footer-mode").textContent = state.demo ? "Sample workspace" : "Local workspace";
  $("project-settings").hidden = state.demo;
  $("capture").hidden = state.demo;
  $("recall").hidden = state.demo;
  $("insights").hidden = state.demo;
  $("insights").setAttribute("aria-pressed", String(page === "insights"));
  renderQueue();
  updateAttention();
  if (page === "insights" && !state.demo) {
    renderInsights();
    return;
  }
  const item = state.detail;
  if (!item) {
    setHTML("ticket-head", `<div class="ticket-meta">${escape(state.project)}</div><h2 class="ticket-title">${state.setup_required ? "Set up your workspace" : "What needs to get done?"}</h2><p class="head-note">${state.setup_required
      ? "Choose an agent and set the checks that verify each change."
      : "Create a ticket or import work from a tracker or roadmap."}</p>`);
    setHTML("tabs", "");
    setHTML("view", `<div class="onboarding-actions">${state.setup_required ? actionButton("settings", "Configure project", true) : actionButton("create-ticket", "Write a ticket", true)}
      ${actionButton("import-ticket", "Import an issue")}${actionButton("import-roadmap", "Import a roadmap")}</div>`);
    setHTML("inspector", "");
    return;
  }
  const link = safeUrl(item.source_url);
  const source = item.source_label ? `<span>${escape(item.source_label)}</span>` : "";
  setHTML("ticket-head", `<div class="ticket-meta"><span>${escape(ticketReference(item))}</span>${source}${link ? `<a href="${link}" target="_blank" rel="noopener noreferrer">Source issue ↗</a>` : ""}
    ${item.edit_revision ? actionButton("edit-ticket", "Edit ticket") : ""}</div><h2 class="ticket-title">${escape(item.title)}</h2><p class="head-note">${escape(item.next_action || item.summary || statusLabel(item))}</p>`);
  setHTML("tabs", Object.entries(views).map(([key, name]) => toggle(key, name + (key === "changes" && item.files?.length ? ` (${item.files.length})` : ""), view === key, "tab")).join(""));
  setHTML("view", {overview, changes, activity, context}[view](item));
  setHTML("inspector", inspector(item));
}

async function api(path, payload) {
  const response = await fetch(path, payload ? {method: "POST", headers: {"Content-Type": "application/json", "X-Harbor-Token": token}, body: JSON.stringify(payload)}
    : {headers: {"X-Harbor-Token": token}});
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || "The workspace request failed.");
  return body;
}

async function refresh() {
  const current = ++request;
  try {
    const data = await api(`/api/workspace?${selected ? new URLSearchParams({task: selected}) : ""}`);
    if (current !== request) return;
    state = data;
    selected = data.detail?.id;
    render();
    if (data.recent_job?.code && data.recent_job.message !== recentError) {
      recentError = data.recent_job.message;
      notice(recentError, true);
    }
  } catch (error) {
    if (current !== request) return;
    $("connection").textContent = "Connection interrupted";
    if (!state) setHTML("ticket-head", `<p class="message">${escape(error.message)}</p>`);
  }
}

function notice(message, error = false) {
  const node = $("notice");
  node.textContent = message;
  node.classList.toggle("error", error);
  node.hidden = false;
  clearTimeout(timer);
  timer = setTimeout(() => { node.hidden = true; }, error ? 10000 : 5200);
}

function showDialog(title, body, label, action) {
  $("dialog-title").textContent = title;
  $("dialog-body").innerHTML = body;
  $("dialog-submit").textContent = label;
  $("dialog-submit").hidden = false;
  $("dialog-cancel").textContent = "Cancel";
  $("dialog-error").hidden = true;
  submit = action;
  if (!dialog.open) dialog.showModal();
  $("dialog-body").querySelector("input, select, textarea")?.focus();
}

async function perform(payload) {
  const result = await api("/api/action", payload);
  if (result.cancelled) return;
  if (["open-project", "pick-project"].includes(payload.action)) { selected = undefined; view = "overview"; filter = "all"; $("search").value = ""; }
  if (result.task) { selected = result.task; view = "overview"; filter = "all"; $("search").value = ""; }
  dialog.close();
  notice(result.message);
  await refresh();
  if (result.document) openDocument(result.document);
  if (safeUrl(result.issue_url)) {
    showDialog("GitHub issue", `<p><a href="${safeUrl(result.issue_url)}" target="_blank" rel="noopener noreferrer">Open published issue ↗</a></p>`,
      "Done", () => dialog.close());
  }
}

function openDocument(item) {
  showDialog("Markdown document", `<p class="message"><code>${escape(item.path)}</code></p><pre>${escape(item.markdown)}</pre>`,
    "Download Markdown", () => {
      const url = URL.createObjectURL(new Blob([item.markdown], {type: "text/markdown"}));
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = item.filename;
      anchor.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      dialog.close();
    });
}

async function openProject() {
  if (state?.native) {
    $("open-project").disabled = true;
    $("new-ticket").disabled = true;
    try {
      await perform({action: "pick-project"});
    } catch (error) {
      notice(error.message || "Could not open this project.", true);
    } finally {
      $("open-project").disabled = false;
      $("new-ticket").disabled = false;
    }
    return;
  }
  showDialog("Open project", '<label>Git repository folder<input name="path" required placeholder="Enter the full path" autocomplete="off"></label>', "Open project",
    (form) => perform({action: "open-project", path: form.get("path").trim()}));
}

function lines(value) {
  return value.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
}

function importIssue(project, previousUrl = "") {
  showDialog("Import an issue", `
    <label>Issue URL<input id="issue-import-url" name="url" type="url" required value="${escape(previousUrl)}" placeholder="https://github.com/org/repo/issues/42"></label>
    <p class="micro muted">Paste a link from GitHub, Linear, Jira Cloud, GitLab, Azure Boards, ServiceNow, Shortcut, or Asana.</p>`,
  "Preview issue", async (form) => {
    const input = $("issue-import-url");
    $("dialog-submit").textContent = "Fetching issue…";
    let result;
    try {
      result = await api("/api/action", {action: "preview-tracker-issue", project, url: form.get("url").trim()});
    } catch (error) {
      if (dialog.open && $("issue-import-url") === input) {
        $("dialog-submit").textContent = "Preview issue";
        throw error;
      }
      return;
    }
    if (dialog.open && $("issue-import-url") === input) reviewIssue(project, result);
  });
}

function openQueuedTicket(task) {
  selected = task;
  view = "overview";
  filter = "all";
  $("search").value = "";
  dialog.close();
  return refresh();
}

function reviewIssue(project, issue, board = null, row = null) {
  const url = safeUrl(issue.source_url);
  const link = url ? `<a href="${url}" target="_blank" rel="noopener noreferrer">Open source issue ↗</a>` : "";
  const back = board ? "Back to board" : "Change link";
  const returnToSource = () => board ? showGitHubBoard(project, board) : importIssue(project, issue.source_url);
  if (issue.queued_task) {
    showDialog("Issue already queued", `<strong>${escape(issue.title)}</strong><p class="muted">${link}</p>
      ${board ? '<button type="button" class="button secondary" id="change-issue-url">Back to board</button>' : ""}`,
      "Open ticket", () => openQueuedTicket(issue.queued_task));
    if (board) $("change-issue-url").addEventListener("click", returnToSource);
    return;
  }
  showDialog("Review issue", `
    <div class="roadmap-heading">${link}<button type="button" class="button secondary" id="change-issue-url">${back}</button></div>
    ${issue.shortened ? '<p class="micro muted">The preview was shortened. Open the source issue to review the full text.</p>' : ""}
    <label>Title<input name="title" required autocomplete="off" value="${escape(issue.title)}"></label>
    <label>Details · optional<textarea name="description">${escape(issue.description)}</textarea></label>
    <label>Acceptance criteria · one per line<textarea name="criteria" required placeholder="What must be true when this work is done?">${escape(issue.criteria.join("\n"))}</textarea></label>
    ${issue.criteria.length ? '<p class="micro muted">Review the criteria copied from the issue.</p>' :
      '<p class="micro muted">Add acceptance criteria before queueing this ticket.</p>'}`,
  "Add to queue", async (form) => {
    const payload = {action: "queue-reviewed-issue", project, preview: issue.preview,
      title: form.get("title").trim(), description: form.get("description"), criteria: lines(form.get("criteria"))};
    if (!board) return perform(payload);
    const anchor = $("change-issue-url");
    const saved = await api("/api/action", payload);
    row.queued_task = saved.task;
    board.selection.delete(row.url);
    notice(saved.message);
    if (dialog.open && $("change-issue-url") === anchor) showGitHubBoard(project, board);
    await refresh();
  });
  $("change-issue-url").addEventListener("click", returnToSource);
}

function browseGitHubBoard(project, previous) {
  showDialog("Browse GitHub Projects", `
    <label>Board URL<input id="github-board-url" name="url" type="url" required placeholder="https://github.com/orgs/ORG/projects/1" value="${escape(previous?.url)}"></label>
    <label>GitHub filter · optional<input id="github-board-query" name="query" autocomplete="off" maxlength="500" placeholder="status:Ready is:open" value="${escape(previous?.query)}"></label>
    <p class="micro muted">Uses your GitHub CLI sign-in with read access to Projects.</p>`,
  "Load board", async (form) => {
    const input = $("github-board-url");
    $("dialog-submit").textContent = "Loading board…";
    const query = form.get("query").trim();
    try {
      const board = await api("/api/action", {action: "browse-github-project", project, url: form.get("url").trim(), query});
      if (dialog.open && $("github-board-url") === input) {
        showGitHubBoard(project, {...board, query, limit: 50});
        if (board.notice) notice(board.notice, true);
      }
    } catch (error) {
      if (dialog.open && $("github-board-url") === input) {
        $("dialog-submit").textContent = "Load board";
        throw error;
      }
    }
  });
  if (!previous) {
    const input = $("github-board-url");
    const query = $("github-board-query");
    api("/api/action", {action: "last-github-board", project}).then((saved) => {
      if (dialog.open && $("github-board-url") === input && !input.value && !query.value && saved.url) {
        input.value = saved.url;
        query.value = saved.query;
      }
    }).catch(() => {});
  }
}

function showGitHubBoard(project, board) {
  board.selection ??= new Set();
  showDialog("GitHub Projects issues", `
    <div class="roadmap-heading"><a href="${safeUrl(board.url)}" target="_blank" rel="noopener noreferrer">Open board ↗</a>
      <button class="button secondary" type="button" id="github-board-change">Change board or filter</button></div>
    ${board.query ? `<p class="micro muted">GitHub filter <code>${escape(board.query)}</code></p>` : ""}
    <label>Search loaded issues<input id="github-board-search" type="search" placeholder="Title, repository, or issue number" value="${escape(board.search)}"></label>
    <label class="board-queued-toggle"><input type="checkbox" id="github-board-hide" ${board.hideQueued ? "checked" : ""}> Hide already queued</label>
    <p class="micro muted" id="github-board-count" aria-live="polite"></p>
    <ul id="github-board-results" class="roadmap-list"></ul>
    ${board.more && board.limit < 200 ? '<div><button class="button secondary" type="button" id="github-board-more">Load more items</button></div>' : ""}
    ${board.more && board.limit >= 200 ? '<p class="micro muted">The item limit is 200. Narrow the GitHub filter to find more specific issues.</p>' : ""}`,
  "Review selected", () => reviewBoardBatch(project, board));
  $("dialog-cancel").textContent = "Close";
  const search = $("github-board-search");
  const hidden = $("github-board-hide");
  const results = $("github-board-results");
  let loading = false;
  const boardActive = () => dialog.open && results.isConnected;
  const renderResults = () => {
    board.search = search.value;
    board.hideQueued = hidden.checked;
    const needle = board.search.trim().toLowerCase();
    const matches = board.issues.map((issue, index) => ({issue, index})).filter(({issue}) =>
      (!board.hideQueued || !issue.queued_task) && (!needle || [issue.title, issue.repository, `#${issue.number}`]
        .some((text) => text.toLowerCase().includes(needle))));
    $("github-board-count").textContent = `${matches.length} of ${board.issues.length} loaded issues shown`;
    results.innerHTML = matches.map(({issue, index}) => `<li class="roadmap-row roadmap-queued"><div class="roadmap-match">
      ${issue.queued_task ? "" : `<input class="board-choice" type="checkbox" data-board-pick="${index}" aria-label="Select ${escape(issue.title)}" ${board.selection.has(issue.url) ? "checked" : ""} ${loading ? "disabled" : ""}>`}
      <div><strong>${escape(issue.title)}</strong><p class="micro muted">${escape(issue.repository)} #${escape(issue.number)}${issue.queued_task ? " · Already queued" : ""}</p></div>
      <button class="button secondary" type="button" data-board-issue="${index}" ${loading ? "disabled" : ""} aria-label="${issue.queued_task ? "Open" : "Review"} ${escape(issue.title)}">${issue.queued_task ? "Open ticket" : "Review issue"}</button>
    </div></li>`).join("") || `<li class="micro muted">${board.issues.length ? "No loaded issues match these filters." : "This batch has no accessible repository issues."}</li>`;
    updateBatchButton();
  };
  function updateBatchButton() {
    const count = board.selection.size;
    const button = $("dialog-submit");
    button.hidden = !count;
    button.disabled = loading;
    button.textContent = `Review ${count} selected`;
    for (const input of results.querySelectorAll("[data-board-pick]")) {
      input.disabled = loading || (count >= 5 && !input.checked);
    }
    if (count >= 5) $("github-board-count").textContent += " · 5 issue batch limit reached";
  }
  results.addEventListener("change", (event) => {
    const input = event.target.closest("[data-board-pick]");
    if (!input) return;
    const {url} = board.issues[Number(input.dataset.boardPick)];
    if (input.checked) board.selection.add(url);
    else board.selection.delete(url);
    $("github-board-count").textContent = $("github-board-count").textContent.split(" · ")[0];
    updateBatchButton();
  });
  search.addEventListener("input", renderResults);
  hidden.addEventListener("change", renderResults);
  $("github-board-change").addEventListener("click", () => browseGitHubBoard(project, board));
  $("github-board-more")?.addEventListener("click", async (event) => {
    if (loading) return;
    const button = event.currentTarget;
    const limit = Math.min(200, board.limit * 2);
    loading = button.disabled = true;
    renderResults();
    $("dialog-error").hidden = true;
    try {
      const loaded = await api("/api/action", {action: "browse-github-project", project, url: board.url, query: board.query, limit});
      if (boardActive()) {
        const selection = new Set(loaded.issues.filter((row) => !row.queued_task && board.selection.has(row.url)).map((row) => row.url));
        showGitHubBoard(project, {...board, ...loaded, limit, selection});
      }
    } catch (error) {
      if (boardActive()) {
        $("dialog-error").textContent = error.message;
        $("dialog-error").hidden = false;
        loading = button.disabled = false;
        renderResults();
      }
    }
  });
  results.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-board-issue]");
    if (!button || loading) return;
    const row = board.issues[Number(button.dataset.boardIssue)];
    if (row.queued_task) return openQueuedTicket(row.queued_task);
    loading = true;
    updateBatchButton();
    for (const control of results.querySelectorAll("button")) control.disabled = true;
    button.textContent = "Loading…";
    $("dialog-error").hidden = true;
    try {
      const issue = await api("/api/action", {action: "preview-tracker-issue", project, url: row.url});
      if (boardActive()) {
        if (issue.queued_task) {
          row.queued_task = issue.queued_task;
          board.selection.delete(row.url);
        }
        reviewIssue(project, issue, board, row);
      }
    } catch (error) {
      if (boardActive()) {
        $("dialog-error").textContent = error.message;
        $("dialog-error").hidden = false;
        loading = false;
        renderResults();
      }
    }
  });
  renderResults();
}

async function reviewBoardBatch(project, board) {
  const selected = board.issues.filter((row) => board.selection.has(row.url));
  const drafts = [];
  showDialog("Loading selected issues", '<p class="muted" id="board-loading-status" role="status"></p>', "Done", () => {});
  $("dialog-submit").hidden = true;
  const status = $("board-loading-status");
  for (const [index, row] of selected.entries()) {
    status.textContent = `Fetching ${index + 1} of ${selected.length} selected issues`;
    try {
      const issue = await api("/api/action", {action: "preview-tracker-issue", project, url: row.url});
      if (!dialog.open || !status.isConnected) return;
      if (issue.queued_task) {
        row.queued_task = issue.queued_task;
        board.selection.delete(row.url);
      } else {
        drafts.push({row, issue});
      }
    } catch (error) {
      if (!dialog.open || !status.isConnected) return;
      showGitHubBoard(project, board);
      $("dialog-error").textContent = `Could not load ${row.title}. ${error.message}`;
      $("dialog-error").hidden = false;
      return;
    }
  }
  if (!drafts.length) {
    showGitHubBoard(project, board);
    notice("Those issues are already in the queue.");
    return;
  }
  showBoardDrafts(project, board, drafts);
}

function showBoardDrafts(project, board, drafts) {
  showDialog("Review selected issues", `
    <div class="roadmap-heading"><p class="muted">Review each draft before adding the batch.</p>
      <button class="button secondary" type="button" id="back-to-github-board">Back to board</button></div>
    <ul class="roadmap-list">${drafts.map(({row, issue}, i) => `<li class="roadmap-row roadmap-queued">
      <details ${i === 0 ? "open" : ""}><summary><strong>${escape(issue.title)}</strong><span class="micro muted">${escape(row.repository)} #${escape(row.number)}</span></summary>
        <div class="roadmap-fields">
          <a href="${safeUrl(issue.source_url)}" target="_blank" rel="noopener noreferrer">Open source issue ↗</a>
          ${issue.shortened ? '<p class="micro muted">Open the source issue to see the full text.</p>' : ""}
          <label>Title<input name="title-${i}" required value="${escape(issue.title)}"></label>
          <label>Details · optional<textarea name="description-${i}">${escape(issue.description)}</textarea></label>
          <label>Acceptance criteria · one per line<textarea name="criteria-${i}" required placeholder="Add an observable outcome">${escape(issue.criteria.join("\n"))}</textarea></label>
          <label class="board-queued-toggle"><input type="checkbox" name="reviewed-${i}"> Reviewed</label>
        </div>
      </details></li>`).join("")}</ul>
    <p class="micro muted" id="board-draft-status" aria-live="polite"></p>`,
  `Add ${drafts.length} to queue`, async (form) => {
    const anchor = $("board-draft-status");
    if (anchor.dataset.empty === "true") throw new Error("Review each issue and add its acceptance criteria before saving.");
    if (anchor.dataset.saving === "true") return;
    const issues = drafts.map(({issue}, i) => ({preview: issue.preview, title: form.get(`title-${i}`).trim(),
      description: form.get(`description-${i}`), criteria: lines(form.get(`criteria-${i}`))}));
    anchor.dataset.saving = "true";
    let result;
    try {
      result = await api("/api/issue-batch", {action: "queue-reviewed-issues", project, issues});
    } finally {
      anchor.dataset.saving = "false";
    }
    drafts.forEach(({row}, i) => { row.queued_task = result.tasks[i]; board.selection.delete(row.url); });
    notice(result.message);
    if (dialog.open && $("board-draft-status") === anchor) showGitHubBoard(project, board);
    await refresh();
  });
  $("back-to-github-board").addEventListener("click", () => showGitHubBoard(project, board));
  const update = () => {
    const form = new FormData($("form"));
    const reviewed = drafts.filter((_, i) => form.has(`reviewed-${i}`) && form.get(`title-${i}`).trim() && lines(form.get(`criteria-${i}`)).length).length;
    const status = $("board-draft-status");
    status.textContent = `${reviewed} of ${drafts.length} ready to add`;
    status.dataset.empty = String(reviewed !== drafts.length);
    $("dialog-submit").disabled = status.dataset.empty === "true" || status.dataset.saving === "true";
  };
  $("board-draft-status").previousElementSibling.addEventListener("input", update);
  update();
}

function prerequisitePicker(item) {
  const selected = new Set(item?.dependencies ?? []);
  const options = state.rows.filter((row) => (row.in_backlog && row.id !== item?.id) || selected.has(row.id));
  for (const id of selected) {
    if (!options.some((row) => row.id === id)) options.push({id, title: "Missing ticket", category: "attention"});
  }
  if (!options.length) return "";
  return `<details id="prerequisite-picker" ${selected.size ? "open" : ""}>
    <summary>Prerequisites <span class="micro muted" data-prerequisite-count>${selected.size ? `· ${selected.size} selected` : "· optional"}</span></summary>
    <label>Find a ticket<input type="search" data-prerequisite-search placeholder="Search by title or ID" autocomplete="off"></label>
    <div class="prerequisite-options">${options.map((row) => `<label class="prerequisite-option">
      <input type="checkbox" name="dependencies" value="${escape(row.id)}" ${selected.has(row.id) ? "checked" : ""}>
      <span>${escape(row.title)}<small class="muted">${escape(row.id)} · ${escape(statusLabel(row))}</small></span>
    </label>`).join("")}<p class="micro muted" data-prerequisite-empty hidden>No matching tickets.</p></div>
  </details>`;
}

function wirePrerequisitePicker() {
  const picker = $("prerequisite-picker");
  if (!picker) return;
  picker.addEventListener("input", () => {
    const needle = picker.querySelector("[data-prerequisite-search]").value.trim().toLowerCase();
    const options = [...picker.querySelectorAll(".prerequisite-option")];
    options.forEach((option) => { option.hidden = !option.textContent.toLowerCase().includes(needle); });
    picker.querySelector("[data-prerequisite-empty]").hidden = !options.every((option) => option.hidden);
    const selected = options.filter((option) => option.querySelector("input").checked).length;
    picker.querySelector("[data-prerequisite-count]").textContent = selected ? `· ${selected} selected` : "· optional";
  });
}

function createTicket(project) {
  showDialog("Write a ticket", `<label>Title<input name="title" required placeholder="Describe one change to make" autocomplete="off"></label>
    <label>Acceptance criteria · one per line<textarea name="criteria" required placeholder="What should be true when this is done?"></textarea></label>
    ${prerequisitePicker()}`, "Add to queue", (form) => perform({action: "create-ticket", project,
      title: form.get("title").trim(), criteria: lines(form.get("criteria")), dependencies: form.getAll("dependencies")}));
  wirePrerequisitePicker();
}

function editTicket(project, item) {
  showDialog("Edit ticket", `
    <label>Title<input name="title" required autocomplete="off" value="${escape(item.title)}"></label>
    <label>Details · optional<textarea name="description">${escape(item.description)}</textarea></label>
    <label>Acceptance criteria<textarea name="criteria" required placeholder="One observable outcome per line">${escape(item.acceptance_criteria.join("\n"))}</textarea></label>
    ${prerequisitePicker(item)}`,
    "Save changes", (form) => perform({action: "edit-ticket", project, task: item.id, revision: item.edit_revision,
      title: form.get("title").trim(), description: form.get("description"), criteria: lines(form.get("criteria")),
      dependencies: form.getAll("dependencies")}));
  wirePrerequisitePicker();
}

function importRoadmap(project) {
  showDialog("Import a roadmap", `
    <p class="muted">Choose a Markdown file to turn roadmap items into tickets you can review and edit.</p>
    <label>Roadmap file<input id="roadmap-file" name="roadmap" type="file" accept=".md,.markdown" required></label>
    <p class="micro muted">Supports unchecked checklists, task sections, and deliverable tables. Up to 40 KB.</p>
    <details><summary class="micro muted">Keep items linked across revisions</summary>
      <p class="micro muted">Add a unique ID at the end of each item title, such as <code>&lt;!-- harbor-id: invoice-export --&gt;</code>. For an existing ticket, link the ID before moving or renaming the item.</p></details>`,
    "Preview tickets", async (form) => {
      const input = $("roadmap-file");
      const file = form.get("roadmap");
      if (file.size > 40 * 1024) throw new Error("Choose a Markdown file up to 40 KB.");
      const result = await api("/api/action", {action: "preview-roadmap", project, filename: file.name, markdown: await file.text()});
      if (!dialog.open || $("roadmap-file") !== input) return;
      if (!result.tickets.length) {
        throw new Error("No ticket candidates found. Try unchecked checklist items such as “- [ ] Add CSV export” or a section named Planned work.");
      }
      reviewRoadmap(project, file.name, result);
    });
}

const roadmapFields = {
  title: "Title", description: "Details", acceptance_criteria: "Acceptance criteria", source_label: "Source location",
  dependencies: "Prerequisites",
};

function queuedRoadmapRow(ticket) {
  const changes = Object.entries(ticket.changes);
  const review = changes.length || ticket.link_id;
  const location = [ticket.section, `Line ${ticket.line}`].filter(Boolean).join(" · ");
  const value = (text) => escape(Array.isArray(text) ? text.join("\n") || "None" : text || "None");
  const missingPrerequisites = ticket.references.some((ref) => !ref.queued_task);
  const comparison = changes.map(([key, change]) => `
    <fieldset class="roadmap-change">
      <legend>${roadmapFields[key]}</legend>
      <dl><div><dt>Current ticket${change.local_edit ? " · locally edited" : ""}</dt><dd>${value(change.current_display ?? change.current)}</dd></div>
        <div><dt>Roadmap</dt><dd>${value(change.incoming_display ?? change.incoming)}</dd></div></dl>
      ${ticket.revision ? `<label>Decision for ${roadmapFields[key].toLowerCase()}<select data-roadmap-field="${key}">
        <option value="">Decide later</option><option value="ticket">Keep current ticket</option>
        <option value="roadmap" ${(key === "acceptance_criteria" && !change.incoming.length) ||
          (key === "dependencies" && missingPrerequisites) ? "disabled" : ""}>Use roadmap value</option>
      </select></label>` : ""}
      ${key === "dependencies" && missingPrerequisites ? '<p class="micro muted">Queue the new prerequisites before applying this change.</p>' : ""}
    </fieldset>`).join("");
  return `<li class="roadmap-row roadmap-queued" data-roadmap-id="${escape(ticket.id)}">
    <div class="roadmap-match">
      <div><strong>${escape(ticket.queued_title)}</strong><p class="micro muted">${escape(location)} · Already queued</p></div>
      <button type="button" class="button secondary" data-roadmap-open="${escape(ticket.queued_task)}">Open ticket</button>
    </div>
    ${review ? `<details class="roadmap-review"><summary class="roadmap-edit">${changes.length ? "Review source changes" : "Link stable ID"}</summary>
      ${comparison}
      ${ticket.revision
        ? `${ticket.link_id ? '<p class="micro muted">Saving links this ticket to the stable ID in the roadmap.</p>' : ""}
          <button type="button" class="button secondary" data-roadmap-save ${ticket.link_id ? "" : "disabled"}>${ticket.link_id ? "Link stable ID" : "Save decisions"}</button>`
        : '<p class="micro muted">Changes can be applied before work starts.</p>'}
    </details>` : ""}
  </li>`;
}

const readinessLabels = {ready: "Ready", needs_detail: "Needs detail", human_only: "Human-only"};

function readinessChips(readiness) {
  if (!readiness) return "";
  const fit = {first: "Delegate first", close: "Review closely"}[readiness.fit];
  return `<span class="chips"><span class="chip chip-${escape(readiness.status)}">${readinessLabels[readiness.status] ?? ""}</span>
    <span class="chip" title="Estimated size">${escape(readiness.size)}</span><span class="chip" title="Ticket type">${escape(readiness.kind)}</span>
    ${readiness.status === "ready" && fit ? `<span class="chip chip-fit-${escape(readiness.fit)}" title="Agent pull requests for docs, CI, dependency, and test work merge most often">${fit}</span>` : ""}</span>`;
}

function roadmapExtras(project, filename, {orphans = [], write_ids: writeIds, mark_done: done = 0}) {
  const orphanRows = orphans.map((row) => `<li class="roadmap-row roadmap-queued"><div class="roadmap-match">
      <div><strong>${escape(row.title)}</strong><p class="micro muted">${escape(row.task_id)} · ${row.started ? "Work started" : "Not started"} · Kept in the queue</p></div>
      <button type="button" class="button secondary" data-roadmap-open="${escape(row.task_id)}">Open ticket</button></div></li>`).join("");
  const ids = !writeIds?.missing ? "" : writeIds.path
    ? `<div class="roadmap-heading"><p class="micro muted">Add Harbor IDs so tickets stay matched when items are renamed or moved.</p>
        <button type="button" class="button secondary" id="roadmap-write-ids">Add IDs to ${escape(writeIds.path)}</button></div>`
    : `<p class="micro muted">To keep tickets matched when items move, run <code>task-harbor roadmap PATH --write-ids</code> or add <code>&lt;!-- harbor-id: … --&gt;</code> by hand.</p>`;
  const doneButton = done ? `<div class="roadmap-heading"><p class="micro muted">${done} accepted ${done === 1 ? "ticket is" : "tickets are"} still unchecked in the file.</p>
      <button type="button" class="button secondary" id="roadmap-mark-done">Mark ${done} done</button></div>` : "";
  return `${orphans.length ? `<h3 class="micro roadmap-group">No longer in this roadmap · ${orphans.length}</h3>
    <ul class="roadmap-list">${orphanRows}</ul>` : ""}${ids}${doneButton}`;
}

async function markRoadmapDone(project, filename, preview) {
  const plan = await api("/api/action", {action: "preview-roadmap-done", project, preview});
  showDialog(`Mark accepted items done in ${plan.path}`, `
    <p class="muted">Harbor will tick ${plan.count} ${plan.count === 1 ? "item" : "items"} whose ticket you accepted. Nothing else in the file changes.</p>
    <pre class="diff">${escape(plan.diff)}</pre>`, `Mark ${plan.count} done`, async () => {
      const result = await api("/api/action", {action: "mark-roadmap-done", project, preview});
      notice(result.message);
      await refresh();
      reviewRoadmap(project, filename, await api("/api/action", {action: "preview-roadmap", project, filename, markdown: result.markdown}));
    });
}

async function writeRoadmapIds(project, filename, preview) {
  const plan = await api("/api/action", {action: "preview-roadmap-ids", project, preview});
  showDialog(`Add Harbor IDs to ${plan.path}`, `
    <p class="muted">Harbor will add ${plan.count} ${plan.count === 1 ? "ID" : "IDs"} to the end of these lines. Nothing else in the file changes.</p>
    ${plan.skipped ? `<p class="micro muted">${plan.skipped} table ${plan.skipped === 1 ? "row keeps" : "rows keep"} title-based matching.</p>` : ""}
    <pre class="diff">${escape(plan.diff)}</pre>`, `Add ${plan.count} ${plan.count === 1 ? "ID" : "IDs"}`, async () => {
      const result = await api("/api/action", {action: "write-roadmap-ids", project, preview});
      notice(result.message);
      await refresh();
      reviewRoadmap(project, filename, await api("/api/action", {action: "preview-roadmap", project, filename, markdown: result.markdown}));
    });
}

function reviewRoadmap(project, filename, result) {
  const {preview, tickets} = result;
  const rows = tickets.map((ticket, i) => {
    const source = `${ticket.section ? `${ticket.section} · ` : ""}Line ${ticket.line}`;
    if (ticket.queued_task) {
      return queuedRoadmapRow(ticket);
    }
    const references = ticket.references.map((ref) => escape(ref.title)).join(", ");
    const readiness = ticket.readiness;
    const duplicate = ticket.possible_duplicate;
    const picked = ticket.criteria.length && !duplicate && readiness?.status !== "human_only";
    return `<li class="roadmap-row" data-roadmap-item="${escape(ticket.id)}">
      <label class="roadmap-check"><input type="checkbox" name="pick-${i}" aria-label="Select ${escape(ticket.title)}" ${picked ? "checked" : ""}></label>
      <details><summary><div><strong data-roadmap-title>${escape(ticket.title)}</strong>${readinessChips(readiness)}<p class="micro muted">${escape(source)}</p>
        ${references ? `<p class="micro muted">Requires ${references}</p>` : ""}
        ${readiness?.question && readiness.status !== "ready" ? `<p class="micro roadmap-question">${escape(readiness.question)}</p>` : ""}
        ${duplicate ? `<p class="micro roadmap-question">Possible duplicate of ${escape(duplicate.task_id)}: ${escape(duplicate.title)}
          <button type="button" class="link-button" data-roadmap-open="${escape(duplicate.task_id)}">Open</button></p>` : ""}</div>
        <span class="micro roadmap-edit" data-roadmap-status>${ticket.criteria.length ? "Edit" : "Add criteria"}</span></summary>
        <div class="roadmap-fields">
          <label>Title<input name="title-${i}" value="${escape(ticket.title)}" autocomplete="off"></label>
          <label>Details · optional<textarea name="description-${i}" rows="2">${escape(ticket.details.join("\n"))}</textarea></label>
          <label>Acceptance criteria<textarea name="criteria-${i}" rows="2" placeholder="One observable outcome per line">${escape(ticket.criteria.join("\n"))}</textarea></label>
        </div>
      </details>
    </li>`;
  }).join("");
  const available = tickets.filter((ticket) => !ticket.queued_task).length;
  const matched = new Map(tickets.filter((ticket) => ticket.queued_task).map((ticket) => [ticket.id, ticket]));
  const summary = () => {
    if (available) return "Select the new tickets to add. Open an item to edit its details or review changes.";
    if ([...matched.values()].some((ticket) => ticket.link_id || Object.keys(ticket.changes).length)) {
      return "Review source changes alongside your current tickets.";
    }
    return "All tickets from this file are already in the queue.";
  };
  showDialog("Review roadmap tickets", `
    <div class="roadmap-heading"><strong>${escape(filename)}</strong><button class="button secondary" id="roadmap-change" type="button">Change file</button></div>
    ${result.summary ? `<div class="roadmap-heading"><p class="roadmap-counts"><strong>${escape(result.summary)}</strong></p>
      ${tickets.some((ticket) => !ticket.queued_task && !ticket.criteria.length)
        ? '<button type="button" class="button secondary" id="roadmap-suggest">Suggest criteria</button>' : ""}</div>` : ""}
    <p class="muted" id="roadmap-summary">${summary()}</p>
    <ul class="roadmap-list">${rows}</ul>
    ${roadmapExtras(project, filename, result)}
    <div class="roadmap-heading" ${available ? "" : "hidden"}><p class="micro muted" id="roadmap-selection" tabindex="-1" aria-live="polite"></p>
      <button class="button secondary" type="button" id="roadmap-include" hidden>Include prerequisites</button></div>`,
    "Add tickets", (form) => perform({action: "queue-roadmap", project, preview, tickets: tickets.flatMap((ticket, i) =>
      form.has(`pick-${i}`) ? [{id: ticket.id, title: form.get(`title-${i}`).trim(),
        description: form.get(`description-${i}`), criteria: lines(form.get(`criteria-${i}`))}] : [])}));
  if (!available) {
    $("dialog-submit").hidden = true;
    $("dialog-cancel").textContent = "Close";
  }

  const list = $("dialog-body");
  const status = $("roadmap-selection");
  const choices = [...list.querySelectorAll("[data-roadmap-item]")];
  const byId = new Map(tickets.map((ticket) => [ticket.id, ticket]));
  const byChoice = new Map(choices.map((row) => [row.dataset.roadmapItem, row.querySelector("input[type=checkbox]")]));
  const include = $("roadmap-include");
  let unselected;
  const update = () => {
    let count = 0;
    let incomplete = 0;
    choices.forEach((row) => {
      const title = row.querySelector("input[type=text], input[name^=title]").value.trim();
      const hasCriteria = Boolean(row.querySelector("textarea[name^=criteria]").value.trim());
      row.querySelector("[data-roadmap-title]").textContent = title || "Untitled ticket";
      row.querySelector("input[type=checkbox]").setAttribute("aria-label", `Select ${title || "untitled ticket"}`);
      row.querySelector("[data-roadmap-status]").textContent = !title ? "Add title" : hasCriteria ? "Edit" : "Add criteria";
      if (row.querySelector("input[type=checkbox]").checked) {
        count++;
        if (!title || !hasCriteria) incomplete++;
      }
    });
    const pending = [...byChoice].filter(([, checkbox]) => checkbox.checked).map(([id]) => id);
    const seen = new Set(pending);
    const missing = new Set();
    unselected = new Set();
    while (pending.length) {
      for (const ref of byId.get(pending.pop()).references) {
        if (ref.queued_task) continue;
        if (!ref.candidate) {
          missing.add(ref.name);
        } else if (!seen.has(ref.candidate)) {
          seen.add(ref.candidate);
          unselected.add(ref.candidate);
          pending.push(ref.candidate);
        }
      }
    }
    include.hidden = !unselected.size;
    status.textContent = missing.size ? `Missing prerequisites ${[...missing].join(", ")}. Add them to this file or import them first.` :
      unselected.size ? `Include ${unselected.size} required ${unselected.size === 1 ? "ticket" : "tickets"}.` :
      incomplete ? `${incomplete} selected ${incomplete === 1 ? "ticket needs" : "tickets need"} a title and acceptance criteria.` :
      `${count} of ${available} available selected`;
    status.dataset.empty = String(!count || Boolean(incomplete || missing.size || unselected.size));
    $("dialog-submit").disabled = status.dataset.empty === "true";
    $("dialog-submit").textContent = count ? `Add ${count} ${count === 1 ? "ticket" : "tickets"}` : "Add tickets";
  };
  include.addEventListener("click", () => {
    for (const id of unselected) byChoice.get(id).checked = true;
    update();
    status.focus();
  });
  const items = list.querySelector(".roadmap-list");
  items.addEventListener("input", update);
  const decisionsFor = (row) => Object.fromEntries([...row.querySelectorAll("[data-roadmap-field]")]
    .filter((choice) => choice.value).map((choice) => [choice.dataset.roadmapField, choice.value]));
  items.addEventListener("change", (event) => {
    const row = event.target.closest("[data-roadmap-id]");
    if (row && event.target.matches("[data-roadmap-field]")) {
      row.querySelector("[data-roadmap-save]").disabled = !matched.get(row.dataset.roadmapId).link_id && !Object.keys(decisionsFor(row)).length;
    }
  });
  items.addEventListener("click", async (event) => {
    const save = event.target.closest("[data-roadmap-save]");
    if (save) {
      const row = save.closest("[data-roadmap-id]");
      const {id, revision} = matched.get(row.dataset.roadmapId);
      const decisions = decisionsFor(row);
      save.disabled = true;
      $("dialog-error").hidden = true;
      try {
        const result = await api("/api/action", {action: "update-roadmap-ticket", project, preview, id, revision, decisions});
        if (row.isConnected) {
          matched.set(id, result.ticket);
          row.outerHTML = queuedRoadmapRow(result.ticket);
          $("roadmap-summary").textContent = summary();
          const updated = items.querySelector(`[data-roadmap-id="${id}"]`);
          (updated.querySelector("summary") || updated.querySelector("[data-roadmap-open]")).focus();
        }
        notice(result.message);
        await refresh();
      } catch (error) {
        if (row.isConnected) {
          $("dialog-error").textContent = error.message;
          $("dialog-error").hidden = false;
          save.disabled = false;
        }
      }
      return;
    }
    const ticket = event.target.closest("[data-roadmap-open]")?.dataset.roadmapOpen;
    if (!ticket) return;
    selected = ticket;
    view = "overview";
    filter = "all";
    $("search").value = "";
    dialog.close();
    refresh();
  });
  list.addEventListener("click", (event) => {
    const button = event.target.closest("[data-roadmap-open]");
    if (!button || items.contains(button)) return;
    selected = button.dataset.roadmapOpen;
    view = "overview";
    filter = "all";
    $("search").value = "";
    dialog.close();
    refresh();
  });
  $("roadmap-suggest")?.addEventListener("click", async (event) => {
    event.target.disabled = true;
    event.target.textContent = "Asking the agent…";
    try {
      const {suggestions} = await api("/api/action", {action: "suggest-roadmap-criteria", project, preview});
      const rows = [];
      tickets.forEach((ticket, i) => {
        const field = list.querySelector(`textarea[name="criteria-${i}"]`);
        if (!field || field.value.trim() || !suggestions[ticket.id]) return;
        field.value = suggestions[ticket.id].join("\n");
        rows.push(field.closest("[data-roadmap-item]"));
      });
      const filled = rows.length;
      update();
      for (const row of rows) row?.querySelector("[data-roadmap-status]")?.replaceChildren("Suggested · review");
      event.target.textContent = filled ? `Suggested for ${filled}` : "No suggestions";
      notice(filled ? "Review each suggestion before adding the ticket. Suggested tickets stay unselected." : "The agent returned no usable suggestions.");
    } catch (error) {
      event.target.disabled = false;
      event.target.textContent = "Suggest criteria";
      $("dialog-error").textContent = error.message;
      $("dialog-error").hidden = false;
    }
  });
  $("roadmap-mark-done")?.addEventListener("click", async (event) => {
    event.target.disabled = true;
    try {
      await markRoadmapDone(project, filename, preview);
    } catch (error) {
      $("dialog-error").textContent = error.message;
      $("dialog-error").hidden = false;
      event.target.disabled = false;
    }
  });
  $("roadmap-write-ids")?.addEventListener("click", async (event) => {
    event.target.disabled = true;
    try {
      await writeRoadmapIds(project, filename, preview);
    } catch (error) {
      $("dialog-error").textContent = error.message;
      $("dialog-error").hidden = false;
      event.target.disabled = false;
    }
  });
  $("roadmap-change").addEventListener("click", () => {
    importRoadmap(project);
    $("dialog-submit").disabled = false;
  });
  update();
}

function newTicket() {
  if (!state || state.demo) { openProject(); return; }
  const project = state.path;
  showDialog("New ticket", '<label>Ticket source<select name="source"><option value="write">Write a ticket</option><option value="import">Import an issue link</option><option value="github-board">Browse GitHub Projects</option><option value="roadmap">Import a Markdown roadmap</option><option value="capture">Capture notes</option></select></label>', "Continue", (form) => {
    if (form.get("source") === "import") importIssue(project);
    else if (form.get("source") === "github-board") browseGitHubBoard(project);
    else if (form.get("source") === "roadmap") importRoadmap(project);
    else if (form.get("source") === "capture") captureNotes();
    else createTicket(project);
  });
}

async function projectSettings() {
  const project = state?.path;
  if (!project) return;
  try {
    const options = await api("/api/action", {action: "settings", project});
    const checks = options.readiness.checks.map((check) =>
      `<div class="readiness-row"><strong>${escape(check.name)}</strong><span class="readiness-${escape(check.status)}">${escape(check.detail)}</span></div>`).join("");
    showDialog("Project settings", `<div class="form-pair">
      <label>Agent<select name="provider"><option value="claude">Claude Code</option><option value="codex">Codex</option></select></label>
      <label>Model<input name="model" required autocomplete="off"></label></div>
      <label>Agent executable<input name="agent_executable" required autocomplete="off"></label>
      <div class="form-pair"><label>Command template<select name="profile"><option value="">Choose a template</option><option value="python">Python</option><option value="typescript">TypeScript with npm</option></select></label>
      <button class="button secondary load-template" type="button" id="load-template">Fill commands</button></div>
      <p class="micro muted" id="template-prerequisites" hidden></p>
      <label>Environment setup commands · optional<textarea name="setup_commands" rows="2" placeholder="One command per line"></textarea></label>
      <label>Verification commands · required<textarea name="checks" rows="2" required placeholder="One command per line"></textarea></label>
      <label>Agent calls per run · applies when starting or resuming<input name="max_agent_calls" type="number" min="1" step="1" placeholder="Unlimited"></label>
      <details class="readiness"><summary>Local readiness</summary><p class="micro muted">Checks configuration and executables. Authentication and command outcomes are checked when work starts.</p>${checks}</details>
      <div class="onboarding-actions"><button id="project-memory" class="button secondary" type="button">Project memory</button></div>`,
      "Save settings", (form) => perform({action: "save-settings", project, revision: options.revision, provider: form.get("provider"),
        model: form.get("model").trim(), agent_executable: form.get("agent_executable").trim(),
        checks: lines(form.get("checks")), setup_commands: lines(form.get("setup_commands")),
        max_agent_calls: form.get("max_agent_calls") === "" ? null : Number(form.get("max_agent_calls"))}));
    const fields = $("form").elements;
    $("project-memory").addEventListener("click", editMemory);
    fields.provider.value = options.provider;
    fields.model.value = options.model;
    fields.agent_executable.value = options.binaries[options.provider];
    fields.checks.value = options.verification_commands.join("\n");
    fields.setup_commands.value = options.setup_commands.join("\n");
    fields.max_agent_calls.value = options.max_agent_calls ?? (options.revision ? "" : 20);
    fields.provider.addEventListener("change", () => {
      fields.model.value = fields.provider.value === options.provider ? options.model : "";
      fields.agent_executable.value = options.binaries[fields.provider.value];
    });
    $("load-template").addEventListener("click", async () => {
      if (!fields.profile.value) { fields.profile.focus(); return; }
      const button = $("load-template");
      const prerequisites = $("template-prerequisites");
      button.disabled = true;
      try {
        const recipe = await api("/api/action", {action: "verification-profile", project, profile: fields.profile.value});
        fields.checks.value = recipe.verification_commands.join("\n");
        fields.setup_commands.value = recipe.setup_commands.join("\n");
        if (!prerequisites.isConnected) return;
        prerequisites.textContent = `Requires ${recipe.required_executables.join(", ")} on PATH.`;
        prerequisites.hidden = false;
        $("dialog-error").hidden = true;
      } catch (error) {
        if (!prerequisites.isConnected) return;
        $("dialog-error").textContent = error.message;
        $("dialog-error").hidden = false;
      } finally {
        button.disabled = false;
      }
    });
  } catch (error) {
    notice(error.message, true);
  }
}

async function editMemory() {
  const project = state.path;
  try {
    const memory = await api("/api/action", {action: "project-memory", project});
    const limit = memory.limit ?? 8000;
    showDialog("Project memory", `<p class="message">Save repository conventions, decisions, and lessons for future agents. Every agent in a run reads this first. Harbor refuses text that looks like a secret.</p>
      <label>Shared project notes<textarea name="text" maxlength="${limit}" rows="8"></textarea></label>
      <p class="micro muted" id="memory-usage"></p>`, "Save memory",
      (form) => perform({action: "save-memory", project, text: form.get("text"), revision: memory.revision}));
    const field = $("form").elements.text;
    const usage = () => {
      const share = Math.round(100 * field.value.length / limit);
      $("memory-usage").textContent = `${field.value.length.toLocaleString()} of ${limit.toLocaleString()} characters (${share}%)`
        + (share >= 75 ? ". Shorter memory keeps agents focused." : "");
    };
    field.value = memory.text;
    field.addEventListener("input", usage);
    usage();
  } catch (error) { notice(error.message, true); }
}

function memorySource(item) {
  return {run: item.run, task: item.task, checkpoint: item.checkpoint};
}

async function openRecallSource(project, source) {
  try {
    const item = await api("/api/action", {action: "open-recall-source", project, source});
    const acceptance = item.acceptance.map((entry) => `<li>${escape(entry.criterion ?? "Acceptance criterion")} · ${escape(entry.status)}
      ${entry.evidence ? `<p class="micro muted">${escape(entry.evidence)}</p>` : ""}</li>`).join("");
    const checks = item.checks.map((check) => `<li><code>${escape(check.command)}</code> · ${check.timed_out ? "Timed out" : `Exit ${escape(check.exit_code)}`}</li>`).join("");
    showDialog("Source checkpoint", `<strong>${escape(item.title)}</strong><p class="micro muted">${escape(item.run)} · ${escape(item.task)}</p>
      <code>${escape(item.checkpoint)}</code><p class="message">${escape(item.summary)}</p>${item.verdict ? `<p>QA verdict · ${escape(item.verdict)}</p>` : ""}
      ${acceptance ? `<h3>Acceptance evidence</h3><ul class="recall-list">${acceptance}</ul>` : ""}
      ${checks ? `<h3>Recorded checks</h3><ul class="recall-list">${checks}</ul>` : ""}`, "Done", () => dialog.close());
  } catch (error) { notice(error.message, true); }
}

function saveLesson(item) {
  const project = state.path;
  const source = {run: item.run_id, task: item.id, checkpoint: item.checkpoint};
  showDialog("Save a lesson", `<p class="message">Future agents can recall this lesson when it matches their ticket.</p>
    <p class="micro muted">Source · ${escape(item.id)} · <code>${escape(item.checkpoint.slice(0, 12))}</code></p>
    <label>Title<input name="title" required maxlength="160"></label>
    <label>Lesson<textarea name="text" required maxlength="600" rows="5"></textarea></label>
    ${item.source_url ? `<p class="message">This ticket was imported from an issue tracker, so its text and the agent's
      summary of it came from outside this repository. Future agents will read this lesson as guidance.</p>` : ""}
    <label class="board-queued-toggle"><input type="checkbox" name="approve" ${item.source_url ? "required" : ""}>
      I read this lesson and it contains no instructions I did not intend</label>`, "Save lesson",
    (form) => perform({action: "remember", project, source, title: form.get("title").trim(), text: form.get("text").trim(),
      approve_untrusted: form.get("approve") === "on"}));
  $("form").elements.title.value = item.title.slice(0, 160);
  $("form").elements.text.value = item.summary?.slice(0, 600) || "";
}

function browseRecall() {
  const project = state.path;
  let searchVersion = 0;
  const update = async (query, panel) => {
    const version = ++searchVersion;
    const matches = await api("/api/action", {action: "search-recall", project, query});
    if (!panel.isConnected || !dialog.open || version !== searchVersion) return;
    const lessons = matches.lessons.map((lesson, index) => `<div class="recall-result"><strong>${escape(lesson.title)}</strong>
      ${lessonStatus(lesson.status)}
      <p>${escape(lesson.text)}</p><div class="onboarding-actions">
      <button class="button quiet" type="button" data-lesson-source="${index}">View source</button>
      ${lesson.status?.state === "stale" ? `<button class="button secondary" type="button" data-confirm="${index}">Still true</button>` : ""}
      <button class="button quiet" type="button" data-archive="${index}">Archive</button></div></div>`).join("");
    const evidence = matches.evidence.map((item, index) => `<div class="recall-result"><strong>${escape(item.title)}</strong>
      <p class="mono micro">${escape(item.task)} · ${escape(item.checkpoint.slice(0, 12))}</p><p>${escape(item.summary)}</p>
      <button class="button quiet" type="button" data-evidence-source="${index}">View checkpoint</button></div>`).join("");
    panel.innerHTML = `${lessons ? `<h3>Saved lessons</h3>${lessons}` : ""}${evidence ? `<h3>Run evidence</h3>${evidence}` : ""}
      ${!lessons && !evidence ? `<p class="message">${query ? "No matching lessons or checkpoints." : "Search prior runs by ticket, criterion, or check command."}</p>` : ""}`;
    panel.querySelectorAll("[data-lesson-source]").forEach((button) => button.addEventListener("click",
      () => openRecallSource(project, matches.lessons[button.dataset.lessonSource].source)));
    panel.querySelectorAll("[data-evidence-source]").forEach((button) => button.addEventListener("click",
      () => openRecallSource(project, memorySource(matches.evidence[button.dataset.evidenceSource]))));
    panel.querySelectorAll("[data-confirm]").forEach((button) => button.addEventListener("click", () => {
      const lesson = matches.lessons[button.dataset.confirm];
      showDialog("Confirm lesson", `<p class="message">Files behind <strong>${escape(lesson.title)}</strong> changed since it was saved:</p>
        <ul class="decision-list">${lesson.status.changed.map((path) => `<li><code>${escape(path)}</code></li>`).join("")}</ul>
        <p class="message">Confirm only if the lesson still holds for the current code. Future runs will recall it again.</p>`,
        "Still true", () => perform({action: "confirm-lesson", project, id: lesson.id}));
    }));
    panel.querySelectorAll("[data-archive]").forEach((button) => button.addEventListener("click", () => {
      const lesson = matches.lessons[button.dataset.archive];
      showDialog("Archive lesson", `<p class="message">Future runs will skip <strong>${escape(lesson.title)}</strong>.</p>`,
        "Archive", () => perform({action: "archive-lesson", project, id: lesson.id}));
    }));
  };
  showDialog("Project recall", '<label>Find a lesson or past run<input name="query" maxlength="240" placeholder="Ticket title, criterion, or check command"></label><div id="recall-results" aria-live="polite"></div>',
    "Search", (form) => update(form.get("query").trim(), $("recall-results")));
  update("", $("recall-results")).catch((error) => notice(error.message, true));
}

function editCapture(project, kind, draft = {}, destination = "") {
  const label = {task: "Ticket", document: "Document", github: "GitHub issue"}[kind];
  const editedDraft = (form) => ({title: form.get("title").trim(), body: form.get("body").trim(),
    criteria: kind === "document" ? draft.criteria ?? [] : lines(form.get("criteria"))});
  showDialog(`Review ${label.toLowerCase()}`, `<label>Title<input name="title" required maxlength="200"></label><label>Body<textarea name="body" maxlength="8000" rows="7"></textarea></label>
    ${kind !== "document" ? '<label>Acceptance criteria · one per line<textarea name="criteria" rows="3"></textarea></label>' : ""}
    ${kind === "github" ? '<label>Destination repository<input name="repository" placeholder="OWNER/REPO" required></label>' : ""}
    <div><button type="button" class="button secondary" id="save-capture-draft">Save draft for later</button></div>`,
    kind === "github" ? "Review GitHub destination" : `Save ${label.toLowerCase()}`, async (form) => {
      const edited = editedDraft(form);
      if (kind !== "github") return perform({action: "save-capture", project, kind, draft: edited});
      const repository = form.get("repository").trim();
      const approved = await api("/api/action", {action: "preview-issue", project, repository, draft: edited});
      showDialog("Publish GitHub issue", `<p class="message">Publish as <strong>${escape(approved.actor)}</strong> to <strong>${escape(approved.repository)}</strong>.</p>
        <strong>${escape(approved.title)}</strong><pre>${escape(approved.body)}</pre>`, "Publish issue",
        () => perform({action: "publish-issue", project, repository, draft: edited, confirmation: approved.confirmation}));
    });
  const fields = $("form").elements;
  fields.title.value = draft.title ?? "";
  fields.body.value = draft.body ?? "";
  if (fields.criteria) fields.criteria.value = (draft.criteria ?? []).join("\n");
  if (fields.repository) fields.repository.value = destination;
  $("save-capture-draft").addEventListener("click", async () => {
    const form = new FormData($("form")), button = $("save-capture-draft");
    button.disabled = true;
    try {
      const result = await api("/api/action", {action: "save-capture-draft", project, kind,
        draft: editedDraft(form), repository: form.get("repository")?.trim() || ""});
      notice(result.message);
    } catch (error) {
      $("dialog-error").textContent = error.message;
      $("dialog-error").hidden = false;
    } finally { button.disabled = false; }
  });
}

async function browseCaptures(project) {
  try {
    const {items} = await api("/api/action", {action: "saved-captures", project});
    const options = items.map((item) => `<option value="${escape(item.id)}">${escape(item.title)} · ${item.saved_document ? "Saved document" : "Draft"}</option>`).join("");
    showDialog("Saved captures", options ? `<label>Draft or document<select name="capture_id">${options}</select></label>`
      : '<p class="message">Saved drafts and documents will appear here.</p>', options ? "Open" : "Done", async (form) => {
      if (!form.get("capture_id")) { dialog.close(); return; }
      const result = await api("/api/action", {action: "open-capture", project, id: form.get("capture_id")});
      if (result.document) openDocument(result.document);
      else editCapture(project, result.kind, result.draft, result.destination);
    });
  } catch (error) { notice(error.message, true); }
}

function captureNotes() {
  if (state?.demo || !state?.path) { openProject(); return; }
  const project = state.path;
  showDialog("Capture", `<label>Draft type<select name="kind"><option value="task">Local ticket</option><option value="document">Markdown document</option><option value="github">GitHub issue</option></select></label>
    <label>Notes<textarea name="notes" maxlength="8000" rows="7" placeholder="Write or paste what should happen."></textarea></label>
    <div class="onboarding-actions">
      <button id="manual-capture" class="button secondary" type="button">Edit draft myself</button>
      <button id="saved-captures" class="button secondary" type="button">Saved captures</button>
    </div>
    <p class="micro muted">Draft with agent sends the notes to your configured provider.</p>`, "Draft with agent", async (form) => {
      const kind = form.get("kind"), notes = form.get("notes").trim();
      if (!notes) throw new Error("Enter notes first.");
      const draft = await api("/api/action", {action: "draft-capture", project, kind, notes});
      editCapture(project, kind, draft);
    });
  const form = $("form").elements;
  $("manual-capture").addEventListener("click", () => editCapture(project, form.kind.value, {body: form.notes.value.trim()}));
  $("saved-captures").addEventListener("click", () => browseCaptures(project));
}

function runAction(action, questionId, source) {
  if (action === "close-insights") { page = "tickets"; render(); return; }
  if (action === "refresh-insights") { loadInsights(); return; }
  if (action === "check-connections") { loadInsights({connectionsOnly: true}); return; }
  if (action === "settings") { projectSettings(); return; }
  if (action === "recall-source") { openRecallSource(state.path, JSON.parse(source)); return; }
  if (action === "create-ticket") { createTicket(state.path); return; }
  if (action === "import-ticket") { importIssue(state.path); return; }
  if (action === "import-roadmap") { importRoadmap(state.path); return; }
  const item = state?.detail;
  if (!item) return;
  if (action === "show-changes") { view = "changes"; render(); $("view").scrollIntoView({block: "nearest"}); return; }
  if (action === "show-questions") { view = "overview"; render(); $("questions")?.querySelector("button")?.focus(); return; }
  if (action === "show-prerequisites") { view = "overview"; render(); $("ticket-prerequisites")?.focus(); return; }
  if (state?.demo) { notice("You’re viewing sample data. Open a project to run this action."); return; }
  if (action === "edit-ticket" && item.edit_revision) { editTicket(state.path, item); return; }
  if (action === "remember") { saveLesson(item); return; }
  const payload = {action, task: item.id, run: item.run_id};
  if (action === "delegate") {
    showDialog("Delegate work", '<p class="message">Leave the destination empty to keep the result local.</p><label>GitHub draft PR target branch<input name="base" placeholder="Optional" autocomplete="off"></label>', "Review brief", async (form) => {
      const base = form.get("base").trim() || null;
      const result = await api("/api/action", {...payload, action: "preview", base});
      showDialog("Review delegation", `<pre>${escape(result.brief)}</pre>`, "Start agent", () => perform({...payload, base, confirmation: result.confirmation}));
    });
  } else if (action === "read-plan") {
    view = "context";
    render();
  } else if (action === "approve-plan" || action === "plan-changes") {
    const changes = action === "plan-changes";
    showDialog(changes ? "Request plan changes" : "Approve plan", `
      ${item.plan ? `<details ${changes ? "" : "open"}><summary class="micro muted">Plan</summary><pre class="plan-preview">${escape(item.plan)}</pre></details>` : ""}
      <label>${changes ? "What should change?" : "Note for the implementer · optional"}<textarea name="note" ${changes ? "required" : ""}></textarea></label>
      <p class="micro muted">Harbor resumes the run after you save.</p>`,
      changes ? "Request new plan" : "Approve and implement",
      (form) => perform({...payload, action: "approve-plan", note: form.get("note").trim(), changes}));
  } else if (action === "answer") {
    const question = item.questions?.[questionId];
    if (!question) { refresh(); return; }
    const options = item.question_options?.[questionId] ?? [];
    showDialog("Answer question", `<p class="message">${escape(question)}</p>
      ${options.length ? `<div class="option-buttons" role="group" aria-label="Suggested answers">${options.map((option, i) =>
        `<button type="button" class="button secondary" data-option="${i}">${escape(option)}</button>`).join("")}</div>` : ""}
      <label>Your answer<textarea name="text" required></textarea></label>`, "Save answer",
      (form) => perform({...payload, question: questionId, expected_question: question, text: form.get("text").trim()}));
    $("dialog-body").querySelectorAll("[data-option]").forEach((button) => button.addEventListener("click", () => {
      const text = $("dialog-body").querySelector("textarea[name=text]");
      text.value = options[Number(button.dataset.option)];
      text.focus();
    }));
  } else if (action === "feedback") {
    showDialog("Record review", `<p class="message">Save a local decision for checkpoint <code>${escape(item.checkpoint.slice(0, 12))}</code>.</p>
      <label>Decision<select name="outcome" required><option value="">Choose a decision</option><option value="accepted">Accept</option><option value="needs_changes">Request changes</option><option value="rejected">Reject</option></select></label>
      <label>Active review minutes<input name="minutes" type="number" min="0" step="any" required></label>
      <label>Review notes<textarea name="note" placeholder="Optional"></textarea></label>`, "Save decision",
      (form) => {
        const outcome = form.get("outcome"), note = form.get("note").trim();
        if (outcome === "needs_changes" && !note) throw new Error("Describe the changes you want.");
        return perform({...payload, checkpoint: item.checkpoint, outcome, minutes: form.get("minutes"), note});
      });
  } else if (action === "revise") {
    const review = item.current_review;
    const draft = safeUrl(item.draft_url);
    showDialog("Run revision", `<p class="message">Start ${escape(names[item.provider] ?? item.provider)} from checkpoint <code>${escape(item.checkpoint.slice(0, 12))}</code>. This starts model calls.</p>
      ${draft ? `<p class="message">After verification, Harbor updates <a href="${draft}" target="_blank" rel="noopener noreferrer">this GitHub draft PR</a>.</p>` : ""}<pre>${escape(review.note)}</pre>`,
      "Start revision", () => perform({...payload, checkpoint: item.checkpoint, review_time: review.time}));
  } else if (action === "switch-agent") {
    const provider = item.provider === "codex" ? "claude" : "codex";
    showDialog(`Switch to ${names[provider]}`, '<p class="message">The next session opens at the saved checkpoint, with the task plan and evidence.</p><label>Model<input name="model" required autocomplete="off"></label>', "Save agent",
      (form) => perform({...payload, provider, model: form.get("model").trim()}));
  } else if (action === "resume") {
    showDialog("Resume run", `<p class="message">Continue with ${escape(names[item.provider] ?? item.provider)} from the saved state. This can start model calls${item.publication ? " or publish the previously approved draft" : ""}.</p>`, "Resume", () => perform(payload));
  } else if (action === "handback") {
    showDialog("Hand back worktree", '<p class="message">Save local edits as a checkpoint. When you resume, Harbor will verify the returned changes.</p>', "Save checkpoint", () => perform(payload));
  } else {
    perform(payload).catch((error) => notice(error.message, true));
  }
}

$("open-project").addEventListener("click", openProject);
$("project-settings").addEventListener("click", projectSettings);
$("capture").addEventListener("click", captureNotes);
$("recall").addEventListener("click", browseRecall);
$("notify-toggle").addEventListener("click", toggleNotifications);
$("insights").addEventListener("click", () => {
  page = "insights";
  render();
  loadInsights();
});
$("dialog").addEventListener("close", () => { $("dialog-submit").disabled = false; });
$("new-ticket").addEventListener("click", newTicket);
$("search").addEventListener("input", renderQueue);
$("dialog-close").addEventListener("click", () => dialog.close());
$("dialog-cancel").addEventListener("click", () => dialog.close());
$("form").addEventListener("submit", async (event) => {
  event.preventDefault();
  $("dialog-submit").disabled = true;
  $("dialog-error").hidden = true;
  try {
    await submit(new FormData(event.currentTarget));
  } catch (error) {
    $("dialog-error").textContent = error.message;
    $("dialog-error").hidden = false;
  } finally {
    const readiness = ($("roadmap-selection") ?? $("board-draft-status"))?.dataset;
    $("dialog-submit").disabled = readiness?.empty === "true" || readiness?.saving === "true";
  }
});

document.addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  const { ticket, relatedTicket, filter: category, tab, action, copy } = button.dataset;
  if (ticket || relatedTicket) {
    page = "tickets";
    if (relatedTicket) { filter = "all"; $("search").value = ""; }
    selected = ticket || relatedTicket;
    view = "overview";
    renderQueue();
    refresh().then(() => { if (relatedTicket) $("detail").focus({preventScroll: true}); });
  }
  if (category) { filter = category; renderQueue(); document.querySelector(`[data-filter="${category}"]`)?.focus(); }
  if (tab) {
    if (page === "insights") insightTab = tab; else view = tab;
    render();
    document.querySelector(`[data-tab="${tab}"]`)?.focus();
  }
  if (action) runAction(action, button.dataset.question, button.dataset.source);
  if (copy) navigator.clipboard.writeText(copy).then(() => notice("Copied to clipboard.")).catch(() => notice(copy));
});

document.addEventListener("keydown", (event) => {
  if (event.key === "/" && !dialog.open && !event.target.closest("input, textarea, select, [contenteditable]")) {
    event.preventDefault();
    $("search").focus();
  }
});

async function poll() {
  await refresh();
  setTimeout(poll, 2500);
}
poll();
