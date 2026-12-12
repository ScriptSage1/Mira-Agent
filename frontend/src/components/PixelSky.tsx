import { useEffect, useRef } from "react";

/**
 * Pixel-art sky with clouds and a city skyline, drawn at the window's size.
 *
 * The scene is drawn on a small canvas (one canvas pixel = one art pixel) and scaled up by a whole
 * number with `image-rendering: pixelated`, so the pixels stay crisp at any window size. It redraws
 * on resize. Buildings come from a fixed seed, so resizing extends the skyline instead of reshuffling it.
 */

// Same palette as the README banner: turquoise sky lightening to the horizon, cream clouds, plum skyline.
const SKY = ["#0b6f74", "#0e8a8c", "#13a3a2", "#1fbdb5", "#56cdc1", "#93dfd2"];
const BACK = { body: "#5a2450", win: "#66305c" };
const FRONT = { body: "#3a1233", win: "#461c3f", lit: "#ffb38a" };
const CLOUD = { hi: "#ffffff", mid: "#fbf6f1", lo: "#cfeee8" };

// Clouds as fractions of the window, so they keep their places but not their pixel size.
const CLOUDS = [
  { x: 0.06, y: 0.1, s: 1.0, front: false },
  { x: 0.58, y: 0.06, s: 0.55, front: false },
  { x: 0.88, y: 0.32, s: 0.65, front: false },
  { x: 0.01, y: 0.55, s: 0.5, front: false },
  { x: 0.84, y: 0.88, s: 0.8, front: true },
];

// 4x4 ordered-dither matrix for the banded sky gradient.
const BAYER = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5].map((v) => (v + 0.5) / 16);

