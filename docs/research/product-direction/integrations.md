# Workflow-app integrations for an AI engineering-agent tool (Task Harbor), as of 2026-11-21

Scope: which workflow apps a local-first agent orchestrator must integrate with to serve startups and enterprises, which of them have agent-native APIs/MCP servers, how competitors prioritize, minimal viable sets, event-driven handoff for a local tool, and governance. Task Harbor baseline: imports issues from GitHub, Linear and other trackers via URL; opens GitHub draft PRs via `gh`.

Research note: around 22 search/fetch calls. Several adoption numbers come from secondary aggregators and are flagged. Two primary pages could not be fetched: the Cursor Automations doc (404 on the .md URL) and JetBrains' issue-tracker posts (403).

## Adoption by segment (trackers, code hosts, chat, docs, observability/incident, CI)

### Takeaway
GitHub is close to universal (about 81% usage). Jira is the clear #2 and is heavier among professionals and large companies (52% of professional devs). Linear is small overall (about 4%) but nearly ties Jira at companies of 50 or fewer people. Confluence leads docs, with Notion second. Slack dominates chat among engineers, while Teams has the far larger user base in enterprises overall. Grafana, Datadog and Sentry are each used by roughly 15–25% of engineers.

### Cited Findings
- Stack Overflow 2025, "code documentation and collaboration tools", past-year usage, all respondents vs professional developers: GitHub 81.1% / 80.5%; Jira 46.4% / 52.1%; GitLab 35.6% / 36.7%; Confluence 32.8% / 36.5%; Azure DevOps 16.6% / 18.6%; Notion 16.5% / 17.2%; Linear 3.7% / 4.1% — [Stack Overflow 2025 Technology](https://survey.stackoverflow.co/2025/technology/)
- In SO 2025, GitHub replaced Jira as the most *desired* collaboration tool — [Stack Overflow 2025 Technology](https://survey.stackoverflow.co/2025/technology/)
- SO 2025's Slack figure (15.7% all, 16.8% pro) is for *community platforms* (public Slack communities), not workplace chat. Discord is 38.9% in the same question. Do not use these as workplace-chat share — [Stack Overflow 2025 Technology](https://survey.stackoverflow.co/2025/technology/)
- SO 2024 had a separate "asynchronous tools" question (Jira 57.5%). The 2025 survey appears to have restructured that category, so 2024 and 2025 are not directly comparable — [getint.io summary of SO 2024](https://www.getint.io/blog/stack-overflow-developer-survey-2024-jira-leads-the-way) (secondary)
- Pragmatic Engineer 2025 survey:
  - Jira and Linear together account for close to 75% of project-management mentions.
  - Linear is almost as popular as Jira at companies of 50 or fewer people and nearly absent at companies of 1,000+.
  - Even the smallest companies use Jira slightly more than any other tool.
  - GitHub Issues is most common at teams of 50 or fewer.
  - Azure DevOps is mentioned about 3x as often as GitHub Issues and skews toward larger companies.
  - [Pragmatic Engineer 2025 survey pt 2](https://newsletter.pragmaticengineer.com/p/the-pragmatic-engineer-2025-survey-part-2)
- Same survey: Slack dominates chat, Teams is a distant second and Discord third. Confluence is the most popular wiki/docs tool, followed by Notion, Google Workspace, SharePoint and M365. Grafana, Datadog and Sentry are each used by 15–25% of respondents — [Pragmatic Engineer 2025 survey pt 2](https://newsletter.pragmaticengineer.com/p/the-pragmatic-engineer-2025-survey-part-2)
- Lenny's Newsletter tech-stack survey: 72% of participants use Slack regularly. The audience is product/tech, not only engineers — [Lenny's Newsletter](https://www.lennysnewsletter.com/p/whats-in-your-stack-the-state-of)
- Teams vs Slack scale:
  - Teams: about 320M MAU (Microsoft, 2024).
  - Slack: about 42–47M DAU (aggregator estimates).
  - Figures conflict and are mostly from aggregators. The robust conclusion is that Teams' installed base is several times Slack's — [sqmagazine](https://sqmagazine.co.uk/slack-vs-microsoft-teams-statistics), [tech-insider](https://tech-insider.org/slack-vs-microsoft-teams-2026/) (secondary, low confidence on exact numbers)
- JetBrains State of Developer Ecosystem 2025: 24,534 respondents, survey run April–June 2025. Its publicly summarized results focus on AI (85% regularly use AI tools; 62% use AI coding assistants). I found no tracker/chat share figures — [JetBrains Research blog](https://blog.jetbrains.com/research/2025/10/state-of-developer-ecosystem-2025/)

### Inferences
- Tier 1 for both segments: GitHub (code + Issues + Actions) and Jira. Jira is mandatory for any enterprise pilot.
- Linear is a startup-segment must-have despite its 4% overall share: it is concentrated in exactly the small, AI-forward teams most likely to adopt Task Harbor, and it has the best agent API (next section).
- Tier 2:
  - GitLab (about 36%, strong in self-managed/regulated enterprises).
  - Azure DevOps/Boards (about 17–19%, Microsoft-shop enterprises).
  - Slack (startup and tech chat default).
  - Teams (enterprise default outside tech-first companies).
  - Sentry (error-to-fix trigger).
  - Confluence/Notion (read-only context).
- Tier 3 (long tail):
  - Bitbucket.
  - Asana/ClickUp/Shortcut/monday dev. These are better served via MCP/URL import than native connectors.
  - Datadog/PagerDuty/incident.io (incident triggers; mainly enterprise SRE use cases).
  - Discord (OSS/community).
  - Google Docs.

### Gaps
- No reliable 2025/2026 survey share for Asana, ClickUp, Shortcut or monday dev among developers. Neither SO 2025's tool list as extracted nor Pragmatic Engineer gave numbers.
- No authoritative workplace-chat share among developers (SO 2025 measures community platforms only). Stack Overflow 2026 survey results were not found or checked. They may have been published in mid-2026 and should be verified.
- No numbers found for PagerDuty or incident.io adoption (Pragmatic Engineer Part 3 not fetched). No CI share numbers were collected (GitHub Actions is likely dominant per Pragmatic Engineer, but that is unquantified).
- JetBrains issue-tracker white paper (2025) exists but could not be fetched (403).

## Official MCP servers and agent-assignment APIs (auth, rate limits, enterprise restrictions)

### Takeaway
By late 2026 the major platforms all expose both an official remote MCP server (OAuth) and, increasingly, a first-class "assign work to an agent" surface:
- Linear: Agent API / agent sessions.
- Jira: Agents in Jira via MCP, GA around May 2026.
- GitHub: Copilot-style assignment, plus the GA GitHub MCP server.
- Slack: MCP server and Real-time Search API, GA Feb 2026.
- Sentry: remote MCP server.

The catch for a local, third-party tool is distribution policy. Slack restricts MCP to Marketplace or internal apps and throttles unlisted commercial apps. Jira agent assignment for partners goes through Marketplace apps.

### Cited Findings
**Linear (best-in-class agent API)**
- Agents install via OAuth2 with `actor=app`, so the agent installs as an app rather than as the installing user. A workspace admin must complete the install. `actor=app` cannot request the `admin` scope — [Linear Agents: Getting Started](https://linear.app/developers/agents.md)
- Scopes:
  - `app:assignable` lets the agent be delegated issues.
  - `app:mentionable` lets it be @mentioned in issues, documents and editor surfaces.
  - Optional `customer:*` and `initiative:*`.
  - [Linear Agents](https://linear.app/developers/agents.md)
- Delegating an issue sets the agent as `delegate`, not assignee, so humans keep ownership — [Linear Agents](https://linear.app/developers/agents.md)
- Webhooks:
  - `AgentSessionEvent` `created` fires on mention or delegation.
  - The agent must emit a `thought` activity within 10 seconds to acknowledge.
  - `promptContext` gives a formatted issue/comment context string.
  - A `PermissionChange` webhook fires when admins alter access.
  - [Linear Agents](https://linear.app/developers/agents.md)
- Agent sessions have 5 states: pending, active, error, awaitingInput, complete. Agents can open sessions proactively via `agentSessionCreateOnIssue` / `agentSessionCreateOnComment` — [Linear Agent Interaction](https://linear.app/developers/agent-interaction)
- Linear published agent interaction guidelines and an SDK (July 2025) — [Linear changelog](https://linear.app/changelog/2025-07-30-agent-interaction-guidelines-and-sdk)
- The GitHub Copilot agent integration exists in Linear (Oct 2025) — [Linear changelog](https://linear.app/changelog/2025-10-28-github-copilot-agent)

**Atlassian (Jira/Confluence)**
- Atlassian Rovo MCP Server is GA. It exposes Jira, Confluence and Compass (the GitHub repo also lists JSM and Bitbucket) — [Atlassian GA announcement](https://www.atlassian.com/blog/announcements/atlassian-rovo-mcp-ga); [github.com/atlassian/atlassian-mcp-server](https://github.com/atlassian/atlassian-mcp-server)
- Auth is OAuth 2.1, or an API token for headless use. Docs give the endpoint `https://mcp.atlassian.com/v2/mcp`, while some support pages still show `/v1/sse`. Verify before shipping — [Rovo MCP dev docs](https://developer.atlassian.com/cloud/rovo-mcp/); [support docs](https://support.atlassian.com/rovo/docs/atlassian-remote-mcp-server/)
- Site-level rate limits depend on plan: Free 500 calls/hour, Standard 1,000/hour, per Atlassian product page (German locale) — [Atlassian Rovo MCP page](https://www.atlassian.com/de/platform/rovo-mcp)
- "Agents in Jira" lets users assign work items to Rovo agents and to third-party agents via MCP, and pull agents into comments and workflows:
  - Open beta from Feb/Mar 2026.
  - Community post reports GA for Jira Cloud Standard/Premium/Enterprise as of May 2026.
  - GitHub Copilot coding agent is a partner, set up through a Marketplace app.
  - A community FAQ says locally running agents can write back through the Rovo MCP server or the Teamwork Graph CLI.
  - Sources: [Atlassian blog](https://www.atlassian.com/blog/announcements/ai-agents-in-jira); [SiliconANGLE](https://siliconangle.com/2026/02/25/atlassian-embeds-agents-jira-embraces-mcp-third-party-integrations/); [Community FAQ](https://community.atlassian.com/forums/Jira-articles/AI-Agents-in-Jira-Your-top-questions-answered/ba-p/3269021)
  - The precise third-party registration spec was not found.

**GitHub**
- The remote GitHub MCP server has been GA since 2025-09-04 — [GitHub changelog](https://github.blog/changelog/2025-09-04-remote-github-mcp-server-is-now-generally-available/)
- A Jan 2026 update added Projects tools and OAuth scope filtering — [GitHub changelog 2026-01-28](https://github.blog/changelog/2026-01-28-github-mcp-server-new-projects-tools-oauth-scope-filtering-and-new-features/)
- The remote server is not available to GitHub Enterprise Server users, who must run it locally. If PAT restrictions are enabled, only allowed scopes work. Copilot Business/Enterprise orgs must enable the "MCP servers in Copilot" policy — [GitHub docs (mirror)](https://huggingface.co/spaces/harvesthealth/github-mcp-server/blob/main/docs/policies-and-governance.md); [GitHub docs](https://docs.github.com/en/enterprise-cloud@latest/copilot/how-tos/provide-context/use-mcp/set-up-the-github-mcp-server)
- Rate limits:
  - PAT/OAuth: 5,000 REST requests/hour.
  - GitHub App installations scale up to 12,500/hour (15,000 on GHEC).
  - Source: [dev.to](https://dev.to/nishilbhave/github-mcp-server-setup-use-cases-and-limits-2026-99d). This is secondary; the figures match GitHub's long-standing REST docs but were not re-verified here.

**Slack**
- The Slack MCP server and Real-time Search API were announced and GA on 2026-02-17 — [Slack changelog](https://docs.slack.dev/changelog/2026/02/17/slack-mcp)
- Endpoint: `https://mcp.slack.com/mcp`, Streamable HTTP; no SSE, no Dynamic Client Registration — [Slack MCP docs](https://docs.slack.dev/ai/slack-mcp-server.md)
- Auth: confidential OAuth with user tokens, granular scopes (`search:read.*`, `chat:write`, `*:history`, etc.), PKCE for desktop clients — [Slack MCP docs](https://docs.slack.dev/ai/slack-mcp-server.md)
- "Only directory-published apps or internal apps may use MCP"; unlisted apps are prohibited. The client must have a fixed, registered app ID. Admins approve through standard app approval and can audit MCP activity in audit logs. Rate limits match the Web API tiers — [Slack MCP docs](https://docs.slack.dev/ai/slack-mcp-server.md)
- Commercially distributed non-Marketplace apps are throttled on `conversations.history`/`replies` to 1 request/minute with max 15 objects:
  - Applies to new apps or installs from 2025-05-29.
  - Internal customer-built apps keep 50+ requests/minute and 1,000 objects.
  - Source: [Slack changelog](https://docs.slack.dev/changelog/2025/05/29/rate-limit-changes-for-non-marketplace-apps)
  - A secondary source says existing installs moved to the lower limits on 2026-03-03 (unverified).

**Sentry / observability**
- Sentry hosts a remote MCP server at `https://mcp.sentry.dev/mcp` with OAuth. Through it, clients can trigger Seer (Sentry's AI agent) analysis and get fix recommendations. Seer is cloud-only, not available self-hosted — [Sentry MCP docs](https://docs.sentry.io/ai/mcp/); [getsentry/sentry-mcp](https://github.com/getsentry/sentry-mcp)
- Datadog reportedly launched an official remote MCP server (GA around March 2026) — [dev.to roundup](https://dev.to/grove_chatforest/monitoring-observability-mcp-servers-from-grafana-to-datadog-vendor-led-observability-meets-mcp-5cgb) (secondary, unconfirmed)

### Inferences
- **Prefer native agent APIs where they exist, and MCP elsewhere.**
  - Linear: native Agent API. MCP can't receive delegation events.
  - Jira: Agents in Jira / Rovo MCP. Requires a Marketplace or Forge presence for true "assignable agent" status; otherwise use MCP/REST with polling or webhooks.
  - GitHub: `gh` plus a GitHub App for webhooks.
  - Long tail: MCP or URL import.
- **Slack for a local-first tool:** ship a "create your own internal Slack app from manifest" flow (a per-customer internal app gets the full rate limits and MCP eligibility), or pursue a Slack Marketplace listing. A single unlisted shared app is the worst option.
- **MCP is good for read/act context (tools) but not for triggers.** Event-driven handoff still requires webhooks or polling against each vendor.

### Gaps
- Microsoft Teams agent APIs (M365 Agents SDK / Teams MCP), Azure Boards REST/MCP, GitLab MCP / Duo Agent Platform, Bitbucket, Notion MCP, PagerDuty MCP, incident.io MCP: not researched within the tool budget. Notion, PagerDuty and GitLab are referenced as available MCP integrations in competitor docs (Devin, Tembo), but auth and limits were not verified.
- Exact Linear API rate limits were not found on the agent pages.
- No official registry snapshot (registry.modelcontextprotocol.io) was checked.

## Competitor integration priorities and supported triggers

### Takeaway
Every serious competitor converges on the same core:
1. GitHub, then
2. Slack/Teams @mention,
3. Linear and Jira assignment, and
4. Sentry/PagerDuty incident triggers, plus
5. a generic webhook/API.

GitHub Copilot leans on the Microsoft stack (Azure Boards, Teams). Cursor and Tembo emphasize event-driven automations. Devin covers the broadest enterprise SCM set (GitLab, Bitbucket, Azure DevOps).

### Cited Findings
- **GitHub Copilot coding/cloud agent:**
  - Assign from Jira (public preview 2026-03-06; requires Jira Cloud with Rovo). You assign or @mention Copilot in Jira and get a draft PR — [GitHub changelog](https://github.blog/changelog/2026-03-06-github-copilot-coding-agent-for-jira-is-now-in-public-preview/)
  - Linear assignment (Oct 2025) — [Linear changelog](https://linear.app/changelog/2025-10-28-github-copilot-agent)
  - Azure Boards work items (public preview Sept 2025) — [GitHub changelog](https://github.blog/changelog/2025-09-18-assign-azure-boards-work-items-to-copilot-coding-agent-in-public-preview/)
  - Slack and Teams: assign tasks with conversation context — [GitHub Copilot integrations docs](https://docs.github.com/en/copilot/concepts/tools/about-copilot-integrations); [GitHub agents page](https://github.com/features/copilot/agents)
- **Cursor Automations** (launched around March 2026) — [Cursor docs](https://cursor.com/docs/cloud-agent/automations); [Cursor changelog 03-05-26](https://cursor.com/changelog/03-05-26)
  - Triggers:
    - GitHub: all SCM events, including labels and workflow-run completion, i.e. CI failure.
    - Slack: new message, channel created, emoji reaction; public channels only.
    - Linear: issue created, status change, cycle end.
    - Sentry: issue/error events.
    - PagerDuty: incident triggered/acknowledged/resolved; team admin must connect.
    - Generic private webhook endpoint.
    - Schedules.
  - Multiple triggers per automation. Automations without a repo cannot edit code or open PRs.
  - Detail comes via search snippets because the .md page returned 404 on fetch.
- **Devin** — [Devin integrations overview](https://docs.devin.ai/integrations/overview.md); [Devin Linear](https://docs.devin.ai/integrations/linear)
  - SCM: GitHub (`/devin` PR comment trigger), GitLab, Bitbucket, Azure DevOps.
  - Chat: Slack and Teams via @Devin.
  - Trackers: Jira (sessions from tickets) and Linear (triggers by team/label/status; enterprise admins map Linear teams to Devin orgs).
  - Incidents: PagerDuty (automations from incidents) and Pylon (support escalations).
  - MCP Marketplace: Sentry, Datadog, Notion, Confluence, databases.
  - Devin API for CI/CD.
  - Self-hosted SCM guide.
- **OpenAI Codex:** @Codex in Slack creates a cloud task (needs a connected GitHub account and an environment) — [OpenAI Codex Slack docs](https://developers.openai.com/codex/integrations/slack)
  - GitHub PR review via `@codex review` and automatic reviews; a GitHub Action for CI/CD — [OpenAI Codex GA post](https://openai.com/index/codex-now-generally-available); review details partly from secondary sources.
  - Linear integration not verified with an official source.
- **Factory (Droids)** — [Factory connectors](https://factory.ai/product/connectors); [Atlassian blog: Factory in Jira](https://www.atlassian.com/blog/jira/factory-in-jira); [Sentry customer story](https://sentry.io/customers/factory/)
  - Slack: @mention in an incident thread starts a headless session.
  - Linear: assign an issue; progress posted back.
  - Jira: invokable from a Jira work item via Rovo Chat.
  - Sentry: reads errors and stack traces. The connectors page listed Sentry as "coming soon", which conflicts with the Sentry customer story.
  - Documented flow: Sentry RCA, then a Linear ticket, then assignment to Factory.
- **Tembo** — [Tembo integrations](https://docs.tembo.io/integrations/overview); [Sentry docs: Tembo](https://docs.sentry.io/organization/integrations/debugging/tembo/); [Slack Marketplace: Tembo](https://slack.com/marketplace/A09E6V19JJK-tembo)
  - Trigger examples: GitHub issue opened, `sentry.issue.created`, `linear.issue.assigned`.
  - Jira assignment works like Linear. Slack @tembo in any channel.
  - Scheduled agents (e.g., daily Sentry triage that creates Linear tickets and a Slack summary).
  - MCP-backed integrations: GitHub, GitLab, Slack, Linear, Jira, Sentry, Notion, Postgres.
  - Listed in both the Sentry integrations directory and the Slack Marketplace. Sentry install requires Owner/Manager/Admin.

### Inferences
- **Trigger parity table** (what Task Harbor needs to be competitive):
  1. Issue assigned/delegated (Linear, Jira, GitHub Issues).
  2. @mention in Slack/Teams thread.
  3. PR comment command (`/agent` or `@agent review/fix`).
  4. CI failure / workflow_run completed.
  5. Sentry new issue or regression.
  6. PagerDuty incident.
  7. Schedule/cron.
  8. Generic signed webhook.
- **Marketplace listings are part of competitors' distribution:** Linear integrations directory, Slack Marketplace, Sentry integrations directory, Atlassian Marketplace. Task Harbor's local-first stance means it likely cannot match "assignable agent" status in Jira or Slack without at least a thin hosted component and listings.

### Gaps
- Exact Copilot trigger list for PR comments/CI failures not verified in this pass.
- Codex Linear/Jira integration status in 2026 not verified.
- No data on which integrations drive the most usage for any competitor; prioritization is inferred from docs ordering and launch cadence.

## Minimal viable set and event-driven "zero manual work" handoff for a local tool

### Takeaway
- **Startup (2–20):** GitHub (Issues + PRs + Actions) + Linear (Agent API delegation) + Slack (internal-app mention) + Sentry, with GitHub/Linear webhooks delivered through a relay.
- **Enterprise pilot:** Jira (Rovo MCP / Agents in Jira) + GitHub Enterprise Cloud *or* GitLab/Azure DevOps + Teams or Slack + Confluence read access, under SSO-backed OAuth and admin-approved apps.
- **For a local tool, a small hosted relay** (or tunnel), with polling as fallback, is what makes event-driven handoff work.

### Cited Findings
- Linear requires agents to acknowledge a session within 10 seconds with a `thought` activity. A local tool that's asleep or offline needs a relay that can ack on its behalf or queue — [Linear Agents](https://linear.app/developers/agents.md)
- GitHub's `gh webhook forward` (gh-webhook extension) forwards repo/org webhooks to localhost:
  - Needs `admin:org_hook` for org hooks.
  - GitHub says it "is only designed for use during testing and development" and is unsupported for production.
  - smee.io is the documented alternative proxy; gosmee is a third-party client.
  - Sources: [GitHub docs: gh webhook forward](https://docs.github.com/en/enterprise-cloud@latest/webhooks/testing-and-troubleshooting-webhooks/using-the-github-cli-to-forward-webhooks-for-testing); [GitHub docs: testing webhooks](https://docs.github.com/en/webhooks/testing-webhooks); [gosmee](https://github.com/chmouel/gosmee)
- Cursor Automations offer a generic private webhook endpoint as the catch-all trigger, an industry pattern for "anything else" — [Cursor docs](https://cursor.com/docs/cloud-agent/automations)
- Slack's internal apps keep full rate limits (50+/min, 1,000 objects), while unlisted commercial apps get 1/min and 15 objects — [Slack changelog](https://docs.slack.dev/changelog/2025/05/29/rate-limit-changes-for-non-marketplace-apps)
- Jira agent assignment GA'd around May 2026 for Standard/Premium/Enterprise. Local agents can write back via Rovo MCP or the Teamwork Graph CLI — [Atlassian community FAQ](https://community.atlassian.com/forums/Jira-articles/AI-Agents-in-Jira-Your-top-questions-answered/ba-p/3269021)
- Remote GitHub MCP is unavailable on GHES, so enterprise-server customers need local MCP or the API — [GitHub docs](https://docs.github.com/en/enterprise-cloud@latest/copilot/how-tos/provide-context/use-mcp/set-up-the-github-mcp-server)

### Inferences
- **Startup MVS (ordered):**
  1. GitHub: already have `gh`. Add a GitHub App for webhooks (issues assigned/labelled, `issue_comment` commands, `workflow_run` failure, PR review comments).
  2. Linear Agent API: `actor=app`, delegate and mention, session activities streamed back. This is the highest-leverage "zero manual work" integration for the startup segment.
  3. Slack: manifest-based internal app per workspace, @mention to create a task and thread replies for status.
  4. Sentry: issue-created webhook or MCP for context.
  5. Read-only Notion/Google Docs context via MCP (optional).
- **Enterprise pilot MVS:**
  1. Jira: Rovo MCP OAuth for read/write. Optionally pursue a Marketplace app for Agents-in-Jira assignment; until then, use a label/JQL trigger with Jira webhooks or polling.
  2. GitHub Enterprise Cloud via GitHub App, plus GitLab or Azure DevOps depending on the account.
  3. Teams or Slack, depending on the company.
  4. Confluence context via Rovo MCP.
  5. CI (GitHub Actions/Azure Pipelines/GitLab CI) failure triggers.
  6. Optional PagerDuty/Datadog.
- **Event delivery architecture for local-first, in order of preference:**
  - (a) A thin hosted relay (e.g., a Cloudflare Worker / Durable Object or similar). It receives vendor webhooks, verifies signatures, satisfies quick-ack requirements (Linear 10s), and queues events. The local daemon pulls them over an outbound WebSocket/long-poll, so no inbound ports are needed.
  - (b) A user-run tunnel (cloudflared/ngrok) for power users.
  - (c) Polling fallback (GitHub notifications/search, Linear GraphQL, Jira JQL every N minutes) for locked-down enterprises that forbid inbound webhooks to third-party relays.
  - `gh webhook forward` and smee are fine for dev but not production, per GitHub.
- **Data minimization:** the relay can store only event envelopes (IDs and type) and have the local daemon fetch full content with the user's own token. That keeps source and ticket content off Task Harbor infrastructure, a strong local-first selling point.

### Gaps
- Didn't verify Linear/Jira webhook retry and timeout semantics or whether Linear tolerates delayed acks beyond 10s (e.g., session marked error).
- No sourced data on how many enterprises block third-party webhook relays; this is anecdotal expectation.
- Tunnel products' (ngrok/cloudflared) enterprise policies were not researched.

## Security and governance expectations

### Takeaway
Vendors have converged on these controls, and enterprise buyers will expect Task Harbor to fit inside them rather than around them:
- OAuth (2.1 / PKCE) with granular scopes.
- App-level (non-human) agent identities.
- Admin-approved installs.
- Org policy gates.
- Audit logs.

### Cited Findings
- Linear `actor=app` gives the agent its own identity (not the installing user's), requires admin install, forbids the `admin` scope, and sends `PermissionChange` webhooks when access changes — [Linear Agents](https://linear.app/developers/agents.md)
- Slack MCP:
  - User-token OAuth with granular per-tool scopes.
  - Admin approval through standard app approval.
  - MCP activity in audit logs.
  - IP allowlists apply to MCP requests.
  - Only Marketplace or internal apps allowed.
  - [Slack MCP docs](https://docs.slack.dev/ai/slack-mcp-server.md)
- Slack has published guidance on data security best practices for agentic Slack apps — [slack.dev](https://slack.dev/data-security-best-practices-for-agentic-slack-apps/) (not fetched in detail)
- GitHub:
  - Enterprise PAT restriction policies limit which MCP scopes work.
  - OAuth app access policies require enabling each client's OAuth app.
  - Copilot Business/Enterprise has an explicit "MCP servers in Copilot" policy.
  - OAuth scope filtering added Jan 2026.
  - Sources: [GitHub MCP policies (mirror)](https://huggingface.co/spaces/harvesthealth/github-mcp-server/blob/main/docs/policies-and-governance.md); [GitHub changelog](https://github.blog/changelog/2026-01-28-github-mcp-server-new-projects-tools-oauth-scope-filtering-and-new-features/)
- Atlassian Rovo MCP: OAuth 2.1 with API-token fallback for headless use; site-level rate limits by plan — [Rovo MCP dev docs](https://developer.atlassian.com/cloud/rovo-mcp/); [Atlassian Rovo MCP page](https://www.atlassian.com/de/platform/rovo-mcp)
- Devin lets enterprise admins map Linear teams to specific Devin orgs, scoping agent reach — [Devin Linear docs](https://docs.devin.ai/integrations/linear)
- Sentry (Tembo listing) and PagerDuty (Cursor) integrations require org Owner/Manager/Admin or team-admin rights to install — [Sentry docs: Tembo](https://docs.sentry.io/organization/integrations/debugging/tembo/); [Cursor docs](https://cursor.com/docs/cloud-agent/automations)

### Inferences
- **Checklist for Task Harbor integrations:**
  1. OAuth apps/GitHub Apps over PATs. Use fine-grained, short-lived tokens and least-privilege scopes, per-repo/per-team allowlists, and token storage in the OS keychain (a local-first advantage).
  2. A distinct bot/app identity in each tool so actions are attributable (Linear `actor=app`, GitHub App bot, Slack bot).
  3. Draft-PR-only by default, with no merge rights and humans as assignees/owners (mirrors Linear's delegate model).
  4. A local audit log of every inbound trigger and outbound write, exportable for SIEM.
  5. SSO compatibility: rely on vendor OAuth through the customer's IdP, and support GHEC/EMU, Atlassian Guard and Slack Enterprise Grid admin approval.
  6. A documented data-handling statement: what touches any relay (ideally IDs only) and which LLM providers see code or tickets.
  7. Respect vendor rate limits with backoff (GitHub 5k/hour per token; Atlassian 500–1,000/hour site-level on Free/Standard; Slack tiers).
- Prompt-injection risk from ticket/Slack/Sentry content flowing into an autonomous agent is a governance expectation buyers will raise. Treating external content as untrusted, with write actions gated, is advisable (inference, not sourced here).

### Gaps
- No primary-source enterprise buyer survey on AI-agent integration security requirements was found within budget.
- SOC 2 / data residency expectations specific to agent tools were not researched.
- Teams/M365 admin-consent and Entra app governance details not researched.
