import { useEffect, useLayoutEffect, useRef } from "react";
import type { AnnotationBox, Segment } from "../types";

// Boxes use the application's normalised coordinates: fractions of the displayed (rotation-corrected) page,
// origin top-left. The page images are rendered the same way, so percentages map 1:1.

export interface ViewerProps {
  pageCount: number;
  pageUrl: (index: number) => string;
  boxes?: AnnotationBox[];
  activeCriterionId?: string | null;
  onBoxClick?: (b: AnnotationBox) => void;
  segments?: Segment[];
  segmentQuestion?: Record<string, string>; // segment key -> question number
  selectedSegments?: Set<string>;
  onSegmentClick?: (s: Segment, e: React.MouseEvent) => void;
  excludedPages?: Set<number>;
  scale?: number;
  showNotes?: boolean;
  zoom?: number; // page width in px
  // Page sizes, so each page keeps its space while its image loads.
  pageSizes?: { width: number; height: number; rotation_correction?: number }[];
}

// "auto w / h": the image's own proportions win once it loads; until then the page size reserves the space.
function aspect(s?: { width: number; height: number; rotation_correction?: number }) {
  if (!s || !s.width || !s.height) return undefined;
  const turned = s.rotation_correction === 90 || s.rotation_correction === 270;
  return `auto ${turned ? s.height : s.width} / ${turned ? s.width : s.height}`;
}

export default function PageViewer(p: ViewerProps) {
  const refs = useRef<Record<number, HTMLDivElement | null>>({});

  // Scroll the first box of the active criterion into view.
  useEffect(() => {
    if (!p.activeCriterionId || !p.boxes) return;
    const b = p.boxes.find((x) => x.criterion_evaluation_id === p.activeCriterionId);
    if (!b) return;
    const el = document.getElementById(`box-${b.criterion_evaluation_id}-${b.page_index}-${b.evidence_id ?? b.x + "-" + b.y}`);
    el?.scrollIntoView({ behavior: "smooth", block: "center" });
  }, [p.activeCriterionId, p.boxes]);

  const pages = Array.from({ length: p.pageCount }, (_, i) => i);
  const hasNotes = p.showNotes !== false && !!p.boxes?.some((b) => b.note);
  return (
    <div>
      {pages.map((i) => (
        <div key={i} className={hasNotes ? "viewer-row" : undefined}>
        <div
          className="viewer-page"
          style={{ width: p.scale ? `${p.scale}%` : p.zoom ?? 760, maxWidth: p.scale ? "none" : "100%", opacity: p.excludedPages?.has(i) ? 0.45 : 1 }}
          ref={(el) => {
            refs.current[i] = el;
          }}
        >
          <img src={p.pageUrl(i)} alt={`Page ${i + 1}`} loading="lazy" draggable={false} style={{ aspectRatio: aspect(p.pageSizes?.[i]) }} />
          <span className="pg-label">
            Page {i + 1}
            {p.excludedPages?.has(i) ? ", excluded" : ""}
          </span>
          {p.segments
            ?.filter((s) => s.page_index === i)
            .map((s) => {
              const q = p.segmentQuestion?.[s.key];
              const cls = ["seg-box", s.kind === "header" ? "header" : "", q ? "assigned" : "",
                p.selectedSegments?.has(s.key) ? "selected" : ""].join(" ");
              return (
                <div
                  key={s.key}
                  className={cls}
                  title={`${s.key}, ${s.kind}${s.legible ? "" : ", illegible"}\n${s.text.slice(0, 200)}`}
                  style={pos(s)}
                  onClick={(e) => p.onSegmentClick?.(s, e)}
                >
                  {q ? <span className="seg-q">Q{q}</span> : null}
                </div>
              );
            })}
          {p.boxes
            ?.filter((b) => b.page_index === i)
            .map((b) => {
              const active = p.activeCriterionId === b.criterion_evaluation_id;
              const dim = !!p.activeCriterionId && !active;
              return (
                <div
                  key={`${b.criterion_evaluation_id}-${b.x}-${b.y}`}
                  id={`box-${b.criterion_evaluation_id}-${b.page_index}-${b.evidence_id ?? b.x + "-" + b.y}`}
                  className={`box ${active ? "active" : ""} ${dim ? "dim" : ""}`}
                  style={{ ...pos(b), borderColor: b.color }}
                  onClick={() => p.onBoxClick?.(b)}
                  title={b.note && hasNotes ? undefined : `${b.marker}, ${b.status}`}
                >
                  {hasNotes ? null : <span className="tag" style={{ background: b.color }}>{b.marker}</span>}
                </div>
              );
            })}
        </div>
        {hasNotes ? (
          <NoteGutter notes={(p.boxes ?? []).filter((b) => b.page_index === i && b.note)} active={p.activeCriterionId ?? null} onClick={p.onBoxClick} />
        ) : null}
        </div>
      ))}
    </div>
  );
}

/** Notes beside the page, each level with its box and pushed down just enough not to overlap the one above. */
function NoteGutter({ notes, active, onClick }: { notes: AnnotationBox[]; active: string | null; onClick?: (b: AnnotationBox) => void }) {
  const ref = useRef<HTMLDivElement>(null);
  const sorted = [...notes].sort((a, b) => a.y - b.y);
  const place = () => {
    const g = ref.current;
    if (!g) return;
    const height = g.clientHeight;
    let floor = 0;
    for (const el of Array.from(g.children) as HTMLElement[]) {
      const top = Math.max(Number(el.dataset.y) * height, floor);
      el.style.top = `${top}px`;
      floor = top + el.offsetHeight + 6;
    }
  };
  useLayoutEffect(place);
  useEffect(() => {
    const g = ref.current;
    if (!g) return;
    const ro = new ResizeObserver(place);
    ro.observe(g);
    return () => ro.disconnect();
  }, []);
  return (
    <div className="note-gutter" ref={ref}>
      {sorted.map((b) => {
        const on = active === b.criterion_evaluation_id;
        return (
          <div key={`${b.criterion_evaluation_id}-${b.y}`} data-y={b.y} className={`note ${on ? "active" : ""} ${active && !on ? "dim" : ""}`}
            style={{ borderLeftColor: b.color }} onClick={() => onClick?.(b)}>
            <div className="note-head"><span style={{ color: b.color }}>{b.note!.title}</span><b>{b.note!.marks}</b></div>
            {b.note!.text ? <div className="note-text">{b.note!.text}</div> : null}
          </div>
        );
      })}
    </div>
  );
}

function pos(b: { x: number; y: number; w: number; h: number }): React.CSSProperties {
  return { left: `${b.x * 100}%`, top: `${b.y * 100}%`, width: `${b.w * 100}%`, height: `${b.h * 100}%` };
}

export function Legend({ items }: { items?: { color: string; label: string }[] }) {
  const list = items ?? [
    { color: "var(--mira-ok)", label: "Criterion satisfied" },
    { color: "var(--mira-partial)", label: "Partially satisfied" },
    { color: "var(--mira-review)", label: "Needs teacher review" },
  ];
  return (
    <div className="legend">
      {list.map((l) => (
        <span key={l.label}>
          <span className="sw" style={{ borderColor: l.color }} />
          {l.label}
        </span>
      ))}
    </div>
  );
}