function rng(seed: number) {
  return () => {
    seed |= 0;
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function hex(c: string): [number, number, number] {
  return [parseInt(c.slice(1, 3), 16), parseInt(c.slice(3, 5), 16), parseInt(c.slice(5, 7), 16)];
}

function pixelSize(w: number, h: number) {
  return Math.min(8, Math.max(3, Math.round(Math.min(w, h * 1.6) / 300)));
}

function drawSky(ctx: CanvasRenderingContext2D, cols: number, rows: number) {
  const img = ctx.createImageData(cols, rows);
  const pal = SKY.map(hex);
  const last = pal.length - 1;
  for (let y = 0; y < rows; y++) {
    const t = (y / Math.max(1, rows - 1)) * last;
    for (let x = 0; x < cols; x++) {
      // Flat bands; only the last quarter of each band dithers into the next one.
      const band = Math.floor(t), frac = t - band;
      const mix = frac < 0.75 ? 0 : (frac - 0.75) / 0.25;
      const i = Math.min(last, band + (mix > BAYER[(y % 4) * 4 + (x % 4)] ? 1 : 0));
      const [r, g, b] = pal[i];
      const o = (y * cols + x) * 4;
      img.data[o] = r;
      img.data[o + 1] = g;
      img.data[o + 2] = b;
      img.data[o + 3] = 255;
    }
  }
  ctx.putImageData(img, 0, 0);
}

function drawCloud(ctx: CanvasRenderingContext2D, cx: number, base: number, s: number) {
  const r = Math.max(3, Math.round(7 * s));
  const discs = [
    { x: cx, y: base - r * 0.6, r: r * 0.75 },
    { x: cx + r * 1.0, y: base - r * 1.05, r: r },
    { x: cx + r * 2.1, y: base - r * 0.8, r: r * 0.85 },
    { x: cx + r * 3.0, y: base - r * 0.45, r: r * 0.6 },
  ];
  const left = Math.floor(cx - r), right = Math.ceil(cx + r * 3.7);
  const top = Math.floor(base - r * 2.1);
  const inside = (x: number, y: number) =>
    y <= base && discs.some((d) => (x + 0.5 - d.x) ** 2 + (y + 0.5 - d.y) ** 2 <= d.r * d.r);
  for (let y = top; y <= base; y++) {
    for (let x = left; x <= right; x++) {
      if (!inside(x, y)) continue;
      // Light from the top left: pixels with cloud below-right are lit; the bottom rows are in shadow.
      let c = CLOUD.mid;
      if (base - y < Math.max(2, Math.round(r * 0.3))) c = CLOUD.lo;
      else if (!inside(x - 1, y - 1) || !inside(x, y - 2)) c = CLOUD.hi;
      ctx.fillStyle = c;
      ctx.fillRect(x, y, 1, 1);
    }
  }
  // Long flat streaks at the base, as in pixel-art skies.
  const streak = Math.round(r * 1.6);
  ctx.fillStyle = CLOUD.lo;
  ctx.fillRect(left - streak, base, right - left + streak * 2, 1);
  ctx.fillStyle = CLOUD.mid;
  ctx.fillRect(left - Math.round(streak / 2), base - 1, Math.round(streak / 2), 1);
  ctx.fillRect(right + 1, base - 1, Math.round(streak * 0.8), 1);
}

function drawSkyline(
  ctx: CanvasRenderingContext2D, cols: number, rows: number, seed: number,
  pal: { body: string; win: string; lit?: string }, minH: number, maxH: number, ground: number,
) {
  const rand = rng(seed);
  let x = -Math.floor(rand() * 6);
  while (x < cols) {
    const w = 7 + Math.floor(rand() * 12);
    // Taller at the edges, lower in the middle where the sign-in card sits.
    const edge = Math.abs((x + w / 2) / cols - 0.5) * 2;
    const h = Math.round((minH + rand() * (maxH - minH)) * (0.45 + 0.55 * edge));
    const top = rows - ground - h;
    ctx.fillStyle = pal.body;
    ctx.fillRect(x, top, w, rows - top);
    // Stepped roof or antenna on some buildings.
    const roll = rand();
    if (roll < 0.25 && w > 9) {
      const sw = Math.max(3, Math.floor(w * 0.5)), sh = 2 + Math.floor(rand() * 4);
      ctx.fillRect(x + Math.floor((w - sw) / 2), top - sh, sw, sh);
      if (rand() < 0.5) ctx.fillRect(x + Math.floor(w / 2), top - sh - 4 - Math.floor(rand() * 4), 1, 4);
    } else if (roll < 0.4) {
      ctx.fillRect(x + 1 + Math.floor(rand() * (w - 2)), top - 3 - Math.floor(rand() * 4), 1, 4);
    }
    // Windows: 2x2 panes on a 4-pixel grid, some rows dark.
    for (let wy = top + 2; wy < rows - ground - 3; wy += 4) {
      if (rand() < 0.25) continue;
      for (let wx = x + 2; wx + 2 <= x + w - 1; wx += 4) {
        const r = rand();
        if (r < 0.3) continue;
        ctx.fillStyle = pal.lit && r > 0.96 ? pal.lit : pal.win;
        ctx.fillRect(wx, wy, 2, 2);
      }
    }
    ctx.fillStyle = pal.body;
    x += w + (rand() < 0.35 ? 1 + Math.floor(rand() * 3) : 0);
  }
  ctx.fillRect(0, rows - ground, cols, ground);
}

function draw(canvas: HTMLCanvasElement) {
  const W = window.innerWidth, H = window.innerHeight;
  const p = pixelSize(W, H);
  const cols = Math.ceil(W / p), rows = Math.ceil(H / p);
  canvas.width = cols;
  canvas.height = rows;
  canvas.style.width = `${cols * p}px`;
  canvas.style.height = `${rows * p}px`;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  ctx.imageSmoothingEnabled = false;
  drawSky(ctx, cols, rows);
  const place = (c: (typeof CLOUDS)[number]) =>
    drawCloud(ctx, Math.round(c.x * cols), Math.round(c.y * rows), c.s * Math.min(1.4, Math.max(0.7, cols / 300)));
  CLOUDS.filter((c) => !c.front).forEach(place);
  const ground = Math.max(2, Math.round(rows * 0.02));
  drawSkyline(ctx, cols, rows, 7, BACK, rows * 0.14, rows * 0.34, ground);
  drawSkyline(ctx, cols, rows, 21, FRONT, rows * 0.08, rows * 0.22, ground);
  CLOUDS.filter((c) => c.front).forEach(place);
}

export default function PixelSky() {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    let frame = 0;
    const redraw = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => draw(canvas));
    };
    draw(canvas);
    window.addEventListener("resize", redraw);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("resize", redraw);
    };
  }, []);
  return <canvas ref={ref} className="pixel-sky" aria-hidden="true" />;
}
