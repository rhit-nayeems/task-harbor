import { useState } from 'react';
import { GITHUB, ISSUES, PYPI, LICENSE, InstallCommand, copyText } from './components/harbor/shared';

export function SiteHeader() {
  return (
    <header className="site-header site-shell">
      <nav aria-label="Main navigation">
        <a href="#team">Team</a>
        <a href="#workflow">Workflow</a>
        <a className="site-brand nav-brand" href="#top" aria-label="Task Harbor home">
          TASK/HARBOR
        </a>
        <a href="#install">Install</a>
        <a href={GITHUB} target="_blank" rel="noreferrer" className="nav-github">
          GitHub ↗
        </a>
      </nav>
    </header>
  );
}

const ROLES = [
  ['01', 'Planning', 'Turns backlog items into scoped implementation plans with clear acceptance criteria.'],
  ['02', 'Implementation', 'Runs one task at a time in its own Git worktree, keeping your working branch untouched.'],
  ['03', 'Quality assurance', 'Executes your configured tests and checks before model QA runs against the diff.'],
  ['04', 'Code review', 'Collects passing checkpoints on a local integration branch with pinned evidence for you to inspect.'],
];

export function EngineeringTeam() {
  return (
    <section className="site-team site-shell" id="team" aria-labelledby="team-title">
      <div className="section-head">
        <h2 id="team-title">Four roles, one loop</h2>
        <p>Powered by your own Claude Code or Codex account. No hosted backend, no hidden pushes.</p>
      </div>
      <div className="team-grid">
        {ROLES.map(([num, title, body]) => (
          <article key={title} className="team-card">
            <span className="role-idx">{num}</span>
            <h3>{title}</h3>
            <p>{body}</p>
          </article>
        ))}
      </div>
    </section>
  );
}

export function ReviewSection() {
  return (
    <section className="review-section">
      <div className="site-shell review-layout">
        <div>
          <h2>Review before you merge</h2>
          <p>
            Passing changes collect on a local integration branch. Inspect the diff, check the recorded command output, and accept only what you want.
          </p>
          <a href={GITHUB + '/blob/main/docs/VERIFICATION.md'} target="_blank" rel="noreferrer" className="text-link">
            Read the verification guide ↗
          </a>
        </div>
        <dl className="review-facts">
          <div>
            <dt>Isolated work</dt>
            <dd>Each task runs in a separate Git worktree with saved state.</dd>
          </div>
          <div>
            <dt>Checks first</dt>
            <dd>Your own test commands must pass before model QA runs.</dd>
          </div>
          <div>
            <dt>Pinned evidence</dt>
            <dd>If a branch changes after verification, the checkpoint goes stale.</dd>
          </div>
          <div>
            <dt>Human control</dt>
            <dd>Nothing is pushed or merged into your original branch automatically.</dd>
          </div>
        </dl>
      </div>
    </section>
  );
}

function Command({ text }: { text: string }) {
  const [state, setState] = useState('Copy');
  return (
    <div className="setup-command">
      <span className="setup-prompt" aria-hidden="true">$</span>
      <code>{text}</code>
      <button
        type="button"
        onClick={async () => {
          const ok = await copyText(text);
          setState(ok ? 'Copied' : 'Select');
          window.setTimeout(() => setState('Copy'), 1800);
        }}
        aria-label={'Copy ' + text}
      >
        <span role="status">{state}</span>
      </button>
    </div>
  );
}

