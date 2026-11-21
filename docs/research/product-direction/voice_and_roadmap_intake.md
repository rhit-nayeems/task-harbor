# Voice and roadmap intake for Task Harbor (state as of 2026-11-21)

Scope note: this extends `docs/research/roadmap-intake.md` (GitHub sub-issues, Linear text-to-issues, Confluence-to-Jira; local preview/requeue/re-import loop) and `docs/research/desktop-capture.md` (whisper-cli invocation, WebView mic permissions, MediaRecorder to 16 kHz WAV, gh issue handoff). Those points are not repeated here. Search was limited to about 20 tool calls, so several named tools are in Gaps rather than covered.

## 1. How spec-driven tools decompose requirements into tasks, and how good the output is

### Takeaway
The tools now share a pipeline: requirements, then design or plan, then an ordered tasks file with dependency and parallel markers, with a human gate between phases. Output quality is limited by how much it produces. Credible reviewers found the generated Markdown heavier to review than the code. The approach pays off for epic-sized work and is overhead for small changes.

### Cited Findings
- GitHub Spec Kit: `/speckit.tasks` reads spec.md and plan.md (plus research.md, data-model.md and contracts/ if present) and writes an ordered `tasks.md`. Every plan decision should map to at least one task. — [Microsoft Learn: Generate tasks.md](https://learn.microsoft.com/en-us/training/modules/spec-driven-development-github-spec-kit-enterprise-developers/7-generate-implementation-tasks-file)
- Spec Kit groups tasks into user-story phases with dependency and parallelization markers. The template is mirrored in the Tessl registry. — [Tessl registry: spec-kit tasks template](https://tessl.io/registry/tessl-labs/spec-kit/0.6.4/files/skills/speckit-01-specify/templates/tasks-template.md)
- Spec Kit has no defined update path when requirements change, so teams regenerate tasks.md. A community "verify tasks" extension exists because agents mark tasks `[X]` with no implementation behind them. — [Augment Code Spec Kit guide](https://www.augmentcode.com/guides/github-spec-kit-practical-guide-sdd-workflow); [skills.sh spec-kit-tasks](https://skills.sh/ahgraber/skills/spec-kit-tasks)
- One guide says Spec Kit v1.0.6 was tagged on 2026-09-10. This is unverified against the official releases page. — [Augment Code](https://www.augmentcode.com/guides/github-spec-kit-practical-guide-sdd-workflow)
- Kiro writes three files per feature. requirements.md holds user stories with EARS acceptance criteria ("WHEN <condition> THE SYSTEM SHALL <behavior>"), design.md holds architecture and sequence diagrams, and tasks.md holds discrete trackable tasks. — [Kiro docs: Spec concepts](https://kiro.dev/docs/specs/concepts)
- Kiro builds a dependency graph from tasks.md and groups independent tasks into waves that run concurrently. It supports Requirements-First and Design-First flows. "Quick Spec" generates all three files with no approval gates. — [Kiro docs: Feature specs](https://kiro.dev/docs/specs/feature-specs/); [Kiro Quick Spec](https://kiro.dev/docs/specs/quick-spec/)
- When requirements change in Kiro, you edit requirements.md and click "Refine" so design and tasks get regenerated to match. This is downstream propagation, not a diff merge. — [Kiro docs: Requirements-first](https://kiro.dev/docs/specs/feature-specs/requirements-first/)
- Taskmaster (`task-master-ai`): `parse-prd` turns a PRD into tasks.json with tasks, dependencies, priorities and test strategies. `--num-tasks=0` lets it choose the count, and `--append` adds tasks from a new PRD. `analyze-complexity --research` writes `.taskmaster/reports/task-complexity-report.json`, and `expand --id=N` / `expand --all` breaks tasks into subtasks (3 by default). — [Task Master README (unpkg 0.20.0)](https://app.unpkg.com/task-master-ai@0.20.0/files/README-task-master.md); [Agent integration guide 0.43.0](https://unpkg.com/task-master-ai@0.43.0/dist/assets/AGENTS.md)
- Cursor Plan Mode (Shift+Tab): the agent researches the codebase, asks clarifying questions, then writes an editable Markdown plan with file paths and to-dos that the user can add to or delete. Saving it to the workspace is optional. — [Cursor blog: Plan Mode](https://cursor.com/blog/plan-mode); [Cursor docs: Plan mode](https://cursor.com/docs/agent/plan-mode)
- Users report that Cursor plan state lives in Cursor storage and drifts from the file during chat. One bug report says the agent refuses to update the .plan.md "since it is in plan mode." — [Cursor forum: plan editability](https://forum.cursor.com/t/feedback-plan-editability-and-sync-with-workspace/150720); [Cursor forum: cannot edit plan files](https://forum.cursor.com/t/plan-mode-cannot-edit-plan-files-plan-md-even-though-it-s-supposed-to/154315.md)
- A claim that clarifying questions cut implementation errors by 34% is attributed to "internal Cursor testing" by a third-party article. It is unverified. — [dev.to: Cursor 2.1 clarifying questions](https://dev.to/digitalapplied/cursor-21-ai-clarifying-questions-interactive-plans-1c63)
- Criticism: Martin Fowler's evaluation of Kiro, spec-kit and Tessl found the generated files heavier to review than the code. The tools suit epic and user-story scope and add overhead on small tasks. — [martinfowler.com: SDD tools](https://www.martinfowler.com/articles/exploring-gen-ai/sdd-3-tools.html)
- Marmelab reports a Spec Kit run for a small time-tracking app that produced 8 files and about 1,300 lines of text, and calls SDD "the waterfall strikes back." — [Marmelab](https://marmelab.com/blog/2025/11/12/spec-driven-development-waterfall-strikes-back)
- Backlog.md, the closest analogue to Task Harbor's BACKLOG.md, stores one Markdown file per task (`task-10 - Title.md`) with IDs like BACK-1. It is CLI/MCP-driven for Claude Code, Codex and Kiro, and was about 3.7k stars in an undated snapshot. I found no GitHub Issues sync. — [GitHub MrLesk/Backlog.md](https://github.com/MrLesk/Backlog.md); [awesome.ecosyste.ms listing](https://awesome.ecosyste.ms/projects/github.com%2Fmrlesk%2Fbacklog.md)

### Inferences
- The pattern most worth copying is a short structured artifact plus a gate plus explicit dependencies: EARS-style acceptance criteria, dependency waves, and an approval gate before tasks land. The pattern to avoid is generating everything at once, which Quick Spec and the 1,300-line Spec Kit runs show.
- Task Harbor should cap decomposition. It should produce a few right-sized tickets per roadmap item, with a complexity hint (Taskmaster-style) and an expand-on-demand action, not a full subtask tree up front.
- No tool here solves "the spec changed after tasks exist" beyond regenerating. A real diff and merge on re-import (see section 4) would set Task Harbor apart.
- The phantom-completion problem (Spec Kit's `[X]` with no code) supports having Task Harbor's status changes come from verification, not from the agent asserting done.

### Gaps
- I did not research Tessl, Traycer, Factory specs, Claude Code plan mode or BMAD method directly in this pass.
- I found no controlled study of LLM requirement-to-task decomposition quality, such as precision or recall of tasks against an expert breakdown. The evidence is practitioner evaluations only.

## 2. PM and ticket AI patterns (preview, dedupe, dependency inference, acceptance criteria, sync-back)

### Takeaway
Trackers moved from "select text and create issue" to conversational agents that create work from unstructured inputs: Slack threads, meeting transcripts and video. Jira's breakdown feature makes child items suggestions that you accept one at a time. Linear's public material doesn't describe preview, dedupe or dependency inference as first-class steps.

### Cited Findings
- Linear Agent (public beta, 2026-03-24): mention it in Slack to "make issues based on the discussion." It can find related issues and group them. Workflows can be saved as reusable Skills ("drafting issues from meeting notes" is an example), and Automations can run the agent when issues enter triage (Business/Enterprise). The announcement shows no preview step and no dedupe or dependency features. — [Linear: Introducing Linear Agent](https://linear.app/changelog/2026-03-24-introducing-linear-agent)
- Linear Loops (2026-07-20) "create and coordinate follow-up work based on unstructured notes, like meeting transcripts or incident reports," on Business/Enterprise with AI credits. A 2026-09-14 update lets Loops edit documents and update projects and initiatives too. — [Linear: Introducing Loops](https://linear.app/changelog/2026-07-20-introducing-loops); [Linear: Loops for product management](https://linear.app/changelog/2026-09-14-loops-for-product-management)
- Linear has a Granola connector (2026-04-23) that pulls meeting takeaways into project updates and follow-up issues. It also has Microsoft Teams capture of meeting takeaways. — [Linear changelog](https://linear.app/changelog) (summarized via search; I did not fetch individual entries)
- Jira / Rovo AI work breakdown suggests child work items from the parent's summary, description and existing children. Each accepted suggestion creates a linked child. A linked Confluence page is used as context, with permissions respected. It launched for Premium/Enterprise. — [Atlassian support: Rovo AI features in Jira](https://support.atlassian.com/organization-administration/docs/atlassian-intelligence-features-in-jira-software); [Atlassian community: AI Work Breakdown GA](https://community.atlassian.com/forums/Atlassian-AI-Rovo-articles/AI-Work-Breakdown-Is-Generally-Available/ba-p/2909859); [What AI uses for child issues](https://community.atlassian.com/forums/Atlassian-AI-Rovo-articles/What-does-Atlassian-Intelligence-use-when-creating-child-issues/ba-p/2915660)
- Atlassian also offers "AI work creation," which finds and creates Jira items from a Confluence page. A beta generates suggested work items from a Confluence link or Loom inline in the backlog. — [Atlassian Rovo work item planner](https://www.atlassian.com/software/rovo/use-cases/work-item-planner); [Atlassian community: Spend less time creating work](https://community.atlassian.com/forums/Atlassian-AI-Rovo-articles/Spend-less-time-creating-work-and-more-time-moving-work-forward/ba-p/2681622)
- Linear's MCP server tells clients to check `list_issues` for a matching issue before creating one. That makes dedupe the client's job, not the server's. — Linear MCP server instructions observed in this session's tool configuration (no public URL; treat as an observed product convention)

### Inferences
- Common UX: draft a set of items, the human accepts or rejects each, and the accepted items are linked to the source. Jira's per-suggestion accept is the clearest example and fits Task Harbor's existing preview-and-select step.
- Dedupe and dependency inference are underserved in the incumbents' public material. Task Harbor can do both cheaply on a local BACKLOG.md: fuzzy-match titles and acceptance criteria against existing tasks, and turn "after X" or "requires X" phrasing into dependency suggestions, both shown as suggestions in the preview.
- Sync-back is solved in Atlassian by linking rather than copying (Confluence shows the live Jira item). The local equivalent is writing the Task Harbor ID back into roadmap.md (section 4).

### Gaps
- I did not cover ChatPRD, Notion AI, Shortcut's Korey, Height or GitHub Copilot issue creation in this pass. I also did not verify Height's product status in 2026.
- I found no public data on how accurate Linear's or Jira's generated tickets are, or how often users accept them.

## 3. What makes a ticket agent-ready, and data on ticket quality vs agent success

### Takeaway
The early empirical evidence (2025–26 preprints, correlational) agrees: short, well-scoped issues that say where and how to change the code predict agent success. Dependence on external context predicts failure. For bug fixes, a suggested fix direction helps far more than reproduction steps.

### Cited Findings
- "What Makes a GitHub Issue Ready for Copilot?" (arXiv 2512.21426) defined 32 issue-quality criteria and trained an interpretable model to predict whether Copilot's PR was merged, with a median AUC of 72%. Merged PRs came from shorter, well-scoped issues with hints about relevant artifacts and guidance on how to implement. Issues relying on external configuration, environment setup, dependencies or APIs had lower merge rates. — [arXiv 2512.21426](https://arxiv.org/abs/2512.21426)
- "Writing Bug Reports for Software Repair Agents" (arXiv 2607.09553, July 2026) studied 441 SWE-Bench Verified bug reports with mini-swe-agent on GPT-5-mini, MiniMax M2.5 and Gemini 3 Flash. Suggested fixes (code or prose) had the strongest positive association with passing. Localization cues were positive but not significant. Agents benefit less from human-oriented content such as reproduction steps. — [alphaXiv 2607.09553](https://www.alphaxiv.org/abs/2607.09553)
- An ESEM 2026 paper reports that agent success is predictable from static task structure (patch, repository and prompt features), using the CoderForge-Preview dataset. — [Dagstuhl LIPIcs ESEM 2026](https://drops.dagstuhl.de/storage/00lipics/lipics-vol394-esem2026/LIPIcs.ESEM.2026.3/LIPIcs.ESEM.2026.3.pdf) (snippet only, not fully read)
- Across about 33k agent-authored PRs, merges were more likely when the PR passed CI and addressed high-priority or well-scoped problems. — [arXiv 2601.15195](https://arxiv.org/pdf/2601.15195) (snippet only)

### Inferences
- An agent-ready lint for Task Harbor's preview could check five things:
  1. The ticket fits one PR (a short title, and an estimate of 1–3 files or one module).
  2. It has testable acceptance criteria (EARS "WHEN … SHALL …" or Given/When/Then).
  3. It gives location hints (paths and symbols).
  4. It gives an implementation direction or suggested approach.
  5. It lists external dependencies (env, API keys, services) explicitly, or flags the ticket as needing a human.

  Reproduction steps should be optional, not required.
- Section 1's caps on decomposition and section 3's finding agree: smaller tickets with hints beat sprawling specs.

### Gaps
- Effect sizes per criterion were not visible in the abstracts I read. The full PDFs would be needed for coefficients.
- I found no study that measures acceptance-criteria format, such as EARS vs free text, against agent success.

## 4. Roadmap file conventions, idempotent re-import, stable IDs, edits and two-way sync

### Takeaway
There is no standard roadmap.md format. The working conventions are headings for phases or epics, checklist items for tasks, and inline IDs (Spec Kit `T001`, Backlog.md `BACK-1`, Taskmaster numeric IDs in JSON). Tools handle edits by regenerating (Spec Kit, Kiro Refine) or by keeping the canonical record in the tracker (GitHub sub-issues, Jira links). None does a field-level three-way merge.

### Cited Findings
- Spec Kit regenerates tasks.md when the spec changes and has no update path of its own. — [Augment Code](https://www.augmentcode.com/guides/github-spec-kit-practical-guide-sdd-workflow)
- Kiro propagates requirement edits downstream with "Refine." — [Kiro docs](https://kiro.dev/docs/specs/feature-specs/requirements-first/)
- Taskmaster's `--append` adds tasks from a new PRD without replacing the existing ones. That makes it additive, not a reconciliation. — [Task Master README](https://app.unpkg.com/task-master-ai@0.20.0/files/README-task-master.md)
- Backlog.md puts the ID in the filename and in the task, so a renamed title doesn't break identity. — [GitHub MrLesk/Backlog.md](https://github.com/MrLesk/Backlog.md)
- GitHub, Linear and Confluence/Jira intake and linking: covered in the existing `docs/research/roadmap-intake.md`.

### Inferences (design for Task Harbor)
- Stable IDs: on first import, write the assigned Task Harbor ID back into roadmap.md as an inline marker on the item, for example `- [ ] Add CSV export <!-- th:TH-042 -->` or a trailing `{#TH-042}`. Match on the marker first, then fall back to the current heading-path and title key. This fixes the case the existing note flags, where a title change or section move produces a new key. Write-back should be opt-in and shown as a diff before saving.
- Re-import as a three-way diff: keep the imported source snapshot per ticket (base), compare it with the current roadmap text (theirs) and the current ticket (ours). Show each field as one of: unchanged, roadmap-changed (offer to apply), ticket-changed (keep), or both changed (conflict, pick one). Show items deleted from the roadmap as "orphaned, archive?" and never delete them automatically.
- Two-way sync to Linear, Jira or GitHub should come later. Make BACKLOG.md canonical, push out with the existing confirm-then-`gh api` flow, and store the remote ID and URL on the ticket. Pull back only status, not prose, to avoid ping-pong edits.

### Gaps
- I found no published survey of roadmap.md structures across repos, and no open-source tool that does field-level roadmap↔tracker reconciliation. Both may exist and were not found within the search budget.

## 5. Voice: products, models (accuracy, latency, cost, privacy), and UX that reliably produces structured tickets

### Takeaway
Developers have adopted voice mainly as fast dictation into prompts: speaking runs about 150–180 WPM against typing at about 40–90. The tools that structure speech into tickets do it as draft, then review and edit, then save. For local and private use, Parakeet TDT 0.6B v3 is now faster than Whisper large-v3 and at least as accurate on English benchmarks. Cloud transcription costs about $0.003–0.006 per minute.

### Cited Findings
- Ramp Inspect, Ramp's internal background coding agent, is reached through Slack, web, a Chrome extension, voice and mobile. The voice description ("talk to sessions for hands-free task creation") comes from a third-party write-up, and I found no Ramp primary source on the voice feature. The share of merged PRs Inspect writes conflicts across sources: about 30% (InfoQ, January 2026), about 40% (ZenML), "over half" (Modal, February 2026) and three in four (Linear customer page). — [rywalker.com research note](https://rywalker.com/research/ramp-inspect); [Modal case study](https://modal.com/blog/how-ramp-built-a-full-context-background-coding-agent-on-modal); [InfoQ](https://www.infoq.com/news/2026/01/ramp-coding-agent-platform); [Linear: Ramp](https://linear.app/customers/ramp)
- Wispr Flow pitches developers on speaking at about 150 WPM versus typing at about 40. One engineer's review reports dictating at 179 WPM (dashboard average 184). Another reports about 0.5 s lag and a 6-minute limit per transcription. All of this is vendor or anecdotal, and I found no independent accuracy benchmark for coding vocabulary. — [Wispr Flow: Cursor](https://wisprflow.ai/vibe-coding/cursor); [Zack Proser review](https://zackproser.com/blog/wisprflow-review)
- A 2026 guide says neither Linear nor Jira has native speech-to-text for writing issues, so voice comes in through third-party tools. — [Voibe: Dictate in Linear & Jira](https://www.getvoibe.com/resources/dictate-in-linear-jira/)
- Voice2Ticket (Jira Marketplace) turns speech into a structured draft with summary, description and acceptance criteria "within seconds" for review. Linear's Talkthrough integration lets you review and edit AI summaries before export. Both claims are vendor-stated. — [Atlassian Marketplace: Voice2Ticket](https://marketplace.atlassian.com/apps/4265765205/voice2ticket); [Linear integrations: Talkthrough](https://linear.app/integrations/talkthrough)
- Open ASR Leaderboard (English average): Parakeet TDT 0.6B v3 has 6.32% WER at RTFx about 3,333. Whisper large-v3 has 7.44% WER at RTFx about 146. The two figures come from different snapshots of the table. Parakeet v3 covers 25 European languages and Whisper covers 99. — [Open ASR Leaderboard paper v1](https://arxiv.org/html/2510.06961v1); [v3](https://arxiv.org/html/2510.06961v3); [HF blog](https://huggingface.co/blog/open-asr-leaderboard)
  - The search summary called Parakeet "slightly less accurate," but its own numbers show the lower WER, so Parakeet is more accurate. I trust the table.
- In a community LibriSpeech benchmark (RTX 5090, 200 utterances per split), Parakeet TDT 0.6B v2 scored 1.49%/4.73% WER (clean/other) at 451× real time, Whisper large-v3 scored 1.47%/5.96% at 53×, and large-v3-turbo scored 1.42%/6.26% at 117×. The author calls it directional. — [HF dataset witcheer/sovereign-asr-bench](https://huggingface.co/datasets/witcheer/sovereign-asr-bench)
- Cloud cost: OpenAI lists gpt-4o-transcribe audio input at $6 per 1M tokens, which works out to about $0.006 per minute. gpt-4o-mini-transcribe is about $0.003 per minute and reportedly retires 2027-02-26. Realtime streaming transcription is about $0.017 per minute according to trackers. These per-minute figures come from secondary trackers. — [OpenAI model page: gpt-4o-transcribe](https://developers.openai.com/api/docs/models/gpt-4o-transcribe); [OpenAI: gpt-4o-mini-transcribe](https://developers.openai.com/api/docs/models/gpt-4o-mini-transcribe); [diyai pricing 2026](https://diyai.io/ai-tools/speech-to-text/openai-whisper-api-pricing-2026/); [Developers Digest](https://www.developersdigest.tech/models/speech/openai)
- Linear Loops and the Granola connector turn meeting transcripts into follow-up issues, as covered in section 2. — [Linear Loops](https://linear.app/changelog/2026-07-20-introducing-loops)

### Inferences (design for Task Harbor voice capture)
- Pipeline: record, transcribe locally (whisper.cpp now, per the existing note), show the transcript as editable text, then run an LLM extraction into a ticket schema matching BACKLOG.md (title, priority, deps, acceptance criteria, type). Show a draft card with per-field confidence, then save. Never auto-create from voice. Every product found uses a review-before-save step.
- Ask at most 1–2 clarifying questions, and only for fields the ticket-readiness lint (section 3) flags as missing, such as "Which file or module?" or "How will we know it's done?". Make them skippable. Cursor's plan mode shows that clarifying before planning is now standard, though its quantified benefit is unverified.
- Let one recording yield several tickets (a "brain dump" split), shown in the same preview UI as roadmap import, with the same dedupe against BACKLOG.md. Use one review surface for both features.
- Add a custom vocabulary or prompt with repo names, module names and existing ticket IDs. Whisper's initial prompt and post-LLM correction both help, and Willow's critique of Wispr Flow (a competitor's claim) points to technical vocabulary as the known failure mode.
- Local model choice: consider adding Parakeet TDT 0.6B v3 (via ONNX or sherpa-onnx style runtimes) as an option for English and European languages because of its speed and accuracy. Keep whisper.cpp for broad language coverage and the simplest install. Offer cloud (gpt-4o-mini-transcribe at about $0.003/min) only as an explicit opt-in. At that rate a 2-minute capture costs well under one cent.
- Keep the raw audio only until the transcript is accepted, which matches the existing cleanup guidance, and store the transcript alongside the ticket as its provenance, the same way roadmap tickets store their file, section and line.

### Gaps
- I did not research Devin voice, Hermes voice mode, Superwhisper, Granola's action-item extraction quality, or OpenAI Realtime latency figures in this pass.
- I found no independent study of how accurately speech becomes structured tickets, or of how well clarifying questions convert in voice flows.
- Parakeet's 2026 Windows/desktop packaging maturity and its whisper.cpp-equivalent CLI story were not verified.
