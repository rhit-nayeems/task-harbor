# UI/UX Patterns for Agentic Coding Harnesses and Agent Supervision (as of 2026-11-21)

Scope note: about 24 tool calls. Primary sources (vendor docs and blogs, arXiv) were preferred. Several products (Warp, Zed agent panel, Amp, Sculptor, Linear agent sessions UI internals, Cursor 2.x after the 2.0 launch) were not researched in depth; see Gaps.

## What screens and patterns recur (inbox/board, run timeline, diff and evidence review, plan approval, live terminal, parallel session lists, notifications, mobile check-ins)?

### Takeaway
The products have settled on one shape: a **session/thread list grouped by project and filterable by status**, one **isolated worktree per agent**, a **diff pane with inline comments that go back to the agent**, plus optional terminal and preview panes. Planning-first modes and board views (Vibe Kanban) sit on top of that. Mission-control dashboards that span surfaces, including mobile, are the cross-device form of the same idea.

### Cited Findings
- **Codex app (OpenAI, launched 2026-02-02; Windows 2026-03-04):** pitched as "a command center for agents". Threads are organized by project, with built-in worktrees so several agents can work on one repo "without conflicts". You review changes in the thread, comment on the diff and open the changes in your editor. Automations run on a schedule and deliver results to a **review queue** (for example issue triage and CI-failure summaries). By default agents may edit only their working folder or branch, and elevated actions such as network access need permission — [OpenAI](https://openai.com/index/introducing-the-codex-app/)
- Codex diff pane: inline comments for Codex to address, and you can stage or revert individual chunks or whole files — [OpenAI Codex features (via search summary; page now redirects)](https://developers.openai.com/codex/app/features). Codex docs also list "Plan mode", "Goal", "Notifications", "Scheduled tasks" and "Codex on mobile" as features — [learn.chatgpt.com features index](https://learn.chatgpt.com/docs/features)
- **Claude Code desktop redesign (2026-04-14):** built for "many things in flight". The sidebar shows every active and recent session and can filter by status, project or environment. **Sessions archive themselves when their PR merges or closes.** It adds an integrated terminal, file editor, a diff viewer rebuilt for large changesets, and a preview pane that runs local servers and opens HTML/PDF. Panes go in a drag-and-drop grid. "Side chats" (Ctrl/Cmd+;) pull context from the main thread without writing anything back to it — [Claude blog](https://claude.com/blog/claude-code-desktop-redesign); [MacRumors 2026-04-15](https://macrumors.com/2026/04/15/anthropic-rebuilds-claude-code-desktop-app)
- Claude Code desktop: you comment on specific diff lines and Claude revises. A "Review code" button has Claude review before you push, and the app can monitor PRs. A later update lets you select elements in the preview to send visual feedback — [Claude docs](https://code.claude.com/docs/en/desktop); [Claude blog: preview, review, merge](https://claude.com/blog/preview-review-and-merge-with-claude-code)
- **Cursor 2.0 (Oct 2025):** agent-centric layout with up to 8 parallel agents on one prompt, isolated with git worktrees or remote machines. A multi-file review view applies or undoes diffs in one action. The in-editor browser is GA: agents can screenshot and test their own UI, and users can select DOM elements to forward to the agent. You can plan with one model and execute with another — [Cursor 2.0 changelog](https://cursor.com/changelog/2-0); [SD Times](https://sdtimes.com/ai/cursor-2-0-enables-eight-agents-to-work-in-parallel-without-interfering-with-each-other)
- **GitHub Agent HQ / Mission Control (announced Oct 2025):** one place to assign, steer and track agents (Copilot plus third-party agents from OpenAI, Anthropic, Google and xAI) across github.com, VS Code, **mobile** and CLI. It includes an admin control plane and a metrics dashboard — [GitHub blog](https://github.blog/news-insights/company-news/welcome-home-agents/); [Directions on Microsoft 2025-11-17](https://www.directionsonmicrosoft.com/reports/github-agent-hq-brings-agent-governance-third-party-support/)
- **Devin:** a Progress tab puts shell, IDE edits and browser activity on **one timeline**. Clicking a step shows its shell, edit and browser activity. You can scrub the timeline and "restore checkpoint" (Sept 2024 update). Devin 2.0 added Interactive Planning, where you review and adjust the plan before execution — [Devin session tools docs](https://docs.devin.ai/work-with-devin/devin-session-tools); [Cognition Sept 2024 update](https://cognition.ai/blog/sept-24-product-update); [VentureBeat on Devin 2.0](https://venturebeat.com/business/devin-2-0-is-here-cognition-slashes-price-of-ai-software-engineer-to-20-per-month-from-500)
- **Vibe Kanban (open source):** a Kanban board of issues and sub-issues. Each agent gets its own workspace, branch, terminal and dev server. A Changes panel supports line comments that request fixes, and there are previews and GitHub PR flows — [Vibe Kanban docs](https://vibekanban.com/docs/workspaces)
- **Conductor (macOS):** two review paths, an agent-run review action and a manual Diff Viewer (Cmd+Shift+D). Inline comments become composer attachments sent back to the authoring agent. "Create PR" hands the diff and repo context to the agent to draft the PR description — [Conductor docs: review and merge](https://www.conductor.build/docs/guides/review-and-merge); [Conductor diff viewer](https://conductor.build/docs/reference/diff-viewer)
- **Linear agent sessions:** five states (pending, active, error, awaitingInput, complete). Agents emit typed "Agent Activities": thought, action, elicitation (clarification), response and error. Linear derives the session state from the last activity — [Linear agent interaction docs](https://linear.app/developers/agent-interaction); [Linear changelog 2025-07-30](https://linear.app/changelog/2025-07-30-agent-interaction-guidelines-and-sdk)

### Inferences
- A Task Harbor MVP needs about four surfaces: (1) a ticket inbox/board whose status chips map to a small state machine like Linear's, (2) a run view with one stage timeline (plan, implement, test, QA) in the style of Devin's Progress, (3) an evidence/diff review screen, (4) a takeover affordance. The terminal and preview should be optional panes, not the default.
- Auto-archiving finished work (Claude Code archives on PR merge) is a cheap way to keep the list calm.
- Typed activities (thought, action, question, result, error) are a better data model than a raw transcript. They let the UI fold "thoughts/actions" and bring "questions/results/errors" to the top.

### Gaps
- No primary design write-up found for Codex app notification design or Codex mobile UX details.
- Warp, Zed agent panel, Amp and Sculptor UIs were not researched directly in this pass.

## What do users complain about?

### Takeaway
The consistent complaint is that **the human becomes the bottleneck**. Parallel sessions cause exhausting context switching (most people report a ceiling of 2–3 sessions), reviewing becomes the real work, and permission prompts turn into rubber-stamping. Secondary complaints are about worktree and port/dependency friction, agents losing directory context, and flickering, messy terminal UIs.

### Cited Findings
- HN "Is it actually possible to run multiple coding sessions in parallel?" (about April 2026, relative dates only): the OP says "Two parallel sessions already feel like my limit… I will lose myself in ten minutes". Another user says "I can only keep 3 threads like this going at once". Others warn that too many hanging worktrees "can quickly also become a nightmare". One user avoids worktrees because isolation makes it "too annoying to deal with dependencies and ports". Another complains about terminal flicker and messy formatting — [HN 47573483](https://news.ycombinator.com/item?id=47573483)
- Across HN threads, users describe 2–3 parallel sessions as very taxing. Some set hard limits ("5 agents is my hard limit"; "once I go beyond two, my brain starts falling apart"). A Sculptor founder attributes the fatigue to friction in spawning agents, friction in reviewing changes and context management. The counterpoint: with good upfront setup, 4–6 agents "don't require babysitting" — [HN: Is AI context switching exhausting?](https://news.ycombinator.com/item?id=44314471); [HN: LLMs can be exhausting](https://news.ycombinator.com/item?id=47391803); [HN: Don't Wait for Claude](https://news.ycombinator.com/item?id=47546262) (search-summary level; individual quotes not all re-verified)
- **Approval fatigue, quantified:** Anthropic says users "accept 93%" of manual permission prompts, which leads to "approval fatigue, where people stop paying close attention" (2026-03-25) — [Anthropic engineering: auto mode](https://anthropic.com/engineering/claude-code-auto-mode). DevOps.com reports 97%, which conflicts with Anthropic's own 93% — [DevOps.com](https://devops.com/anthropic-makes-claude-codes-auto-mode-the-default-betting-automation-beats-manual-review/). Sandboxing cut permission prompts by 84% internally — [Anthropic engineering: sandboxing](https://anthropic.com/engineering/claude-code-sandboxing). InfoWorld reports auto mode became the default for new sessions on paid plans from 2026-08-14 — [InfoWorld](https://www.infoworld.com/article/4207959/anthropic-makes-claude-codes-auto-mode-default-for-paid-users.html)
- Review as bottleneck: agents produce code faster than humans can verify it (Sept 2026 commentary) — [Marmelab, State of AI Harness Engineering 2026](https://marmelab.com/blog/2026/09/24/the-state-of-ai-harness-engineering-2026.html). Industry data (LinearB 2026 benchmarks, cited secondhand): AI-generated PRs wait 4.6x longer to be picked up for review — [prlens.dev guide](https://prlens.dev/guides/cognitive-load-in-code-review) (secondary, unverified)
- GitHub's mission-control guide names drift signals users must watch for: failing tests, unexpected files, scope creep, misread intent, repeated failed approaches — [GitHub blog 2025-12-01](https://github.blog/ai-and-ml/github-copilot/how-to-orchestrate-agents-using-mission-control/)

### Inferences
- "Run 8 agents" is a demo feature. For Task Harbor the default should be few concurrent runs per user, and the UI should push items to the human only when needed. Throughput should come from autonomy plus verification, not from more windows to watch.
- Approval prompts should be rare and high-stakes. Use sandbox-style boundaries and policy so routine actions never ask.
- Each run should own its environment (deps, ports, preview URL) so the user never debugs isolation.

### Gaps
- No systematic survey or Reddit corpus analysis of harness complaints was found. The evidence is anecdotal HN material plus vendor statistics.

## How do the best tools handle takeover, handing work back, interrupting, steering mid-run, and asking one clear question?

### Takeaway
The best patterns are: **pause, then take over in the same environment** (Devin), **inline diff comments as the steering channel** (Codex, Claude Code, Conductor, Vibe Kanban), **side conversations that don't pollute the main task** (Claude Code), **an explicit "awaiting input" state with a typed clarification activity** (Linear), and **"stop and restart with better direction" as a first-class option** (GitHub).

### Cited Findings
- Devin: stop or pause the session, then take over the VS Code IDE in the web app, with terminals switchable from read-only to writable. The docs warn to pause first "to avoid simultaneous, conflicting changes" — [Devin IDE docs](https://docs.devin.ai/work-with-devin/devin-ide)
- Codex and Claude Code: open or check out the agent's changes in your own editor without touching local git state, and comment on the diff to hand work back — [OpenAI](https://openai.com/index/introducing-the-codex-app/); [Claude docs](https://code.claude.com/docs/en/desktop)
- Conductor: inline comments become attachments to the agent's next prompt — [Conductor docs](https://www.conductor.build/docs/guides/review-and-merge)
- Linear AIG: an agent should "respect requests to disengage" by stepping back immediately and resuming only on a clear signal. Agents must give instant, unobtrusive acknowledgement ("silence creates uncertainty") and be transparent about state. Issues are **assigned** to humans and only **delegated** to agents, because "an agent cannot be held accountable" — [Linear AIG](https://linear.app/developers/aig.md); [Linear blog](https://linear.app/blog/our-approach-to-building-the-agent-interaction-sdk)
- Linear's session model has `awaitingInput` and an "elicitation" activity type for clarification requests, which is the structured "one clear question" — [Linear docs](https://linear.app/developers/agent-interaction)
- GitHub: steer with specific instructions that say what and why, and intervene early. "Restarting with better direction is simple and often faster than letting a misaligned agent continue." Session logs "show reasoning, not just actions", so you can catch intent errors before the PR — [GitHub blog 2025-12-01](https://github.blog/ai-and-ml/github-copilot/how-to-orchestrate-agents-using-mission-control/)
- Claude Code side chats branch off with the main thread's context but add nothing back, which avoids misdirecting the task — [Claude blog](https://claude.com/blog/claude-code-desktop-redesign)
- Devin plans are reviewed and editable before execution (Interactive Planning) — [VentureBeat](https://venturebeat.com/business/devin-2-0-is-here-cognition-slashes-price-of-ai-software-engineer-to-20-per-month-from-500)

### Inferences
- Task Harbor takeover should be an explicit ownership handoff. "Take over" pauses the agent, gives the human the branch or workspace, and shows a clear "You're driving" state. "Hand back" resumes with a diff of what the human changed, given to the agent as context.
- A question to the human should be one structured card: the question, why it blocks the run, 2–3 suggested answers and a default. It should not be buried in a transcript.
- "Restart from plan with new direction" should sit next to "Steer", because restarting is often cheaper.

### Gaps
- No published UX research found that compares takeover designs, and no metrics on how often users take over.

## Review UX: how are evidence, tests, screenshots/previews and PR summaries presented? Research on code-review cognitive load.

### Takeaway
Current tools present review as **diff + inline comments + optional agent self-review + checks + agent-drafted PR description**, with previews and screenshots built in for UI work. Research shows most agent PRs get little human review, and human comments on agent PRs are disproportionately steering. That argues for review surfaces that lead with evidence and risk rather than raw diffs.

### Cited Findings
- GitHub's review checklist for agent work: (1) session logs, for reasoning errors; (2) files changed, for unexpected files, risky or shared code and missed edge cases; (3) checks, where "a failing test might reveal the agent misunderstood requirements". Ask the agent to review itself, and **batch similar reviews** to reduce context switching — [GitHub blog](https://github.blog/ai-and-ml/github-copilot/how-to-orchestrate-agents-using-mission-control/)
- Cursor's browser tool lets agents screenshot and test their own UI changes. Claude Code's preview runs local servers and accepts element-level visual feedback — [Cursor 2.0 changelog](https://cursor.com/changelog/2-0); [Claude blog](https://claude.com/blog/preview-review-and-merge-with-claude-code)
- Conductor: an agent-run review plus manual diff, then agent-drafted PR description, GitHub checks and merge path — [Conductor docs](https://www.conductor.build/docs/guides/review-and-merge)
- EASE 2026 study (Duma et al., arXiv 2605.02273, 2026-05-04), covering 33,596 agent-authored PRs from AIDev repos with 100+ stars: **61.38% of agent PRs got no recorded review**. Of the reviewed ones, 58.77% were reviewed only by agents. 71.58% of review comments were written by agents. Steering commands made up 25.92% of human comments on agent PRs versus 1.63% on human PRs. The authors recommend that tooling separate human review, automation and agent steering — [arXiv 2605.02273](https://arxiv.org/html/2605.02273v1)
- IEEE empirical study of LLM-assisted review: LLM assistance can reduce cognitive load and improve comprehension. Hybrid proactive/on-demand designs best balance efficiency, trust and reviewer control. Pain points are context switching, missing context and false positives — [IEEE 11323409](https://ieeexplore.ieee.org/abstract/document/11323409/) (search-summary level)
- Prior qualitative work notes that AI feedback adds cognitive load from **validating AI suggestions** — [arXiv 2501.02092](https://arxiv.org/pdf/2501.02092) (search-summary level)
- Participatory design study "Trust-Calibrated Code Review… for LLM-Generated Multi-File Changes" (Heander, Sergeyuk, Zakharov, Söderberg, Mukhortov; Lund/JetBrains; arXiv 2606.01969, about June 2026). It is directly relevant, but its findings could not be extracted (PDF text unreadable) — [arXiv 2606.01969](https://arxiv.org/pdf/2606.01969)
- Harness Hub's Oct 2026 report advises investing in verification before parallelism, including tests the agent must pass and review effort tiered by risk — [Harness Hub](https://www.harness-hub.org/reports/2026-10) (unverified secondary source)

### Inferences
- The Task Harbor review screen should lead with an **evidence summary**: acceptance criteria from the ticket, each checked off with linked proof (test run, screenshot, QA notes). Below that come risk flags (unexpected files, shared code touched, tests modified or deleted) and then the diff ordered by risk. Raw logs sit behind a disclosure.
- Show who verified what (agent QA vs human) explicitly, since agent-only review is common and easy to mistake for human oversight.
- Diff comments should be the main "send back" channel, as in every surveyed tool.

### Gaps
- Findings of the Trust-Calibrated Code Review paper (2606.01969) need a manual read.
- No CHI or ICSE 2026 paper on agent-PR cognitive load was confirmed.

## Progressive disclosure, "calm" design and notification design for long-running background agents

### Takeaway
Explicit "calm agent" design guidance comes mainly from Linear's AIG: instant but unobtrusive acknowledgement, a visible state, inspectable reasoning on demand, and agents that work through native UI. Products put this into practice with status filters, auto-archive, review queues for background work, and fewer prompts via sandboxing and auto mode. Detailed notification design write-ups are scarce.

### Cited Findings
- Linear AIG: feedback should be immediate "but unobtrusive". Users should see whether the agent is thinking, waiting, executing or finished, and be able to inspect reasoning, tool calls and decision logic "when needed" (progressive disclosure) — [Linear AIG](https://linear.app/developers/aig.md)
- Codex automations deliver results to a review queue rather than interrupting — [OpenAI](https://openai.com/index/introducing-the-codex-app/)
- Claude Code: status filters, grouping and auto-archive on PR merge/close — [Claude blog](https://claude.com/blog/claude-code-desktop-redesign)
- Sandboxing (84% fewer prompts) and auto mode (classifier approvals) reduce interruptions — [Anthropic sandboxing](https://anthropic.com/engineering/claude-code-sandboxing); [Anthropic auto mode](https://anthropic.com/engineering/claude-code-auto-mode)
- Every.to essay on designing human-agent interaction, discussing Linear's principles — [Every](https://every.to/thesis/how-to-design-for-human-agent-interaction) (not fetched)
- HN users report that agents running longer autonomously mean "less interruptions is less switching" — [HN 44314471](https://news.ycombinator.com/item?id=44314471) (search-summary level)

### Inferences
- Notify only on state transitions that need a human: **needs decision**, **ready for review**, **failed/blocked**. Everything else is ambient status on the board.
- Default view: a short list of tickets with one status chip and one line of "what it's doing now". Expanding a ticket shows the stage timeline, and expanding a stage shows logs and tool calls. Three levels of disclosure.
- A mobile or remote check-in should only need to answer a question, approve a plan, or approve/reject a reviewed result. That matches what Mission Control and Codex mobile expose.

### Gaps
- No published notification-design write-up found from OpenAI, Anthropic, Cursor or GitHub (batching, quiet hours, escalation).
- Codex mobile and GitHub mobile agent UX details were not fetched.
