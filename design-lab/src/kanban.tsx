import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { MOTION_SPEED, useMotion } from './components/harbor/motion';
import { WTASKS } from './components/harbor/workflow';
import './kanban.css';

type Position = 0 | 1 | 2 | 3;
type Snapshot = { positions: Position[]; caption: string; held?: boolean };

const COLUMNS = ['Backlog', 'In progress', 'Checks', 'Ready for review'];
const TITLES = ['Retry fetch', 'Read TOML', 'Round dates', 'Document retries'];

const RUN: Snapshot[] = [
  { positions: [0, 0, 0, 0], caption: 'Four tasks loaded from BACKLOG.md. T-104 waits for T-101.' },
  { positions: [1, 0, 0, 0], caption: 'T-101 runs in its own Git worktree. The other tasks wait.' },
  { positions: [2, 0, 0, 0], caption: 'T-101 runs configured checks before model QA.' },
  { positions: [3, 1, 0, 0], caption: 'T-101 passes checks and QA. T-102 starts next.' },
  { positions: [3, 2, 0, 0], caption: 'T-102 is verified against its acceptance criteria.' },
  { positions: [3, 3, 1, 0], caption: 'T-102 passes. T-103 starts in a separate worktree.' },
  { positions: [3, 3, 2, 0], caption: 'T-103 fails test_dst and is held. Model QA does not run.', held: true },
  { positions: [3, 3, 2, 1], caption: 'T-104 starts because T-101 passed. T-103 stays held.', held: true },
  { positions: [3, 3, 2, 2], caption: 'T-104 runs its documentation check, then model QA.', held: true },
  { positions: [3, 3, 2, 3], caption: 'Three tasks are ready for review. T-103 stays out of integration.', held: true },
];

