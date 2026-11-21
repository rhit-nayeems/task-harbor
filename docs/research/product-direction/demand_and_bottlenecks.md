# Demand and bottlenecks for ticket-to-PR coding-agent orchestration (research as of 2026-11-21)

Scope note: this extends `docs/research/2026-11-19-product-direction.md` (2026-11-19). That doc already cites Stack Overflow 2026 trust data, Chen & Stratton (Jellyfish), NBER w35275, DORA, METR, GitLab/Harris, Menlo, Stripe Minions, Ramp Inspect, Blink, Jellyfish Shipmate. Below, those are only re-cited where I verified or extracted new numbers. Labels: **[measured]** = observational/experimental data; **[survey]** = self-report; **[vendor]** = vendor claim or vendor docs; **[secondary]** = blog/aggregator, not verified against primary.

## 1. Measured bottlenecks after agent adoption

### Takeaway
The best 2026 evidence converges: agents raise code/PR volume 24–44%, but final output (issues/epics resolved) rises far less, and the binding constraint is human code review (longer queue wait, longer active review, more change requests). Agent PRs also wait much longer to get picked up by a reviewer than human PRs. Underspecified tickets are a second measured constraint: agents rarely ask clarifying questions unless prompted, and asking recovers much of the lost success.

### Cited Findings
**Review is the bottleneck (firm-level, causal designs)**
- [measured] Chen & Stratton, *AI in the Firm: Bottlenecks in Software Production*, current version dated Nov 19, 2026 (first Jan 7, 2026): 445M work events, 720,542 workers, 655 firms, Jan 2021–Aug 2026; staggered diff-in-diff on firm adoption timing. 12 months after adoption, coding **agents** add +44.0% lines of code, +36.0% commits, +35.7% PRs opened (on top of assistant effects of +30.4% LOC, +16.8% commits, +20.9% PRs). — [Chen & Stratton PDF](https://fion.ac/jellyfish.pdf)
- [measured] Same paper: final output effects are much smaller. Agents: +13.7% Jira issues resolved (borderline significant), +18.0% epics; assistants: −1.5% issues, +3.4% epics. No detectable change in predicted issue size. No significant employment effect (agents −2.6%, rules out below −15.6%). — [Chen & Stratton PDF](https://fion.ac/jellyfish.pdf)
- [measured] Same paper: after agent adoption, time from review submission to merge **+56.1%**; time waiting in backlog before review **+59.9%**; time in active review **+58.5%**; share of changes with ≥1 review comment +13.1%; comments per change +38.6%. 79.1% of firms adopted AI code-review tools but the overwhelming majority of reviews/comments are still human-written. — [Chen & Stratton PDF](https://fion.ac/jellyfish.pdf)
- [measured] Same paper, structural model: agents raise coding productivity +73.7% but slightly *lower* review productivity (−7.0%); firms shift labor from coding (−22.7%) to review (+43.4%). Reviews are mostly done by familiar reviewers (82.8% vs 17.2% if random), senior code mostly reviewed by seniors (75.7%), so review capacity is not fungible. Engineers spend only 30–40% of time writing code. Simulation: if review productivity stays fixed, output +57.8% by 2031 then plateaus; if review keeps pace, +341.4%. — [Chen & Stratton PDF](https://fion.ac/jellyfish.pdf)
- Version conflict: an Oct 11, 2026 Forkast write-up of an earlier version reports 718 firms / 725k workers, code +30%, review time +49% (+3.45 days), revision-required share "nearly doubled," 14% more workers pulled into review, ~23% of review comments AI-generated. These differ from the Nov 19 version; use the current PDF numbers. — [Forkast (AI-written summary)](https://forkast.news/ai-coding-agents-write-30-more-code-and-resolve-zero-additional-issues-harvard-study-finds/)
- [measured] Microsoft internal study (Murphy-Hill, Butler, Savelieva; arXiv July 1, 2026) of the early-2026 rollout of Claude Code and Copilot CLI: adopters merged ~24% more PRs (range +14.5% to +33.7%) over ~4 months; placebo test on shifted rollout date showed no effect; merge rate roughly flat, revert rate declined; AI-authored PRs took ~20% longer to merge after first human review (22% longer overall after the mandate). Copilot CLI users saw ~2.2x the lift of Claude Code users (per TechRepublic). — [arXiv 2607.01418](https://arxiv.org/abs/2607.01418); [TechRepublic](https://www.techrepublic.com/article/news-ai-coding-agents-microsoft-pull-requests/) (fetch blocked; via search summary)

**Agent PRs wait longest for a reviewer (pickup)**
- [measured, vendor dataset] LinearB 2026 Benchmarks (8.1M+ PRs, 4,800 teams, 163,820 contributors, 42 countries; correlational): P75 **pickup time** agentic AI PRs 17.6h vs AI-assisted 8.3h vs unassisted 3.4h (~5.2x); P75 review time 6.4h / 3.2h / 4.2h. Median PR size agentic 89 lines vs unassisted 26 (P75 293 vs 157). — [LinearB](https://linearb.io/library/ai-in-software-development)
- [measured, vendor dataset] LinearB: AI PRs merged within 30 days 32.7% vs 84.4% unassisted; elite-tier acceptance >95% manual vs just above 71% AI; AI PR acceptance above 60% "difficult" for most teams. 44.7% of orgs don't formally measure AI impact; 76.1% of leaders report productivity gains based on adoption signals, not delivery data. Reviewer confidence in AI code: only 6.4% "extremely confident," 39.4% somewhat, 33% neutral, 19.1% somewhat unconfident. — [LinearB](https://linearb.io/library/ai-in-software-development)

**Underspecified tickets / context gathering**
- [measured, benchmark] Ambig-SWE (CMU; ICLR 2026): on underspecified SWE-bench Verified variants, interaction improves resolution by up to 74% over non-interactive; with interaction, Claude Sonnet 4 recovers 89% of fully-specified performance (Sonnet 3.5/Haiku 3.5 up to 80%, Llama 3.1 70B 54%). Without explicit prompting, models almost never ask; best detection accuracy of underspecification: Sonnet 4 0.89, Sonnet 3.5 0.84, Haiku 3.5 0.63 (FNR 0.66), Qwen 3 Coder 0.50 (never asks). — [Ambig-SWE v3](https://arxiv.org/html/2502.13069v3)
- [measured, benchmark] CLARITI (arXiv 2604.14624): an 8B clarification module matches GPT-5's resolution rate on underspecified issues while asking 41% fewer questions. "Ask or Assume?" (arXiv 2603.26233) notes agents are optimized for autonomous execution though humans resolve underspecification by asking. — [CLARITI](https://arxiv.org/html/2604.14624); [Ask or Assume](https://www.alphaxiv.org/abs/2603.26233.md) (via search summary)
- [survey] LinearB 2026 AI leadership survey: 64.5% do not agree their internal data is AI-ready; only 30.5% strongly agree a clear AI usage policy exists. — [LinearB](https://linearb.io/library/ai-in-software-development)

**CI / test failures as a merge blocker**
- [measured] Failed agentic PRs study (arXiv 2601.15195, Jan 2026; ~33k agent PRs from AIDev): among rejected PRs analyzed (~562–600), CI/test failure = 17%, incorrect/incomplete implementation 5%, duplicate PRs 23%, unwanted features 4%, reviewer-level abandonment/stale-bot closure 38%, agent-level (ignoring reviewer instructions, license) 2%. — [arXiv 2601.15195](https://www.alphaxiv.org/abs/2601.15195)

### Inferences
- For Task Harbor the highest-leverage target is reviewer pickup and review effort per accepted change, not generation throughput. A tool that only increases agent PR count likely worsens the measured bottleneck.
- Because review capacity is tied to familiar/senior reviewers, routing the review packet to the right owner and making it fast to read is plausibly worth more than a generic summary.
- Abandonment (38%) and duplicates (23%) dominate rejection, more than code defects. That points at intake/dedup and follow-through (someone owns the PR), which an orchestrator controlling the backlog can address directly.
- A plan step that detects underspecification and asks one targeted question is backed by benchmark evidence; it must be explicitly engineered because models won't do it by default.

### Gaps
- No 2026 measurement found that isolates "babysitting" minutes (active supervision time) per agent task in production; METR's 2026 follow-up (in the existing doc) says current speedup evidence is weak.
- No quantified data on flaky CI specifically for agent runs (only "CI/test failure" as rejection reason).
- Did not obtain DORA 2026 or Atlassian State of DevEx 2026 quantitative figures this session.

## 2. Enterprise vs startup requirements

### Takeaway
Enterprise requirements are consistent across vendor docs: SSO/SCIM, audit logs to SIEM, sandboxed/VPC or self-hosted execution, data/training policy, spend limits and per-user cost attribution, approved models via gateways. These are now table stakes offered by labs themselves (e.g., Claude Code managed settings, gateways, analytics APIs). Startup-side evidence is thinner and mostly qualitative; cost is a declining concern for decision-makers.

### Cited Findings
- [vendor] Claude Code enterprise cost/governance surface: per-user spend limits at org/group/member level, spend report CSV, Enterprise Analytics API per-user cost, OpenTelemetry export of per-user token/cost metrics, self-hosted "Claude apps gateway" with per-user attribution and spend caps, LLM-gateway (LiteLLM) option, managed-settings `modelPricing` to report at contracted rates, data-residency pricing at 1.1x. — [Claude Code costs docs](https://code.claude.com/docs/en/costs)
- [secondary] Enterprise comparison guides list SOC 2 Type II, SAML SSO + SCIM, admin controls, audit logs, training-data policy, VPC/self-hosted deployment, support SLAs; another lists SSO, SIEM-connected audit logging and sandbox isolation for agent execution as non-negotiable. Several vendors gate SSO/VPC/RBAC/OTel behind enterprise tiers (e.g., Cline Enterprise). — [Northflank deployment guide](https://northflank.com/blog/enterprise-ai-coding-agent-deployment); [Northflank remote envs](https://northflank.com/blog/enterprise-ai-remote-coding-environments); [MarkTechPost IP indemnity/data residency comparison](https://www.marktechpost.com/2026/09/26/ai-coding-agents-for-enterprise-ip-indemnity-data-residency-and-500-seat-cost-compared/)
- [secondary, unverified] A Coder-sourced 2026 claim: 70% of companies deploy coding agents on infrastructure not designed for them; 61% of engineering teams already run coding agents; self-hosted is becoming baseline for regulated industries. Not verified against the original report. — [Northflank citing Coder](https://northflank.com/blog/enterprise-ai-coding-agent-deployment)
- [survey] Stack Overflow April 2026 pulse (n≈1,100): 60% block agents from making unapproved system changes; strong agreement that security is a barrier fell 56%→44%, accuracy 57%→47%, cost 53%→38%; 75% of executives and 65% of engineering managers disagree that cost is a barrier. — [Stack Overflow blog, May 27 2026](https://stackoverflow.blog/2026/05/27/agents-on-a-leash-agentic-ai-remains-mostly-monitored-at-work)
- [survey] Same pulse: 68% prefer predictable single-agent setups over multi-agent; 69% use a single agent, 17% multiple specialized, 16% coordinated. Daily agent use 37% (2025: 14%); any use 59% (2025: 31%). Daily use highest in fintech (55%). — [Stack Overflow blog](https://stackoverflow.blog/2026/05/27/agents-on-a-leash-agentic-ai-remains-mostly-monitored-at-work)

### Inferences
- An enterprise buyer will expect Harbor to inherit, not replace, the lab's governance (model approval, gateways, OTel, spend caps). Harbor's enterprise value is per-task audit (who requested, what revision tested, who approved) and cost per ticket, which lab dashboards report per user, not per work item.
- "Predictable single agent" preference (68%) favors Harbor's serial plan→implement→QA pipeline over multi-agent swarms as the default framing.
- Startup requirement data (setup time, price sensitivity) is weak; the pulse suggests cost is not the leading barrier for managers, so speed-to-first-accepted-PR is likely the better startup pitch than price.

### Gaps
- No primary 2026 survey found that ranks enterprise requirements for background coding agents specifically.
- No reliable data on startup setup-time tolerance or willingness to pay for orchestration layers.

## 3. Budgeting and pricing

### Takeaway
2026 saw a broad shift from flat seats to seat + metered usage (GitHub AI Credits, OpenAI Codex token billing, Claude Enterprise seat + usage). Typical enterprise Claude Code spend is ~$150–250/dev/month. Per-task pricing exists (Devin ACUs, Copilot Cowork task tiers) but per-task costs vary 10x+ by task difficulty. Coding is the largest enterprise AI application category by spend.

### Cited Findings
- [vendor] Claude Code: enterprise average ~$13 per developer per active day, $150–250 per developer per month; 90% of users below $30 per active day. Agent teams use ~7x the tokens of standard sessions in plan mode. Teams/Enterprise seats have rolling 5-hour and weekly allowances, with usage credits beyond. — [Claude Code costs docs](https://code.claude.com/docs/en/costs)
- [vendor] GitHub announced Copilot moving to usage-based billing with monthly GitHub AI Credits replacing premium requests; monthly Pro/Pro+ migrated June 1, 2026. — [GitHub blog, May 1 2026](https://github.blog/2026-05-01-github-copilot-is-moving-to-usage-based-billing/)
- [secondary] Reports that OpenAI moved Codex to token-based billing Apr 23, 2026 and Claude Enterprise moved to seat ($20/mo, 20-seat min reported) + usage at API rates in Apr 2026. — [getdx pricing guide](https://getdx.com/blog/ai-coding-assistant-pricing/); [beri.net comparison](https://www.beri.net/article/ai-coding-agent-pricing-claude-code-vs-codex-vs-github-copilot-cost-per-developer-2026)
- [secondary, conflicting] Devin ACU ≈ 15 min of active compute at ~$2.00–2.25/ACU; reported plans conflict ($500/mo for 250 ACUs listed as both "Team" and "Starter"). Complex refactor reported at $11–45 per task. — [usagebar](https://usagebar.com/blog/devin-pricing-and-rate-limits); [Orb pricing atlas](https://www.withorb.com/pricing-atlas/devin); [dev.to review](https://dev.to/jovan_chan_9500711396d4e6/devin-20-review-2026-the-500-ai-engineer-is-now-20-and-bundled-with-windsurf-2h2e)
- [secondary] Microsoft Copilot Cowork per-task credits: Light ~$1–3, Medium ~$4–7, Heavy $7+. — [beri.net](https://www.beri.net/article/microsoft-copilot-cowork-usage-based-pricing-enterprise-ai-budget-2026)
- [market estimate, investor-authored] Menlo Ventures (Nov 3, 2026): enterprise AI spend ~$176.8B through Sep 2026; enterprise AI coding market $34.0B in 2026 (from $4.4B in 2025); Claude Code + Codex = $24.0B (70%); independents grew 2.9x to $10.1B. Menlo is an Anthropic investor; model built from ~400-respondent survey plus filings. — [Menlo report PDF](https://menlovc.com/wp-content/uploads/2026/11/menlo_ventures_enterprise_ai_report-2026-110326.pdf); [HPCwire summary](https://www.hpcwire.com/aiwire/2026/11/03/menlo-venturest-enterprise-ai-spending-hits-177b-up-5-4x-in-one-year-as-agents-take-over/)

### Inferences
- Since buyers already pay labs for tokens, Harbor charging per token would double-meter. A per-accepted-change or per-repo/team platform fee aligned to the bottleneck (reviewed, accepted work) is more defensible; Harbor should at minimum report cost per ticket including failed attempts.
- Lab-native agents capture most spend (70% by Menlo's estimate), so an orchestrator must sit on top of them (BYO subscription/API key) rather than compete on model access.

### Gaps
- No primary data on what share of engineering budgets goes to orchestration layers versus model vendors.
- Official Devin and Copilot cloud-agent per-session costs not verified against vendor pricing pages.

## 4. Share of tickets realistically agent-completable

### Takeaway
Benchmarks are near saturation at the top (vendor-reported SWE-bench Pro ~80–90% in late 2026, but standardized/open-weights scores lower), while real-world agent PR merge rates sit around 45–75% depending on agent, dataset and window, versus ~84–86% for human PRs. Completable work clusters in docs, CI/build, dependencies, tests, typos; feature implementation and cross-module work merges far less.

### Cited Findings
- [secondary/vendor-reported] SWE-bench Pro: BenchLM (Oct 27, 2026) lists Claude Opus 5.5 at 89.9% (labelled vendor-reported by Morphllm), Sonnet 5.5 81.3%; other aggregators list different leaders (Gemini 3 Pro 84.8% on Sep 10, 2026). Best open-weights on Scale's board reported as 62.5%. Sources conflict; Scale's official board not snapshot this session. — [BenchLM](https://benchlm.ai/benchmarks/swe-bench-pro); [Morphllm](https://www.morphllm.com/swe-bench-pro); [Scale leaderboard](https://labs.scale.com/leaderboard/swe_bench_pro_public)
- [measured] Polytechnique Montréal (arXiv 2607.21832, Jul 2026; AIDev, Python repos >100 stars, data to Nov 2025): 220,612 closed PRs incl. 9,428 agentic. Raw merge rates: Codex 90.0% (n=6,057), Claude Code 75.8% (n=219), Copilot 69.4%, Cursor 53.8%, Devin 37.8%; repo-adjusted GLMM: Claude Code 84.3%, Codex 73.5%, Cursor 63.9%, Copilot 59.6%, Devin 43.0%. Overall agentic ~64–68% per quarter vs humans ~84–86%, no significant improvement across quarters. Highest-merging tasks: GitHub Actions, CI/build, dependencies, docs, typos (≥0.80); lowest: LLM integration, model evaluation, JSON templates. Defect proneness comparable or lower than human PRs. — [arXiv 2607.21832](https://arxiv.org/html/2607.21832v1)
- [measured] arXiv 2601.15195 (~33k agent PRs): overall merge 71.48%; Codex 82.59%, Copilot 43.04%; by task: docs 84%, CI 79%, build 74%, bug fix 64%, performance 55%. — [arXiv 2601.15195](https://www.alphaxiv.org/abs/2601.15195)
- [measured, vendor dataset] LinearB: AI PRs merged within 30 days 32.7% vs 84.4% unassisted (different denominator/window from the academic studies). — [LinearB](https://linearb.io/library/ai-in-software-development)
- [measured] Microsoft: merge rate roughly unchanged after CLI agent adoption while merged PR count rose ~24%. — [arXiv 2607.01418](https://arxiv.org/abs/2607.01418)
- [vendor, from existing doc] Stripe Minions >1,300 agent-produced human-reviewed PRs merged weekly (Feb 2026). — [Stripe](https://stripe.dev/blog/minions-stripes-one-shot-end-to-end-coding-agents-part-2)

### Inferences
- Public GitHub agent PRs are selection-biased toward tasks developers chose to delegate; a merge rate of ~65–75% is an upper-ish bound for "selected, small, well-scoped" work, not for a random backlog ticket.
- Harbor's eligibility classifier (which tickets to auto-dispatch) is a product feature: start with docs/CI/deps/tests/small bug fixes where 75–85% merge rates are observed.
- Benchmark scores near 90% do not translate; repository-level merge rates did not improve significantly across 2025 quarters despite model gains, suggesting the limit is review/acceptance, not raw capability.

### Gaps
- No 2026 primary disclosure found of merge rates for Copilot cloud agent, Codex cloud, or Devin on private enterprise repos.
- No study measuring share of a team's *entire* backlog that is agent-completable (all studies condition on tasks already delegated).

## 5. Recurring failure modes and complaints

### Takeaway
Complaints center on review fatigue, "almost right" output, supervision exhaustion, accountability without authorship, scope creep (editing unwanted files), and abandoned/duplicate PRs. Practitioners recommend backpressure (cap PRs in review), one agent per task, and plan-first workflows.

### Cited Findings
- [measured] Rejection reasons: abandonment/stale closure 38%, duplicates 23%, CI/test failure 17%, incomplete implementation 5%, unwanted features 4%, ignoring reviewer instructions/license 2%. — [arXiv 2601.15195](https://www.alphaxiv.org/abs/2601.15195)
- [measured, qualitative examples] Maintainers repeatedly asking agents to revert unwanted file edits (Devin PR); Codex PR closed after ~5 weeks with the developer noting heavy manual fixing on UI. — [arXiv 2607.21832](https://arxiv.org/html/2607.21832v1)
- [survey, 2025] Stack Overflow 2025: 66% cite "almost right, but not quite" AI solutions; 45% say debugging AI code takes longer; only 17% of agent users see team collaboration improve. — [The Register, Jul 2025](https://www.theregister.com/2025/07/29/coders_are_using_ai_tools/); [Stack Overflow 2025 results](https://stackoverflow.blog/2025/12/29/developers-remain-willing-but-reluctant-to-use-ai-the-2025-developer-survey-results-are-here/?cb=1)
- [survey, 2026] 63% rarely or never let agents run fully on autopilot. — [Stack Overflow pulse](https://stackoverflow.blog/2026/05/27/agents-on-a-leash-agentic-ai-remains-mostly-monitored-at-work)
- [qualitative, HN 2026] "The human-in-the-loop is tired" (pydantic.dev) thread: supervision fatigue from juggling parallel agent sessions, slot-machine retry loops, hard-to-debug agent code, accountability without authorship ("human on the hook"), preference for one agent per task with plan-first and step review, desire to choose delegation case by case. — [HN 48942000](https://news.ycombinator.com/item?id=48942000)
- [qualitative, HN 2026] Threads on agents generating "more code, not more software": reviewers describe 10x review volume, review fatigue becoming "theater," babysitting not being free, and suggest capping ~3 PRs in review at once; exhaustion attributed to agents improvising differently on every task. — [HN 50059523](https://news.ycombinator.com/item?id=50059523); [HN 47467922](https://news.ycombinator.com/item?id=47467922); [HN 47327559](https://news.ycombinator.com/item?id=47327559) (via search summary, not individually fetched)

### Inferences
- Harbor features that map directly to complaints: WIP limit on PRs awaiting review (backpressure), duplicate detection against open PRs/tickets, scope guard (diff limited to planned files, flag out-of-plan edits), deterministic per-repo recipes to reduce "improvisation," and an owner/stale timer so PRs don't get abandoned.
- "Accountability without authorship" suggests the review packet must let the human defend the change (acceptance criteria → test evidence mapping), not just summarize it.

### Gaps
- Did not fetch r/ExperiencedDevs threads directly; Reddit evidence is absent from these notes.
- No quantified frequency of specific complaints in 2026 (the 2026 full Stack Overflow survey's agent-frustration breakdown was not located).

## 6. What "minimal handoff, human intervenes only when they want" maps to, and where teams insist on gates

### Takeaway
The job is "get small, well-scoped changes accepted with less human attention," not "full autonomy." Developers overwhelmingly keep humans at system-change approval and merge; trust is granted when output is easy to verify. The gates teams insist on are: starting work (what/which repo), unapproved system changes, and merge/review. Clarification of ambiguous scope is a gate the agent should raise, not the human.

### Cited Findings
- [survey] 60% block agents from unapproved system changes; 63% rarely/never allow full autopilot; 68% prefer predictable single-agent setups. — [Stack Overflow pulse 2026](https://stackoverflow.blog/2026/05/27/agents-on-a-leash-agentic-ai-remains-mostly-monitored-at-work)
- [measured] Even with 79.1% of firms adopting AI review tools, humans write the overwhelming majority of reviews; review remains the binding human gate. — [Chen & Stratton PDF](https://fion.ac/jellyfish.pdf)
- [measured] Agents need prompting to ask clarifying questions; doing so recovers up to 89% of fully-specified performance. — [Ambig-SWE](https://arxiv.org/html/2502.13069v3)
- [vendor] Claude Code guidance itself recommends plan mode with human approval before implementation for complex tasks, and giving verification targets (tests, expected output) so the agent can self-verify. — [Claude Code costs docs](https://code.claude.com/docs/en/costs)
- [qualitative] HN commenters want per-task choice of how much to delegate and to stay engaged on one task at a time. — [HN 48942000](https://news.ycombinator.com/item?id=48942000)

### Inferences
- "Human intervenes only when they want" should be implemented as: default-autonomous between gates, with mandatory gates at (a) dispatch/scope confirmation when acceptance criteria are missing or ambiguous, (b) any action outside the worktree/sandbox, (c) merge to a shared branch via existing repo policy. Everything else (setup, tests, retries, QA) runs unattended with an always-available stop/takeover.
- The measurable promise should be "reviewer minutes per accepted change" and "pickup latency," aligning with the measured bottlenecks (pickup 5x slower for agent PRs; +56% submit-to-merge time).

### Gaps
- No direct survey data on which specific pipeline stages teams want gated (e.g., plan approval vs QA approval) beyond system changes and full autopilot.
