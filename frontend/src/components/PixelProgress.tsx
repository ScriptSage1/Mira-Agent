import { useEffect, useMemo, useRef, useState } from "react";
import { get } from "../api";
import type { Job } from "../types";
import { usePoll } from "./ui";

/**
 * Progress for scripts being processed, told by the mascot: Mira sits at her desk marking. New
 * scripts hop from the "to mark" pile to her desk, ticks pop up while she marks, and each finished
 * script flies to the "marked" pile while her star clip sparkles. A block bar with a star rides
 * under the text.
 *
 * The sprite (public/brand/mira-marking.png) is four 96x96 frames: writing x3 and a blink. It was
 * made from the mascot with Gemini, then reduced to true pixels.
 *
 * The progress is real, not a timer: it is worked out from the exam's queued and running jobs. A
 * batch is the set of scripts seen processing since the panel appeared (kept in sessionStorage so a
 * reload doesn't reset it). A finished script counts in full; a script mid-way counts for the stages
 * it has already passed. The animation only shows that work is happening; it never runs ahead of it.
 */

const STAGES = ["preprocess", "identify", "evaluate", "annotate"] as const;
const STAGE_LABEL: Record<string, string> = {
  preprocess: "Checking the scan",
  identify: "Finding the answers",
  evaluate: "Marking against the rubric",
  annotate: "Drawing the annotated copy",
};
// Rough share of a script's time spent in each stage: marking is most of it.
const STAGE_WEIGHT: Record<string, number> = { preprocess: 0.1, identify: 0.25, evaluate: 0.55, annotate: 0.1 };
const STAGE_START: Record<string, number> = {};
STAGES.reduce((acc, s) => { STAGE_START[s] = acc; return acc + STAGE_WEIGHT[s]; }, 0);

const SPRITE_URL = "/brand/mira-marking.png";
const W = 176;
const H = 96;
const MX = 40;           // where Mira's 96px frame sits
const OUT_X = 146;       // the marked pile
const HOP_MS = 600;      // a new script hopping to the desk
const DONE_MS = 700;     // a finished script flying to the marked pile

// Mascot teal wall, plum floor, paper, tick green and star gold.
const C = {
  wall: "#1fbdb5", wall2: "#19a8a1", wall3: "#56cdc1", floor: "#3a1233", floor2: "#5a2450",
  paper: "#fbf6f1", paper2: "#e9dfd6", line: "#c9bcb1", tick: "#1a8c45", gold: "#f2c14e", white: "#ffffff",
};
const BAYER = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5];

type Batch = { ids: string[] };
type Anim = { toMark: number; marked: number; working: boolean; paused: boolean; finishedAt: number; startedAt: number };

function loadBatch(key: string): Batch {
  try { return JSON.parse(sessionStorage.getItem(key) || "") as Batch; } catch { return { ids: [] }; }
}

let wallCache: HTMLCanvasElement | null = null;

function drawWall(ctx: CanvasRenderingContext2D) {
  if (!wallCache) {
    wallCache = document.createElement("canvas");
    wallCache.width = W; wallCache.height = H;
    const w = wallCache.getContext("2d")!;
    const px = (x: number, y: number, ww: number, hh: number, c: string) => { w.fillStyle = c; w.fillRect(x, y, ww, hh); };
    for (let y = 0; y < H - 10; y++) for (let x = 0; x < W; x++) {
      const t = y / (H - 10), b = (BAYER[(y % 4) * 4 + (x % 4)] + 0.5) / 16, v = t * 1.4 + b * 0.6;
      px(x, y, 1, 1, v > 1.05 ? C.wall2 : v < 0.25 ? C.wall3 : C.wall);
    }
    px(0, H - 10, W, 1, C.floor2);
    px(0, H - 9, W, 9, C.floor);
    for (let x = 2; x < W; x += 9) px(x, H - 6, 4, 1, C.floor2);
  }
  ctx.drawImage(wallCache, 0, 0);
}