export function KanbanWorkflow() {
  const [step, setStep] = useState(0);
  const [playing, setPlaying] = useState(true);
  const [visible, setVisible] = useState(false);
  const { reduced, paused } = useMotion();
  const root = useRef<HTMLElement>(null);
  const cards = useRef<HTMLDivElement>(null);
  const previous = useRef(new Map<string, { left: number; top: number }>());

  const activeStep = reduced ? RUN.length - 1 : step;
  const snapshot = RUN[activeStep]!;

  useEffect(() => {
    const io = new IntersectionObserver(([e]) => setVisible(!!e?.isIntersecting), { threshold: 0.2 });
    if (root.current) io.observe(root.current);
    return () => io.disconnect();
  }, []);

  useEffect(() => {
    if (reduced || paused || !playing || !visible) return;
    let timer: number | undefined;
    const start = () => {
      window.clearInterval(timer);
      if (!document.hidden) {
        timer = window.setInterval(() => setStep((s) => (s + 1) % RUN.length), 2400 / MOTION_SPEED);
      }
    };
    start();
    document.addEventListener('visibilitychange', start);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', start);
    };
  }, [reduced, paused, playing, visible]);

  useEffect(() => {
    const reset = () => previous.current.clear();
    window.addEventListener('resize', reset);
    return () => window.removeEventListener('resize', reset);
  }, []);

  useLayoutEffect(() => {
    const animations: Animation[] = [];
    cards.current?.querySelectorAll<HTMLElement>('[data-task]').forEach((card) => {
      if (!card.offsetParent) return;
      const rect = card.getBoundingClientRect();
      const parent = cards.current!.getBoundingClientRect();
      const left = rect.left - parent.left;
      const top = rect.top - parent.top;
      const old = previous.current.get(card.dataset.task!);
      if (old && activeStep !== 0 && !reduced && !paused && !document.hidden) {
        const x = old.left - left;
        const y = old.top - top;
        if (x || y) {
          animations.push(
            card.animate(
              [{ transform: `translate(${x}px,${y}px)` }, { transform: 'translate(0,0)' }],
              { duration: 360, easing: 'cubic-bezier(0.23, 1, 0.32, 1)' },
            ),
          );
        }
      }
      previous.current.set(card.dataset.task!, { left, top });
    });
    return () => animations.forEach((a) => a.cancel());
  }, [activeStep, reduced, paused]);

  const label = (i: number) =>
    snapshot.held && i === 2
      ? 'Held · test_dst failed'
      : snapshot.positions[i] === 0
      ? i === 3 && activeStep < 3
        ? 'Waits for T-101'
        : 'Queued'
      : snapshot.positions[i] === 1
      ? 'Implementing'
      : snapshot.positions[i] === 2
      ? 'Checks + QA'
      : 'Passed';

  const dotClass = (i: number) =>
    snapshot.held && i === 2
      ? 'dot dot-held'
      : snapshot.positions[i] === 3
      ? 'dot dot-ok'
      : snapshot.positions[i] === 1
      ? 'dot dot-run'
      : 'dot dot-idle';

  const jump = (next: number) => {
    setPlaying(false);
    setStep((next + RUN.length) % RUN.length);
  };

  return (
    <section className="workflow-section site-shell" id="workflow" ref={root} aria-labelledby="workflow-title">
      <div className="section-head workflow-head">
        <div>
          <h2 id="workflow-title">How a run works</h2>
          <p className="kanban-caption" aria-live="polite">{snapshot.caption}</p>
        </div>
        {!reduced && (
          <div className="kanban-controls" aria-label="Playback controls">
            <button type="button" onClick={() => jump(activeStep - 1)} aria-label="Previous step">←</button>
            <button type="button" onClick={() => setPlaying((p) => !p)} className="kanban-play">
              {playing ? 'Pause' : 'Play'}
            </button>
            <button type="button" onClick={() => jump(activeStep + 1)} aria-label="Next step">→</button>
            <span className="kanban-step">{String(activeStep + 1).padStart(2, '0')} / {RUN.length}</span>
          </div>
        )}
      </div>

      <div className="kanban-board" ref={cards} role="region" aria-label="Example Task Harbor run board">
        <div className="kanban-columns">
          {COLUMNS.map((name, col) => (
            <h3 key={name}>
              <span>{name}</span>
              <span className="kanban-count">{snapshot.positions.filter((p) => p === col).length}</span>
            </h3>
          ))}
        </div>
        <div className="kanban-cards">
          {WTASKS.map((t, i) => {
            const col = snapshot.positions[i]!;
            const rank = snapshot.positions.slice(0, i).filter((p) => p === col).length;
            return (
              <article
                key={t.id}
                data-task={t.id}
                style={{ gridColumn: col + 1, gridRow: rank + 1 }}
                className={`kanban-card ${col === 1 ? 'working' : ''} ${snapshot.held && i === 2 ? 'failed' : ''}`}
              >
                <div className="kanban-card-top">
                  <span className="kanban-id">{t.id}</span>
                  <span className={dotClass(i)} aria-hidden="true" />
                </div>
                <strong>{TITLES[i]}</strong>
                <span className="kanban-status">{label(i)}</span>
              </article>
            );
          })}
        </div>
        <div className="kanban-mobile">
          {COLUMNS.map((name, col) => (
            <section key={name} aria-label={name}>
              <h3>
                <span>{name}</span>
                <span className="kanban-count">{snapshot.positions.filter((p) => p === col).length}</span>
              </h3>
              {WTASKS.map((t, i) =>
                snapshot.positions[i] === col ? (
                  <article
                    key={t.id}
                    className={`kanban-card ${col === 1 ? 'working' : ''} ${snapshot.held && i === 2 ? 'failed' : ''}`}
                  >
                    <div className="kanban-card-top">
                      <span className="kanban-id">{t.id}</span>
                      <span className={dotClass(i)} aria-hidden="true" />
                    </div>
                    <strong>{TITLES[i]}</strong>
                    <span className="kanban-status">{label(i)}</span>
                  </article>
                ) : null,
              )}
            </section>
          ))}
        </div>
      </div>

      <p className="kanban-note">Example run · Changes wait on a local integration branch. Nothing is pushed or merged automatically.</p>
    </section>
  );
}