export function GettingStarted() {
  return (
    <section className="setup-section site-shell" id="install" aria-labelledby="setup-title">
      <div className="section-head">
        <h2 id="setup-title">Try it on a small task</h2>
        <p>Start with the offline demo. For real work, connect a Python or TypeScript repo with tests and a committed baseline.</p>
      </div>
      <ol className="setup-steps">
        <li>
          <span className="step-count">01</span>
          <div>
            <h3>Install and run the demo</h3>
            <div className="cmd-stack">
              <InstallCommand tone="mono" />
              <Command text="task-harbor demo" />
            </div>
            <p>
              Requires Python 3.11+ and Git. The demo creates a sample repo, runs a scripted fix with real tests, and writes a review report—no account or model calls. Available on{' '}
              <a className="text-link" href={PYPI} target="_blank" rel="noreferrer">PyPI</a>. Add <code>[desktop]</code> for the native window.
            </p>
          </div>
        </li>
        <li>
          <span className="step-count">02</span>
          <div>
            <h3>Configure your project</h3>
            <div className="cmd-stack">
              <Command text="task-harbor setup --profile python" />
            </div>
            <p>
              Use <code>--profile typescript</code> for npm-based TypeScript repos, or queue tracker tickets with <code>task-harbor import-issue --label harbor</code> (GitHub or Linear) and <code>task-harbor watch --label harbor</code>.
            </p>
            <a href={GITHUB + '/blob/main/docs/CONFIGURATION.md'} target="_blank" rel="noreferrer" className="text-link">
              Configuration reference ↗
            </a>
          </div>
        </li>
        <li>
          <span className="step-count">03</span>
          <div>
            <h3>Check, run, and review</h3>
            <div className="cmd-stack">
              <Command text="task-harbor check" />
              <Command text="task-harbor preflight --run-checks" />
              <Command text="task-harbor" />
            </div>
            <p>
              Start a run from the workspace or with <code>task-harbor delegate --task TASK_ID</code>. Review recorded output and diffs before accepting.
            </p>
          </div>
        </li>
      </ol>
      <div className="setup-help">
        <p>Command not found? Use <code>python -m task_harbor</code> with the same arguments.</p>
        <a className="text-link" href={GITHUB + '#quick-start'} target="_blank" rel="noreferrer">
          Full quick start ↗
        </a>
      </div>
    </section>
  );
}

const QUESTIONS = [
  [
    'What does it cost?',
    'Task Harbor is MIT-licensed and free. Agent runs consume usage on your own Claude Code or Codex account. The demo, workspace UI, roadmap checks, and Insights make no model calls.',
  ],
  [
    'Does it push or merge my code?',
    'No. Passing tasks land on a local integration branch. Task Harbor only opens a draft PR when you explicitly pass --draft-pr or run publish-pr.',
  ],
  [
    'What happens when a check fails?',
    'A failed required check blocks approval and skips model QA. Task Harbor holds the task for repair within your call limit and keeps the full output in the run record.',
  ],
  [
    'Can I stop a run halfway through?',
    'Yes. Stop pauses after active calls finish and saves state so you can resume later. Closing the workspace window does not stop a running job.',
  ],
];

export function SiteClosing() {
  return (
    <>
      <section className="faq-section site-shell" aria-labelledby="faq-title">
        <div className="section-head faq-head">
          <h2 id="faq-title">Common questions</h2>
        </div>
        <div className="faq-list">
          {QUESTIONS.map(([q, a]) => (
            <details key={q}>
              <summary>
                {q}
                <span aria-hidden="true">+</span>
              </summary>
              <p>{a}</p>
            </details>
          ))}
        </div>
      </section>
      <section className="contribution-section site-shell" id="contribute">
        <div>
          <h2>Built in the open</h2>
          <p>Report bugs, inspect the code, or send a PR for the CLI, checks, or docs.</p>
        </div>
        <nav aria-label="Contribute">
          <a href={GITHUB} target="_blank" rel="noreferrer" className="text-link">Source ↗</a>
          <a href={ISSUES} target="_blank" rel="noreferrer" className="text-link">Issues ↗</a>
          <a href={GITHUB + '/blob/main/CONTRIBUTING.md'} target="_blank" rel="noreferrer" className="text-link">Contributing ↗</a>
        </nav>
      </section>
      <footer className="site-footer site-shell">
        <a className="site-brand" href="#top">TASK/HARBOR</a>
        <nav aria-label="Footer">
          <a href={PYPI} target="_blank" rel="noreferrer">PyPI ↗</a>
          <a href={LICENSE} target="_blank" rel="noreferrer">MIT license</a>
        </nav>
      </footer>
    </>
  );
}