function scene(ctx: CanvasRenderingContext2D, sprite: HTMLImageElement | null, now: number, a: Anim, still: boolean) {
  const px = (x: number, y: number, w: number, h: number, c: string) => { ctx.fillStyle = c; ctx.fillRect(Math.round(x), Math.round(y), w, h); };
  const stack = (x: number, n: number, marked: boolean) => {
    px(x - 1, H - 22, 26, 2, C.floor2); px(x + 1, H - 20, 2, 10, C.floor2); px(x + 20, H - 20, 2, 10, C.floor2);
    for (let i = 0; i < Math.min(n, 9); i++) {
      const y = H - 25 - i * 3;
      px(x, y, 24, 3, i % 2 ? C.paper2 : C.paper); px(x, y + 2, 24, 1, C.line);
      if (marked) { px(x + 18, y, 1, 1, C.tick); px(x + 19, y + 1, 1, 1, C.tick); px(x + 20, y, 1, 1, C.tick); px(x + 21, y - 1, 1, 1, C.tick); }
    }
  };
  const sheet = (x: number, y: number) => {
    px(x + 1, y + 1, 14, 10, C.paper2); px(x, y, 14, 10, C.paper);
    for (let l = 0; l < 3; l++) px(x + 2, y + 2 + l * 3, 9, 1, C.line);
  };
  const tickPop = (x: number, y: number, k: number) => {
    [[0, 2], [1, 3], [2, 2], [3, 1], [4, 0]].forEach(([dx, dy]) => px(x + dx * 2, y + dy * 2, 2, 2, C.tick));
    if (k < 0.5) px(x + 4, y - 4, 2, 2, C.white);
  };
  const sparkle = (x: number, y: number, k: number) => {
    const r = Math.round(2 + k * 4);
    px(x, y - r, 1, r * 2 + 1, C.gold); px(x - r, y, r * 2 + 1, 1, C.gold);
    if (k < 0.6) px(x - 1, y - 1, 3, 3, C.white);
  };

  drawWall(ctx);
  stack(6, a.toMark, false);
  stack(OUT_X, a.marked, true);

  // Mira: writing loop 0,1,2,1 at about 6 fps, a short blink every few seconds; paused = eyes closed.
  let frame = 0;
  if (a.paused) frame = 3;
  else if (a.working && !still) { frame = [0, 1, 2, 1][Math.floor(now / 170) % 4]; if (Math.floor(now / 120) % 29 === 0) frame = 3; }
  if (sprite?.complete && sprite.naturalWidth) ctx.drawImage(sprite, frame * 96, 0, 96, 96, MX, 0, 96, 96);

  if (still) return;
  if (a.working) {
    const hop = (now - a.startedAt) / HOP_MS;
    if (hop >= 0 && hop < 1) sheet(8 + (MX + 36 - 8) * hop, H - 30 - Math.sin(hop * Math.PI) * 22);
    const tp = (now / 330) % 1;
    if (hop >= 1 && tp < 0.45) tickPop(MX + 62, 64 - tp * 14, tp);
  }
  const since = (now - a.finishedAt) / DONE_MS;
  if (since >= 0 && since < 1) {
    if (since < 0.7) { const k = since / 0.7; sheet(MX + 40 + (OUT_X - MX - 40) * k, H - 34 - Math.sin(k * Math.PI) * 26); }
    sparkle(MX + 68, 26, since);
  }
}

// The gold star on the bar, drawn once as 7x7 pixels.
const STAR = [[3, 0], [3, 1], [2, 2], [3, 2], [4, 2], [0, 3], [1, 3], [2, 3], [3, 3], [4, 3], [5, 3], [6, 3], [2, 4], [3, 4], [4, 4], [3, 5], [3, 6]];

