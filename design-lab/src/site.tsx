import { useState } from 'react';
import { GITHUB, ISSUES, PYPI, LICENSE, InstallCommand, copyText } from './components/harbor/shared';

export function SiteHeader() {
  return (
    <header className="site-header site-shell">
      <a className="site-brand" href="#top" aria-label="Task Harbor home">
        TASK/HARBOR
      </a>
      <nav aria-label="Main navigation">
        <a href="#workflow">How it works</a>
        <a href="#install">Install</a>
        <a href={GITHUB} target="_blank" rel="noreferrer" className="nav-github">
          GitHub ↗
        </a>
      </nav>
    </header>
  );
}

const STEPS = [
  ['01', 'Plan', 'Turns a backlog item, roadmap, or GitHub/Linear issue into a plan tied to acceptance criteria.'],
  ['02', 'Isolate', 'Runs one task at a time in its own Git worktree, leaving your current branch untouched.'],
  ['03', 'Verify', 'Runs your configured test commands before model QA. Failing checks hold the task out of integration.'],
  ['04', 'Review', 'Collects passing checkpoints on a local integration branch with pinned evidence. Nothing pushes automatically.'],
];

export function HowItWorks() {
  return (
    <section className="site-shell section" id="workflow" aria-labelledby="workflow-title">
      <h2 id="workflow-title">How it works</h2>
      <ol className="ledger">
        {STEPS.map(([num, title, body]) => (
          <li key={title}>
            <span className="ledger-idx">{num}</span>
            <strong>{title}</strong>
            <p>{body}</p>
          </li>
        ))}
      </ol>
      <a href={GITHUB + '/blob/main/docs/VERIFICATION.md'} target="_blank" rel="noreferrer" className="text-link section-link">
        Verification guide ↗
      </a>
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
    <section className="site-shell section" id="install" aria-labelledby="setup-title">
      <h2 id="setup-title">Get started</h2>
      <ol className="setup-steps">
        <li>
          <span className="ledger-idx">01</span>
          <div>
            <h3>Run the demo</h3>
            <div className="cmd-stack">
              <Command text="task-harbor demo" />
            </div>
            <p>
              Python 3.11+ and Git. No API key needed. Add <code>[desktop]</code> for the native app.
            </p>
          </div>
        </li>
        <li>
          <span className="ledger-idx">02</span>
          <div>
            <h3>Set up a repo</h3>
            <div className="cmd-stack">
              <Command text="task-harbor setup --profile python" />
            </div>
            <p>
              Use <code>--profile typescript</code> for npm repos, or <code>import-issue --label harbor</code> for GitHub and Linear.{' '}
              <a href={GITHUB + '/blob/main/docs/CONFIGURATION.md'} target="_blank" rel="noreferrer" className="text-link">
                Configuration ↗
              </a>
            </p>
          </div>
        </li>
        <li>
          <span className="ledger-idx">03</span>
          <div>
            <h3>Check and run</h3>
            <div className="cmd-stack">
              <Command text="task-harbor check" />
              <Command text="task-harbor preflight --run-checks" />
              <Command text="task-harbor" />
            </div>
            <p>
              Or run one task with <code>task-harbor delegate --task TASK_ID</code>. Use <code>python -m task_harbor</code> if the command isn’t on PATH.
            </p>
          </div>
        </li>
      </ol>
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
      <section className="site-shell section" aria-labelledby="faq-title">
        <h2 id="faq-title">FAQ</h2>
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
      <footer className="site-footer site-shell">
        <a className="site-brand" href="#top">TASK/HARBOR</a>
        <nav aria-label="Footer">
          <a href={GITHUB} target="_blank" rel="noreferrer">Source</a>
          <a href={ISSUES} target="_blank" rel="noreferrer">Issues</a>
          <a href={GITHUB + '/blob/main/CONTRIBUTING.md'} target="_blank" rel="noreferrer">Contributing</a>
          <a href={PYPI} target="_blank" rel="noreferrer">PyPI</a>
          <a href={LICENSE} target="_blank" rel="noreferrer">MIT</a>
        </nav>
      </footer>
    </>
  );
}
