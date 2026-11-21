# Persistent and Shared Memory for Multi-Agent Coding Systems (with a Hermes Agent deep dive), as of 2026-11-21

Scope note: these notes cover how leading systems give agents persistent memory and shared context, the overhead evidence, failure modes, and a recommended architecture for Task Harbor. Items marked "(prior knowledge, not re-fetched this session)" come from well-known primary sources that I did not re-open in this session. The report writer should treat them as lower-confidence or re-verify them. Vendor benchmark numbers are marketing unless independently reproduced.

## Hermes Agent (Nous Research): architecture, memory, skills, profiles, Kanban, voice, subagents, traction

### Takeaway
Hermes is the clearest documented example of the "small, bounded, curated, frozen-per-session memory plus unbounded searchable history" pattern. Its built-in memory is capped at about 1,300 tokens. It is snapshotted into the system prompt at session start and stays fixed so the prompt cache survives. Raw history sits in SQLite FTS5 and is retrieved on demand. Multi-agent work runs through a durable SQLite Kanban board where handoffs are structured rows, not conversation. Both choices map closely onto Task Harbor's existing design.

### Cited Findings
**Built-in memory (documented behavior)**
- There are two files in `~/.hermes/memories/`. `MEMORY.md` holds agent notes (environment facts, conventions, lessons) with a limit of 2,200 chars (~800 tokens). `USER.md` holds the user profile with a limit of 1,375 chars (~500 tokens). — [Hermes docs: Memory](https://hermes-agent.nousresearch.com/docs/user-guide/features/memory)
- The `memory` tool offers `add`, `patch` and `remove`. There is no `read`, because content is injected automatically. Every call needs a `target` of `memory` or `user`. `patch` and `remove` match a unique substring. A `replace` action was removed "because it wiped other facts in multi-fact entries." — [Hermes docs: Memory](https://hermes-agent.nousresearch.com/docs/user-guide/features/memory)
- There is no auto-compaction. A write that would exceed the limit returns an error, and the agent must send one batch that removes or shortens entries. Consolidation is advised past about 80% usage. — [Hermes docs: Memory](https://hermes-agent.nousresearch.com/docs/user-guide/features/memory)
- **Frozen snapshot:** entries load once at session start and render into the system prompt with a usage header (e.g. "67% — 1,474/2,200 chars"). Mid-session writes persist to disk immediately but appear in the prompt only in the next session. The stated rationale is to preserve the prefix cache. The docs recommend `/new` at natural boundaries for long messaging sessions. — [Hermes docs: Memory](https://hermes-agent.nousresearch.com/docs/user-guide/features/memory)
- **Security scanning:** entries are scanned before acceptance because they enter the system prompt. Patterns for injection, credential exfiltration and SSH backdoors are blocked, as is invisible Unicode. Exact duplicates are rejected. — [Hermes docs: Memory](https://hermes-agent.nousresearch.com/docs/user-guide/features/memory)
- **Session search is separate from memory.** All sessions are stored in SQLite (`~/.hermes/state.db`) with FTS5. Queries return raw messages with no LLM summarization, at "~20ms FTS5 query, ~1ms scroll". It has no fixed capacity and no per-prompt token cost. — [Hermes docs: Memory](https://hermes-agent.nousresearch.com/docs/user-guide/features/memory)
- **Review and approval:** a background review after turns can be routed to a cheaper model. `write_approval: true` stages memory writes for `/memory pending` and `/memory approve`. `/journey` shows a timeline of saved skills and memories. On the managed local runtime, reviews are deferred until the machine is idle. — [Hermes docs: Memory](https://hermes-agent.nousresearch.com/docs/user-guide/features/memory)
- **External providers run alongside the built-in files, not instead of them.** RetainDB and ByteRover are bundled. Honcho, Hindsight, Supermemory, Mem0, OpenViking and Holographic are installable as plugins. External recall is returned in full by default, up to at least 100,000 chars. An opt-in `prefetch_spill_enabled` replaces oversized recall with a preview and a file path. — [Hermes docs: Memory](https://hermes-agent.nousresearch.com/docs/user-guide/features/memory)
- Secondary sources disagree on the limits (one says 2,200 for MEMORY.md, another says 3,575 total). Both are consistent with 2,200 + 1,375 = 3,575. Note that mem0 sells a competing plugin. — [mem0 blog](https://mem0.ai/blog/how-memory-works-in-hermes-agent-(and-how-to-improve-it))

**Skills and profiles**
- Skills are on-demand documents loaded by progressive disclosure and are compatible with the agentskills.io standard. They live in `~/.hermes/skills/`. The Skills Hub lists 691 skills across 4 registries (search-result summary of the docs). — [Hermes docs: Skills](https://hermes-agent.nousresearch.com/docs/user-guide/features/skills)
- Profiles are separate Hermes instances with isolated config, sessions, skills and memory, under `~/.hermes/profiles/<name>/`. — [Hermes docs: Skills / features overview](https://hermes-agent.nousresearch.com/docs/user-guide/features/overview)

**Kanban board and handoffs (documented)**
- The board is durable and shared across profiles. Every task, handoff and comment is a row in `~/.hermes/kanban.db`. Each worker runs as its own OS process. Statuses are triage, todo, ready, running, blocked, review, done and archived. Parent-to-child links auto-promote a child to `ready` when its parents are done. Comments are the inter-agent channel, and a worker reads the full thread when it spawns. — [Hermes docs: Kanban](https://hermes-agent.nousresearch.com/docs/user-guide/features/kanban)
- A worker starts by calling `kanban_show()`, which returns the task, parent handoffs, prior attempts, comments and a pre-formatted `worker_context`. It finishes with `kanban_complete` and a human-readable `summary` plus structured `metadata` (changed files, verification steps). Declared `artifacts` persist. — [Hermes docs: Kanban](https://hermes-agent.nousresearch.com/docs/user-guide/features/kanban)
- Workspace types are `scratch` (deleted on completion, artifacts kept), `dir:<abs path>` and `worktree` (a git worktree, preserved). — [Hermes docs: Kanban](https://hermes-agent.nousresearch.com/docs/user-guide/features/kanban)
- **Dispatcher:** a 60s tick that reclaims stale claims, auto-blocks after 2 consecutive spawn failures, and requeues rate-limit exits (exit 75) without counting a failure. Provider errors (exit 78) block after one attempt. A protocol violation (a clean exit with no terminal board call) gets up to 3 retries and is then blocked. Repeated re-blocks route to triage. An iteration-budget checkpoint fires at about 90%. — [Hermes docs: Kanban](https://hermes-agent.nousresearch.com/docs/user-guide/features/kanban)
- **delegate_task vs Kanban:** delegate_task is a blocking, anonymous subagent whose audit trail is "lost on context compression". A Kanban task is a named profile with persistent memory, recovery and durable rows. Recommended cost split: a frontier model for the orchestrator and cheaper models for workers, which consume most tokens. "Orchestrators should record design decisions in every affected card body, because workers cannot see sibling cards." — [Hermes docs: Kanban](https://hermes-agent.nousresearch.com/docs/user-guide/features/kanban)

**Voice**
- Voice works across the CLI and messaging platforms, including live voice in Discord voice channels. There is a "Hey Hermes" wake word, 10 TTS providers (Edge TTS, ElevenLabs, OpenAI…) and a `/voice [on|off|tts]` toggle (search-result summary of the docs overview). — [Hermes features overview](https://hermes-agent.nousresearch.com/docs/user-guide/features/overview)

**Traction (secondary, inconsistent)**
- Launched around 2026-02-25 under the MIT license. Reported star counts: about 57k (Apr 11), about 155k at v0.14 (May 16), about 191k (Jun 12), about 212–220k (Jul 2026). The latest release I found is v0.20.0 (2026-08-03). All figures come from aggregators or blogs, not GitHub directly. — [StartupFortune](https://startupfortune.com/hermes-agent-crosses-214000-github-stars-as-developers-abandon-commercial-ai-agent-frameworks/); [Hashnode v0.11 deep dive](https://hashnode.com/posts/hermes-agent-v0110-deep-dive-the-open-source-ai-agent-that-hit-105k-stars-in-7-weeks/69eeafeca924ccdc3652c5d6); [OSS Insight](https://ossinsight.io/analyze/NousResearch/hermes-agent); [GitHub PR referencing v0.20.0](https://github.com/NousResearch/hermes-agent/pull/72178)
- One reviewer argues Hermes's innovation is "economic, not technical" (opinion). — [heyuan110 review](https://www.heyuan110.com/posts/ai/2026-04-24-hermes-agent-v010-deep-review/)

### Inferences
- **Lessons to copy:** (1) a hard character cap that errors instead of silently truncating, which forces curation; (2) a frozen snapshot per session, for cache stability and reproducibility; (3) unique-substring patch/remove instead of whole-entry replace; (4) a safety scan on any text that enters a system prompt; (5) staged writes with human approval; (6) memory kept separate from searchable raw history; (7) handoffs as structured rows (summary + metadata + artifacts) rather than transcripts; (8) explicit exit-code semantics for rate limits and provider errors; (9) "write the design decision into every affected card" to compensate for workers not seeing siblings.
- **Things to avoid for Task Harbor:** the global per-user `~/.hermes` scope, since Task Harbor's memory should be per-repo and git-adjacent; the default "return external recall in full up to 100k chars", which is a token sink; background auto-review that writes memory without approval by default; and the personal-assistant surface area (voice, messaging gateways), which is irrelevant to a coding orchestrator.
- Task Harbor's `memory.py` (an 8,000-char cap, a sha256 revision check for optimistic concurrency, snapshotted at run start) already matches the Hermes frozen-snapshot pattern. Its cap is larger than Hermes (about 2k tokens vs about 1.3k).

### Gaps
- I did not verify current star counts, or whether a release after v0.20 exists, on GitHub directly.
- I could not read the remaining ~40k chars of the Kanban docs page (tail truncated).
- I found no independent measurements of Hermes token or time savings. The cache rationale is design intent, not a published measurement.
- The voice-mode details come from a search summary of the overview page, not a dedicated page fetch.

## Coding-agent memory: Claude Code, Codex, Cursor, Devin, Augment, Amp, Factory, Windsurf

### Takeaway
Every major coding agent converged on (a) human-authored, version-controlled instruction files (CLAUDE.md / AGENTS.md / rules) loaded every session, and (b) optional, machine-local, agent-written "memories" treated as a recall aid, not authoritative rules. Both Claude Code and Codex document this split explicitly.

### Cited Findings
- **Claude Code:** CLAUDE.md (you write it; project, user or org scope) is loaded every session. Auto memory (Claude writes it) is "per repository, shared across worktrees" and loads "up to the first 200 lines or 25KB of MEMORY.md". — [Claude Code docs: memory](https://code.claude.com/docs/en/memory)
- Claude Code guidance is to "target under 200 lines per CLAUDE.md file. Longer files consume more context and reduce adherence." Imports "don't reduce its context cost". Path-scoped `.claude/rules/` load only for matching files. — [Claude Code docs: memory](https://code.claude.com/docs/en/memory)
- A gitignored `CLAUDE.local.md` "only exists in the worktree where you created it". The docs suggest importing from the home directory to share across worktrees. — [Claude Code docs: memory](https://code.claude.com/docs/en/memory)
- Claude Code reads `AGENTS.md` when no CLAUDE.md exists (v2.1.277+), or both files with the `claude-md-and-agents-md` setting. Subagents "can also maintain their own auto memory". Subagents that start without project instructions also skip AGENTS.md. — [Claude Code docs: memory](https://code.claude.com/docs/en/memory)
- **Codex:** memories are off by default. They are generated in the background from eligible idle chats, skip short or active sessions, and redact secrets. They are stored at `~/.codex/memories_v2/` (or legacy `memories/`). Flags include `generate_memories`, `use_memories`, `disable_on_external_context` (excludes chats that used MCP or web search), `min_rate_limit_remaining_percent`, and `extract_model`/`consolidation_model`. "Required team guidance should go in AGENTS.md"; memories are "a recall aid". Generation consumes rate-limit quota. — [Codex/ChatGPT docs: Memories](https://learn.chatgpt.com/docs/customization/memories?surface=app)
- **Cognition on Claude Code subagents (June 2025):** their main benefit is keeping investigative work out of the main agent's history. They are typically used for well-defined questions, not writing code, because they lack the main context. — [Cognition: Don't Build Multi-Agents](https://cognition.com/blog/dont-build-multi-agents)

### Inferences
- `disable_on_external_context` in Codex is a direct anti-poisoning control: chats that ingested web or MCP content do not become memory. Task Harbor should adopt the same rule (no lesson candidates from runs whose evidence includes untrusted external content unless a human approves them).
- Because Claude Code auto memory is keyed per repo and shared across worktrees, Task Harbor's parallel Claude Code workers in separate worktrees may **write to the same auto-memory store concurrently**. That creates cross-task contamination outside Task Harbor's control. Consider disabling auto memory for worker subprocesses (env or setting) so the orchestrator's curated memory is the only cross-task channel.
- Since both CLIs read `AGENTS.md`, a single generated AGENTS.md (or CLAUDE.md that imports it) per worktree is the lowest-common-denominator injection point. The alternative is prepending the memory snapshot to the task prompt.

### Gaps
- I did not fetch current 2026 docs for Cursor rules/memories, Devin Knowledge, Augment Context Engine, Sourcegraph Amp, Factory droids or Windsurf memories, because of tool-call budget. From prior knowledge (not re-fetched): Cursor uses `.cursor/rules` (MDC, glob-scoped) and had auto "Memories"; Devin has "Knowledge" entries with trigger descriptions that are auto-suggested and user-approved; Windsurf has auto-generated workspace memories plus rules; Augment sells a hosted semantic code index ("Context Engine", also exposed over MCP); Amp uses AGENTS.md and thread sharing; Factory uses AGENTS.md and org memory for droids. All of these need verification before being cited.
- The exact Claude Code subagent `memory:` frontmatter scopes (user/project/local) are referenced in the docs but were not extracted.

## Memory infrastructure (Letta, Mem0, Zep/Graphiti, LangMem, Cognee, OpenMemory) and benchmarks

### Takeaway
Memory-vendor benchmark numbers on LoCoMo and LongMemEval are contested and not comparable across vendors (different models, judges, category handling). A full-context or plain-file baseline is often competitive. For a single-repo coding orchestrator, the evidence does not justify a vector or graph memory service.

### Cited Findings
- **Zep vs Mem0 dispute:** Zep says Mem0 misconfigured Zep on LoCoMo (Zep correctly configured: about 84% vs the ~66% Mem0 reported). Mem0 counters that Zep excluded adversarial Category 5 from the denominator while keeping its correct answers. A recomputation reportedly gives 58.44% vs Zep's 75.14%. — [Zep blog: "Lies, damn lies, statistics"](https://blog.getzep.com/lies-damn-lies-statistics-is-mem0-really-sota-in-agent-memory/); [Atlan comparison](https://atlan.com/know/zep-vs-mem0/)
- 2026 self-reported figures: Mem0 claims 92.5% on LoCoMo, 94.4% on LongMemEval and 64.1% on BEAM-1M (other Mem0 pages give 91.6 and 93.4). Zep claims 94.7% on LoCoMo. A Zep comparison lists 80.32% at 189ms. Context footprint: Zep about 1.6K tokens on LongMemEval, Mem0 about 6.9K. These are vendor claims with different setups. — [Mem0: AI memory benchmarks](https://mem0.ai/blog/ai-memory-benchmarks); [Atlan](https://atlan.com/know/zep-vs-mem0/)
- In Mem0's own earlier results table, a plain full-context baseline scored about 73% vs about 68% for Mem0's best variant (search-summary claim). — [Atlan](https://atlan.com/know/zep-vs-mem0/)
- A Towards AI piece argues a folder of text files can beat these memory layers (opinion; paywalled). — [Towards AI](https://pub.towardsai.net/mem0-vs-zep-vs-letta-a-folder-of-text-files-shouldnt-beat-the-61k-star-memory-layer-9d7e65c5799c)
- The independent `memtrust` harness runs LongMemEval and LoCoMo against several providers with raw logs. Its README notes each vendor "leads with a different accuracy number, on a different benchmark, measured a different way". I found no results from it. — [memtrust on mcpservers.org](https://mcpservers.org/servers/rudrendupaul/memtrust)

### Inferences
- LoCoMo and LongMemEval measure conversational personal memory (chat-history QA), not coding-task knowledge such as conventions, flaky tests or build quirks. Their relevance to Task Harbor is low.
- Task Harbor's keyword-scored `recall.py` (top 5 approved lessons) is a reasonable baseline. Upgrade to SQLite FTS5/BM25 (as Hermes does) before considering embeddings.

### Gaps
- I did not fetch Letta (MemGPT core/archival memory, sleep-time agents, memory blocks), LangMem, Cognee or OpenMemory MCP docs this session. From prior knowledge (not re-fetched): Letta exposes editable "memory blocks" in-context plus archival memory; OpenMemory MCP is Mem0's local MCP memory server. These need verification.
- I found no independent 2026 cost or latency study of memory layers for coding agents.

## Context engineering research: when sharing context helps vs hurts; measured overhead

### Takeaway
Multi-agent runs cost about 15x the tokens of chat (vs about 4x for a single agent). Anthropic itself says shared-context, high-dependency work such as most coding is a poor fit. Pass references to artifacts in external storage instead of transcripts, and keep prompt prefixes stable so caching works.

### Cited Findings
- "agents typically use about 4× more tokens than chat interactions, and multi-agent systems use about 15× more tokens than chats." "Token usage by itself explains 80% of the variance" on BrowseComp. Multi-agent beat single-agent Opus 4 "by 90.2%" on an internal research eval. — [Anthropic: multi-agent research system](https://www.anthropic.com/engineering/multi-agent-research-system)
- Domains needing shared context or many inter-agent dependencies are "not a good fit for multi-agent systems today"; "most coding tasks involve fewer truly parallelizable tasks than research." — [Anthropic: multi-agent research system](https://www.anthropic.com/engineering/multi-agent-research-system)
- Subagents "call tools to store their work in external systems" and pass lightweight references, which avoids the "telephone game". The lead saves its plan to memory because a context over 200,000 tokens is truncated. — [Anthropic: multi-agent research system](https://www.anthropic.com/engineering/multi-agent-research-system)
- **Cognition (2025-06-12):** "share full agent traces, not just individual messages"; "actions carry implicit decisions". In the Flappy Bird example, parallel subagents built a Mario-style background and a mismatched bird. Default to a single-threaded linear agent and add a compression model for long tasks. — [Cognition: Don't Build Multi-Agents](https://cognition.com/blog/dont-build-multi-agents)
- **Manus:** "KV-cache hit rate is the single most important metric for a production-stage AI agent". Cached input costs $0.30/MTok vs $3/MTok uncached on Claude Sonnet. Keep the prefix stable (no timestamps at the start), keep context append-only, and keep serialization deterministic. Use "the file system as the ultimate context", and make compression restorable. — [Manus: Context Engineering lessons](https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus)
- Hermes freezes memory per session specifically to preserve the prefix cache. — [Hermes docs: Memory](https://hermes-agent.nousresearch.com/docs/user-guide/features/memory)

### Inferences
- **Sharing context helps** when subtasks are read-only or independent (research, investigation, review) and results come back as compact references. **It hurts** (or under-sharing hurts) when parallel writers make implicit design decisions. Task Harbor's worktree isolation contains file conflicts, but not *decision* conflicts. Each worker needs the plan, the contract and the cross-cutting decisions, not sibling transcripts. This is the Hermes "record decisions in every affected card" rule.
- To keep caching effective across many subprocesses: put the stable memory snapshot and instructions first and byte-identical for all workers in a run, and put task-specific content last.

### Gaps
- I did not re-fetch Anthropic's "Effective context engineering for AI agents" (Sept 2025). From prior knowledge it covers just-in-time retrieval, compaction, structured note-taking and sub-agent architectures that return condensed summaries (often 1–2k tokens). It needs re-verification before being cited.
- I found no published measurement of multi-agent token multipliers specifically for coding (as opposed to research) tasks.
- Anthropic prompt-caching pricing (cache reads at about 0.1x base input, writes at 1.25x for a 5-minute TTL) is prior knowledge, not re-fetched this session.

## Handoff and interop protocols: MCP, ACP, A2A, AGENTS.md

### Takeaway
For a local orchestrator that runs CLIs as subprocesses, AGENTS.md (an instruction file both CLIs read) and optionally ACP (a JSON-RPC-over-stdio agent control channel with Codex and Claude adapters) matter most. MCP matters only if Task Harbor exposes its memory or board as tools. A2A (remote agent-to-agent over HTTP) is mostly irrelevant locally.

### Cited Findings
- ACP was introduced by Zed with Gemini CLI as the first integration. Zed open-sourced `codex-acp`, which speaks over stdio and bridges codex-rs. Zed's Claude Code support wraps the Claude Code SDK into ACP JSON-RPC. Zed says it is shifting from building adapters to community protocol work. — [Zed: ACP](https://zed.dev/acp); [Zed: Codex is live](https://zed.dev/blog/codex-is-live-in-zed); [Zed: Claude Code via ACP](https://zed.dev/blog/claude-code-via-acp); [Zed: ACP progress report](https://zed.dev/blog/acp-progress-report)
- Anthropic has not adopted ACP natively, so Claude Code relies on bridge adapters (third-party claim). — [Morph: What is ACP](https://www.morphllm.com/agent-client-protocol)
- Claude Code reads AGENTS.md natively as of v2.1.277. — [Claude Code docs: memory](https://code.claude.com/docs/en/memory)

### Inferences
- An MCP server exposing `recall_lessons`, `propose_lesson` and `complete_task(summary, metadata, artifacts)` would let both CLIs write structured handoffs like Hermes `kanban_complete`. It would also give Task Harbor a validation chokepoint for scanning and approval.

### Gaps
- I did not verify A2A's or AGENTS.md's 2026 governance status (Linux Foundation / Agentic AI Foundation stewardship). Searches returned nothing.

## Failure modes and recommended architecture for Task Harbor

### Takeaway
The main risks are stale memory, poisoning via ingested content, secret leakage, cross-worktree contamination and contradictions. The documented mitigations converge on caps, human approval, provenance, scanning and frozen snapshots. Task Harbor should keep its three-tier design and add provenance, scanning, staleness and a structured handoff tool, not a vector database.

### Cited Findings
- **Poisoning and injection:** Hermes scans entries for injection, exfiltration and backdoor patterns and invisible Unicode before they enter the prompt. — [Hermes docs: Memory](https://hermes-agent.nousresearch.com/docs/user-guide/features/memory). Codex excludes MCP- or web-touched chats from memory generation. — [Codex docs: Memories](https://learn.chatgpt.com/docs/customization/memories?surface=app)
- **Secrets:** Codex redacts secrets but warns users to review memory files before sharing. — [Codex docs](https://learn.chatgpt.com/docs/customization/memories?surface=app)
- **Contradictions and lost facts:** Hermes removed `replace` because it wiped facts, and uses unique-substring patch. — [Hermes docs: Memory](https://hermes-agent.nousresearch.com/docs/user-guide/features/memory)
- **Staleness:** Hermes's frozen snapshot means in-session writes are invisible until the next session (a deliberate trade-off). — [Hermes docs](https://hermes-agent.nousresearch.com/docs/user-guide/features/memory)
- **Authority:** both Codex and Claude Code say required rules belong in checked-in instruction files, with memory only as a recall aid. — [Codex docs](https://learn.chatgpt.com/docs/customization/memories?surface=app); [Claude Code docs](https://code.claude.com/docs/en/memory)
- **Task Harbor today** (local code read): `opus_manager/memory.py` holds operator-owned `project-memory.md` with an 8,000-char cap and a sha256 revision check under a lock, stored under a git-excluded `.manager`. `opus_manager/recall.py` keeps approved lessons in `memory-lessons.json` with keyword scoring and `RECALL_LIMIT = 5`, archived flags and a symlink guard. `opus_manager/handoff.py` builds a version-1 packet with plan, contract, project_memory, recalled_lessons, qa_evidence, next_action and working-tree status. — local files in `opus_manager/`

### Inferences (recommended architecture)
1. **Tier 0, instructions (authoritative, checked in):** the repo's AGENTS.md/CLAUDE.md, untouched by Task Harbor.
2. **Tier 1, project memory (operator-owned, bounded, frozen per run):** keep `project-memory.md`. Snapshot it into `state.json` with its revision hash at run start (as now) and inject it byte-identically as the first block of every worker prompt, for cache hits and reproducibility. Consider tightening to about 4–6k chars and showing a usage header, as Hermes does.
3. **Tier 2, lessons (agent-proposed, human-approved, retrieved per task):** keep the approve-before-use flow. Add provenance (run_id, task_id, commit, source type), a `last_verified_commit`/`expires` or "touches paths" field for staleness, and injection, secret and invisible-Unicode scanning on proposal. Do not accept candidates from runs that ingested web or MCP content without an explicit flag. Move scoring to SQLite FTS5/BM25 when the lesson count grows. Keep top-k ≤ 5 and a char budget.
4. **Tier 3, run evidence (unbounded, searchable, never auto-injected):** state.json, QA logs and transcripts stay on disk and are searched on demand (Hermes `session_search` analog), passed as file paths, not contents (Anthropic and Manus "references, not transcripts").
5. **Handoffs:** standardize every worker's exit on a structured completion record (summary, changed files, verification, decisions, artifacts), like Hermes `kanban_complete`. Write it into state.json and propagate "decisions" into dependent tasks' prompts, so parallel worktrees do not diverge (Cognition's implicit-decisions problem).
6. **Isolation:** disable Claude Code auto memory and Codex memories for worker subprocesses, so all cross-task memory flows through Task Harbor's approved channel. This avoids concurrent writes to shared per-repo stores.
7. **Cost posture:** stay mostly single-agent per task. Use parallelism only for independent backlog items, and use a cheaper model for review and lesson extraction (as Hermes routes background review). Expect multi-agent token spend to scale with worker count; Anthropic's 15x figure is the upper reference.
8. **Skip for now:** vector or graph memory services (Mem0, Zep, Letta) and A2A. Their benchmarks target chat memory and are disputed.

### Gaps
- I found no empirical study quantifying how much curated memory reduces time or tokens on coding tasks. The recommendation rests on design rationale (caching, bounded context) rather than measured coding-agent results.
- I did not verify the exact environment variables or settings to disable Claude Code auto memory or Codex memories per subprocess. Check the current CLI docs.
