import { SiteHeader, HowItWorks, GettingStarted, SiteClosing } from '../../site';
import { GITHUB, InstallCommand } from './shared';

export function HarborPage() {
  return (
    <div className="theme-mono site-root">
      <SiteHeader />
      <main>
        <section className="site-shell hero" id="top" aria-labelledby="hero-title">
          <h1 id="hero-title">
            A small engineering team.
            <span> In your terminal.</span>
          </h1>
          <p className="hero-description">
            Run coding tasks in isolated Git worktrees with Claude Code or Codex. Your checks run first; you review every change.
          </p>
          <div className="hero-install">
            <InstallCommand tone="mono" />
          </div>
          <div className="hero-actions">
            <a href="#install" className="primary-link">Get started</a>
            <a href={GITHUB} target="_blank" rel="noreferrer" className="secondary-link">GitHub ↗</a>
          </div>
        </section>
        <HowItWorks />
        <GettingStarted />
        <SiteClosing />
      </main>
    </div>
  );
}
