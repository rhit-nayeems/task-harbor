import { SiteHeader, EngineeringTeam, ReviewSection, GettingStarted, SiteClosing } from '../../site';
import { useRef, type ReactNode } from "react";
import { useCanvasLoop, useMotion } from "@/components/harbor/motion";
import { GITHUB, InstallCommand } from "@/components/harbor/shared";

export const clamp = (v: number, a = 0, b = 1) => Math.min(b, Math.max(a, v));
export const smooth = (a: number, b: number, v: number) => {
  const x = clamp((v - a) / (b - a));
  return x * x * (3 - 2 * x);
};
export const LANES = 4;
export const FLOW = 0.03;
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

const BANDS = [".", ":", "-", "=", "+", "*"];

/**
 * Lightweight monochrome ASCII wave field.
 * Uses coarse cells, a single-pass analytic field, batched row fillText draws,
 * DPR 1, and a 20 FPS cap so laptops and phones stay cool and scrolling stays smooth.
 */
export function HarborField() {
  const ref = useCanvasLoop((ctx, w, h, t) => {
    if (window.scrollY > h + 80) return;

    const mobile = w < 768;
    const cell = mobile ? 16 : 19;
    const cw = Math.round(cell * 0.62);
    const cols = Math.ceil(w / cw);
    const rows = Math.ceil(h / cell);

    ctx.fillStyle = "#0b0c0e";
    ctx.fillRect(0, 0, w, h);
    ctx.font = `${Math.round(cell * 0.72)}px "JetBrains Mono", ui-monospace, monospace`;
    ctx.textBaseline = "top";

    // Build one string per row per band so we issue ~6*rows fillText calls instead of thousands.
    const bandRows: string[][] = Array.from({ length: BANDS.length }, () => []);
    for (let j = 0; j < rows; j++) {
      const v = (j + 0.5) / rows;
      // Fade cleanly near top nav, behind hero copy on the left, and toward the bottom edge.
      const vFade = smooth(0.02, 0.16, v) * (1 - smooth(0.62, 1.0, v));
      if (vFade < 0.04) continue;

      const chars = Array.from({ length: BANDS.length }, () => new Array<string>(cols).fill(" "));
      const rowHas = new Uint8Array(BANDS.length);

      for (let i = 0; i < cols; i++) {
        const u = (i + 0.5) / cols;
        // Keep the left reading column quiet so typography owns the foreground.
        const hBias = mobile ? smooth(0.0, 0.25, u) : smooth(0.28, 0.78, u);
        if (hBias < 0.06) continue;

        const wx = u * 7.2;
        const wy = v * 4.4;
        const w1 = Math.sin(wx + wy * 0.85 - t * 0.65);
        const w2 = Math.cos(wx * 0.62 - wy * 1.35 + t * 0.42);
        const ridge = Math.sin((u - 0.55) * 9.0 + Math.sin(wy * 1.1) * 1.2 - t * 0.3);
        const lum = clamp(((w1 * 0.4 + w2 * 0.35 + ridge * 0.35) + 0.85) * 0.48) * vFade * hBias;
        if (lum < 0.16) continue;

        const band = Math.min(BANDS.length - 1, Math.floor(lum * BANDS.length * 1.15));
        chars[band]![i] = BANDS[band]!;
        rowHas[band] = 1;
      }

      for (let b = 0; b < BANDS.length; b++) {
        if (!rowHas[b]) continue;
        bandRows[b]!.push(`${j}:${chars[b]!.join("")}`);
      }
    }

    for (let b = 0; b < BANDS.length; b++) {
      const q = b / (BANDS.length - 1);
      const shade = Math.round(92 + q * 112);
      ctx.fillStyle = `rgb(${shade},${shade + 3},${shade + 8})`;
      ctx.globalAlpha = 0.12 + q * 0.36;
      for (const entry of bandRows[b]!) {
        const sep = entry.indexOf(":");
        const j = Number(entry.slice(0, sep));
        const str = entry.slice(sep + 1).trimEnd();
        ctx.fillText(str, 0, j * cell);
      }
    }
    ctx.globalAlpha = 1;
  }, { dprCap: 1, fps: 20 });

  return <canvas ref={ref} aria-hidden="true" className="harbor-canvas" />;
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
          <HarborField />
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
