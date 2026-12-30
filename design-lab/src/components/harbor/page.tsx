import { SiteHeader, EngineeringTeam, ReviewSection, GettingStarted, SiteClosing } from '../../site';
import { useRef, type ReactNode } from "react";
import { useMotion } from "@/components/harbor/motion";
import { GITHUB, InstallCommand } from "@/components/harbor/shared";

export const clamp = (v: number, a = 0, b = 1) => Math.min(b, Math.max(a, v));
export const smooth = (a: number, b: number, v: number) => {
  const x = clamp((v - a) / (b - a));
  return x * x * (3 - 2 * x);
};
export const TASK_GLYPHS = "-[]#*:=+>_";
export const glyphOf = (l: number, n: number) => TASK_GLYPHS.charAt((l * 7 + n) % TASK_GLYPHS.length);
export type RGB = [number, number, number];
export const BG: RGB = [11, 12, 14], LINE: RGB = [198, 203, 210], FG: RGB = [243, 243, 241], MUTED: RGB = [165, 168, 174];
export const rgba = (c: RGB, a = 1) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;
export const mix = (a: RGB, b: RGB, t: number): RGB => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];
export function useStill() {
  const { paused, reduced } = useMotion();
  const r = useRef(false);
  r.current = paused || reduced;
  return r;
}

function HeroTerminal() {
  return (
    <div className="hero-term" role="img" aria-label="Example Task Harbor run showing isolated worktrees, checks, a held failing task, and local integration ready for review">
      <div className="hero-term-bar">
        <span className="hero-term-title">task-harbor · example run</span>
        <span className="hero-term-meta">local · no push</span>
      </div>
      <div className="hero-term-body">
        <div className="term-row term-cmd">
          <span className="term-p">$</span>
          <span>task-harbor delegate --task T-101</span>
        </div>
        <div className="term-row term-dim">
          <span>worktree</span>
          <span>.harbor/wt/T-101 · branch harbor/T-101</span>
        </div>
        <div className="term-sep" />
        <div className="term-row">
          <span className="dot dot-ok" aria-hidden="true" />
          <span className="term-id">T-101</span>
          <span className="term-name">Retry fetch on timeout</span>
          <span className="term-tag ok">checks + QA</span>
        </div>
        <div className="term-row">
          <span className="dot dot-ok" aria-hidden="true" />
          <span className="term-id">T-102</span>
          <span className="term-name">Read TOML config</span>
          <span className="term-tag ok">checks + QA</span>
        </div>
        <div className="term-row">
          <span className="dot dot-held" aria-hidden="true" />
          <span className="term-id">T-103</span>
          <span className="term-name">Round dates across DST</span>
          <span className="term-tag held">held: test_dst</span>
        </div>
        <div className="term-row">
          <span className="dot dot-ok" aria-hidden="true" />
          <span className="term-id">T-104</span>
          <span className="term-name">Document retry option</span>
          <span className="term-tag ok">checks + QA</span>
        </div>
        <div className="term-sep" />
        <div className="term-row term-foot">
          <span>3 ready on <code>manager/integration</code></span>
          <span>1 held</span>
        </div>
      </div>
    </div>
  );
}

export function HarborPage({ children }: { children: ReactNode }) {
  return (
    <div className="theme-mono site-root bg-mono-bg text-mono-fg">
      <div className="site-intro">
        <section className="site-hero" id="top" aria-labelledby="hero-title">
          <SiteHeader />
          <div className="site-shell hero-grid">
            <div className="hero-copy hero-enter">
              <p className="hero-eyebrow">Open source · MIT · Claude Code &amp; Codex</p>
              <h1 id="hero-title">
                A small engineering team.
                <span> In your terminal.</span>
              </h1>
              <p className="hero-description">
                Run Python or TypeScript backlogs, GitHub and Linear issues, or Markdown roadmaps in isolated Git worktrees. Configured checks run before model QA, and you approve every change.
              </p>
              <div className="hero-install">
                <InstallCommand tone="mono" />
              </div>
              <div className="hero-actions">
                <a href="#install" className="primary-link">Try the demo</a>
                <a href={GITHUB} target="_blank" rel="noreferrer" className="secondary-link">GitHub ↗</a>
                <a href="#workflow" className="secondary-link">How a run works ↓</a>
              </div>
              <p className="hero-requirements">
                <code>task-harbor demo</code> needs no API key. Real tasks use your signed-in Claude Code or Codex CLI.
              </p>
            </div>
            <div className="hero-visual hero-enter hero-enter-late">
              <HeroTerminal />
            </div>
          </div>
        </section>
        <EngineeringTeam />
      </div>
      {children}
      <ReviewSection />
      <GettingStarted />
      <SiteClosing />
    </div>
  );
}