export default function PixelProgress({ examId, paused, busy }: { examId: string; paused: boolean; busy: boolean }) {
  const [jobs, setJobs] = useState<Job[] | null>(null);
  const key = `mira-batch-${examId}`;
  const [batch, setBatch] = useState<Batch>(() => loadBatch(key));

  const load = async () => {
    try { setJobs(await get<Job[]>(`/exams/${examId}/jobs?status=queued,running&limit=1000`)); } catch { /* keep the last view */ }
  };
  // `busy` comes from the exam summary; re-check when it flips so the panel appears as soon as work is queued.
  useEffect(() => { load(); }, [examId, busy]);
  const active = (jobs ?? []).length > 0;
  usePoll(load, active, 2000);

  // Current stage per script still in the pipeline.
  const current = useMemo(() => {
    const m = new Map<string, Job>();
    for (const j of jobs ?? []) {
      const prev = m.get(j.submission_id);
      if (!prev || j.status === "running") m.set(j.submission_id, j);
    }
    return m;
  }, [jobs]);

  // Grow the batch with newly seen scripts; forget it once nothing is left.
  useEffect(() => {
    if (jobs === null) return;
    if (current.size === 0) { sessionStorage.removeItem(key); setBatch({ ids: [] }); return; }
    const ids = new Set(batch.ids);
    let grew = false;
    for (const id of current.keys()) if (!ids.has(id)) { ids.add(id); grew = true; }
    if (grew) {
      const next = { ids: [...ids] };
      sessionStorage.setItem(key, JSON.stringify(next));
      setBatch(next);
    }
  }, [current, jobs]);

  const total = Math.max(batch.ids.length, current.size);
  const done = batch.ids.filter((id) => !current.has(id)).length;
  const partial = [...current.values()].reduce((sum, j) => sum + (STAGE_START[j.stage] ?? 0), 0);
  const fraction = total ? Math.min(1, (done + partial) / total) : 0;
  const running = [...current.values()].find((j) => j.status === "running");
  const retrying = [...current.values()].filter((j) => j.status === "queued" && j.attempts > 0).length;
  const working = !paused && !!running;

  // Animation state lives in a ref so the drawing loop reads the latest counts without restarting.
  const anim = useRef<Anim>({ toMark: 0, marked: 0, working: false, paused: false, finishedAt: -1e9, startedAt: -1e9 });
  const lastDone = useRef(done);
  const lastRunning = useRef<string | undefined>(undefined);
  useEffect(() => {
    const now = performance.now();
    if (done > lastDone.current) anim.current.finishedAt = now;
    if (running && running.submission_id !== lastRunning.current) anim.current.startedAt = now;
    lastDone.current = done;
    lastRunning.current = running?.submission_id;
    Object.assign(anim.current, { toMark: total - done, marked: done, working, paused });
  }, [done, total, working, paused, running?.submission_id]);

  const canvas = useRef<HTMLCanvasElement>(null);
  const starCanvas = useRef<HTMLCanvasElement>(null);
  const shown = active && total > 0;
  useEffect(() => {
    if (!shown) return;
    const ctx = canvas.current?.getContext("2d");
    const sctx = starCanvas.current?.getContext("2d");
    if (sctx) STAR.forEach(([x, y]) => { sctx.fillStyle = x === 3 && y === 3 ? C.white : C.gold; sctx.fillRect(x, y, 1, 1); });
    if (!ctx) return;
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const sprite = new Image();
    sprite.src = SPRITE_URL;
    let raf = 0;
    let last = -1;
    const tick = (now: number) => {
      const step = Math.floor(now / 83); // about 12 fps, for a pixel-art feel
      if (step !== last) { last = step; scene(ctx, sprite, now, anim.current, reduce); }
      raf = requestAnimationFrame(tick);
    };
    sprite.onload = () => scene(ctx, sprite, performance.now(), anim.current, reduce);
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [shown]);

  if (!shown) return null;

  const BLOCKS = 24;
  const filled = Math.floor(fraction * BLOCKS);
  const pct = Math.round(fraction * 100);
  const headline = paused ? "Mira is taking a break" : `Mira is marking script ${Math.min(done + 1, total)} of ${total}`;
  const detail = paused ? "Processing is paused. Scripts stay in the queue until you resume."
    : running ? `${running.anon_code ?? "A script"}: ${STAGE_LABEL[running.stage] ?? running.stage}`
    : "Waiting for the next free worker";

  return (
    <section className="pixel-progress" aria-label="Processing progress">
      <canvas ref={canvas} width={W} height={H} className="pp-scene" role="img"
        aria-label="Mira, the mascot, marking answer scripts at her desk" />
      <div className="pp-body">
        <div className="pp-text">
          <span className="pp-head">{headline}</span>
          <span className="pp-detail">{detail}{retrying ? `, ${retrying} waiting to retry` : ""}</span>
        </div>
        <div className="pp-bar" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct} aria-label="Scripts processed">
          {Array.from({ length: BLOCKS }, (_, i) => (
            <span key={i} className={i < filled ? "on" : i === filled && working ? "next" : ""} />
          ))}
          <i className="pp-star-track" aria-hidden="true" style={{ transform: `translateX(${(fraction * 100).toFixed(2)}%)` }}>
            <canvas ref={starCanvas} width={7} height={7} className="pp-star" />
          </i>
        </div>
        <div className="pp-foot">
          <span>{done} of {total} done</span>
          <span className="num">{pct}%</span>
        </div>
      </div>
    </section>
  );
}
