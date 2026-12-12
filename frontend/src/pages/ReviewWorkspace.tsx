import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { get, patch, post, put } from "../api";
import { useAuth } from "../auth";
import PageViewer from "../components/PageViewer";
import { CriterionBadge, ErrorBanner, Modal, StatusBadge, fmt, fmtDate, useAction, useLoad, usePoll } from "../components/ui";
import type { AnnotationBox, CriterionEval, EvaluationDetail, Flag, Layout, PageInfo, PenaltyEval, QuestionEval, Submission, SubmissionDetail } from "../types";

const COLORS = { satisfied: "#1a8c45", partial: "#d98505", review: "#596b99" };

/** The first `n` sentences of a text, capped in length: the full text stays available in the edit form. */
export function brief(text: string | null | undefined, n = 2, max = 240): string {
  const t = (text ?? "").replace(/\s+/g, " ").trim();
  if (!t) return "";
  // Split only where a sentence ends and the next starts with a capital, digit or quote, so "i.e." or "0.5" stay whole.
  const parts = t.split(/(?<=[.!?])\s+(?=[A-Z0-9"'(\u201c])/);
  let out = parts.slice(0, n).join(" ").trim();
  if (out.length > max) out = out.slice(0, max - 1).replace(/\s+\S*$/, "") + "…";
  return out;
}

const FLAG_LABELS: Record<string, string> = {
  poor_legibility: "Hard to read", rotation_uncertain: "Check rotation", ocr_unavailable: "Not transcribed",
  low_resolution: "Low resolution", blank_page: "Blank page", unassigned_content: "Writing not matched to a question",
};

/** Page checks grouped into one line per kind. Informational checks (handled automatically) are left out. */
function PageChecks({ flags }: { flags: Flag[] }) {
  const groups = new Map<string, { label: string; severity: string; pages: number[] }>();
  for (const f of flags) {
    if (f.severity === "info") continue;
    const label = FLAG_LABELS[f.code] ?? brief(f.message, 1, 80);
    const g = groups.get(label) ?? { label, severity: f.severity, pages: [] };
    const m = typeof f.page === "number" ? f.page : Number(/page (\d+)/i.exec(f.message)?.[1] ?? NaN);
    if (!Number.isNaN(m) && !g.pages.includes(m)) g.pages.push(m);
    groups.set(label, g);
  }
  if (!groups.size) return null;
  return (
    <div className="checks">
      {[...groups.values()].map((g) => (
        <div key={g.label} className={`check ${g.severity}`}>
          {g.label}{g.pages.length ? <span className="muted"> · p. {g.pages.sort((a, b) => a - b).join(", ")}</span> : null}
        </div>
      ))}
    </div>
  );
}

/** Evidence boxes built from the current (final) values, so overrides show immediately. */
function buildBoxes(ev: EvaluationDetail): AnnotationBox[] {
  const out: AnnotationBox[] = [];
  for (const q of ev.questions) {
    for (const c of q.criteria) {
      const st = c.final.status;
      if (st !== "satisfied" && st !== "partial") continue; // no boxes for criteria that were not met
      const needsLook = !c.overridden && !q.reviewed && (c.ai.requires_review || q.requires_review);
      const noted = new Set<number>(); // one note per criterion per page
      for (const e of c.evidence) {
        const style = needsLook || !e.verified ? "review" : st;
        const note = noted.has(e.page_index) ? undefined
          : { title: `Q${q.question_number} · ${c.title}`, marks: `${fmt(c.final.marks)}/${fmt(c.max_marks)}`, text: brief(c.final.reason) };
        noted.add(e.page_index);
        out.push({ criterion_evaluation_id: c.id, evidence_id: e.id, marker: `Q${q.question_number}·${c.key} ${fmt(c.final.marks)}/${fmt(c.max_marks)}`,
          status: style, color: COLORS[style as keyof typeof COLORS], page_index: e.page_index, x: e.x, y: e.y, w: e.w, h: e.h, note });
      }
    }
  }
  return out;
}

export default function ReviewWorkspace() {
  const { sid } = useParams();
  const nav = useNavigate();
  const { config } = useAuth();
  const ev = useLoad(() => get<EvaluationDetail>(`/submissions/${sid}/evaluation`), [sid]);
  const sub = useLoad(() => get<SubmissionDetail>(`/submissions/${sid}`), [sid]);
  const [active, setActive] = useState<string | null>(null);
  const [mode, setMode] = useState<"evidence" | "mapping">("evidence");
  const [zoom, setZoom] = useState(760);
  const data = ev.data;
  const examId = data?.exam.id ?? sub.data?.exam_id;
  const list = useLoad(() => (examId ? get<Submission[]>(`/exams/${examId}/submissions`) : Promise.resolve([] as Submission[])), [examId]);
  const processing = !!sub.data && ["queued", "processing"].includes(sub.data.status);
  usePoll(() => { ev.reload(); sub.reload(); }, processing, 2500);

  useEffect(() => setActive(null), [sid]);
  // Keyboard navigation between scripts: Alt+← / Alt+→
  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      if (!e.altKey || !data) return;
      if (e.key === "ArrowLeft" && data.prev_id) nav(`/review/${data.prev_id}`);
      if (e.key === "ArrowRight" && data.next_id) nav(`/review/${data.next_id}`);
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [data, nav]);

  const boxes = useMemo(() => (data ? buildBoxes(data) : []), [data]);
  const refreshAll = useCallback(async () => { await Promise.all([ev.reload(), sub.reload(), list.reload()]); }, [ev, sub, list]);

  const onQuestionUpdate = (q: QuestionEval, totals?: { total_final: number }) => {
    ev.setData((d) => d && { ...d, questions: d.questions.map((x) => (x.id === q.id ? { ...q, identification: x.identification, stale: x.stale } : x)),
      submission: totals ? { ...d.submission, total_final: totals.total_final } : d.submission });
  };

  if (ev.error && !data) return <div className="page"><ErrorBanner error={ev.error} /><Link to="/">Back</Link></div>;
  if (!data || !sub.data) return <div className="empty">Loading…</div>;
  const s = data.submission;
  const editable = s.status === "evaluated" || s.status === "needs_review";
  const pageCount = sub.data.pages.length || s.page_count;
  const excluded = new Set(sub.data.pages.filter((p) => p.excluded).map((p) => p.index));

  return (
    <div className={`workspace ${config?.demo_mode ? "has-demo" : ""}`}>
      <aside className="ws-left">
        <Link to={`/exams/${data.exam.id}/scripts`} className="small">← {data.exam.name}</Link>
        <div style={{ margin: "10px 0" }}>
          <div className="mono" style={{ fontSize: 16, fontWeight: 600 }}>{s.anon_code}</div>
          <div className="small muted">{s.student ? `${s.student.roll_number} · ${s.student.name}` : "No student linked"}</div>
          <div style={{ marginTop: 6 }}><StatusBadge status={s.status} /> {s.is_calibration ? <span className="badge outline">calibration</span> : null}</div>
        </div>
        <div className="row small">
          <button className="small" disabled={!data.prev_id} onClick={() => nav(`/review/${data.prev_id}`)} title="Alt+←" aria-label="Previous script">← Prev</button>
          <button className="small" disabled={!data.next_id} onClick={() => nav(`/review/${data.next_id}`)} title="Alt+→" aria-label="Next script">Next →</button>
        </div>
        <PageChecks flags={s.flags} />
        <div className="small muted" style={{ marginTop: 14, marginBottom: 4 }}>Scripts in this examination</div>
        <div className="sub-list">
          {list.data?.map((x) => (
            <Link key={x.id} to={`/review/${x.id}`} className={x.id === sid ? "active" : ""}>
              <span className="mono">{x.anon_code}</span>{" "}
              <span className="faint small">{x.status === "needs_review" ? "⚑" : x.status === "approved" ? "✓" : x.status === "published" ? "✓✓" : ""}</span>
              <span style={{ float: "right" }} className="num small">{x.total_final ?? ""}</span>
            </Link>
          ))}
        </div>
      </aside>

      <main className="ws-center">
        <div className="ws-toolbar">
          <div className="row" style={{ gap: 0 }}>
            <button className={`small ${mode === "evidence" ? "primary" : ""}`} onClick={() => setMode("evidence")}>Evidence</button>
            <button className={`small ${mode === "mapping" ? "primary" : ""}`} onClick={() => setMode("mapping")}>Answer mapping</button>
          </div>
          <button className="small" onClick={() => setZoom(Math.max(480, zoom - 120))}>−</button>
          <button className="small" onClick={() => setZoom(Math.min(1400, zoom + 120))}>+</button>
          {active ? <button className="small" onClick={() => setActive(null)}>Show all boxes</button> : null}
          <div className="spacer" />
          <a className="btn small" href={`/api/submissions/${sid}/original.pdf`} target="_blank" rel="noreferrer">Original PDF</a>
          <a className="btn small" href={`/api/submissions/${sid}/annotated.pdf?basis=${s.status === "approved" || s.status === "published" ? "final" : "ai"}`} target="_blank" rel="noreferrer">Annotated PDF</a>
        </div>
        {mode === "evidence" ? (
          <>
            <PageViewer pageCount={pageCount} pageUrl={(i) => `/api/submissions/${sid}/pages/${i}.png?dpi=130&v=${sub.data!.pages[i]?.rotation_correction ?? 0}`}
              boxes={boxes} activeCriterionId={active} zoom={zoom} excludedPages={excluded} pageSizes={sub.data!.pages}
              onBoxClick={(b) => { setActive(b.criterion_evaluation_id); document.getElementById(`crit-${b.criterion_evaluation_id}`)?.scrollIntoView({ behavior: "smooth", block: "center" }); }} />
          </>
        ) : (
          <MappingEditor sid={sid!} data={data} pageCount={pageCount} zoom={zoom} editable={editable} excluded={excluded} pages={sub.data.pages} onSaved={refreshAll} />
        )}
      </main>

      <aside className="ws-right">
        <RightPanel data={data} editable={editable} active={active} setActive={setActive} onQuestionUpdate={onQuestionUpdate} refreshAll={refreshAll} processing={processing} />
      </aside>
    </div>
  );
}

function RightPanel({ data, editable, active, setActive, onQuestionUpdate, refreshAll, processing }: {
  data: EvaluationDetail; editable: boolean; active: string | null; setActive: (id: string | null) => void;
  onQuestionUpdate: (q: QuestionEval, t?: { total_final: number }) => void; refreshAll: () => Promise<void>; processing: boolean;
}) {
  const s = data.submission;
  const { busy, error, run } = useAction();
  const [history, setHistory] = useState<null | { at: string; user: string; field: string; old: unknown; new: unknown; reason: string }[]>(null);
  const missing = data.leaf_questions.filter((l) => !data.questions.some((q) => q.question_id === l.id));
  const max = data.leaf_questions.reduce((n, q) => n + q.max_marks, 0);
  const anyMock = data.questions.some((q) => q.is_mock);
  const flagged = data.questions.filter((q) => q.requires_review && !q.reviewed).length;
  const stale = data.questions.filter((q) => q.stale).length;
  return (
    <div>
      <div className="row" style={{ marginBottom: 8 }}>
        <div>
          <div className="small muted">Total</div>
          <div style={{ fontSize: 22, fontWeight: 600 }} className="num">{fmt(s.total_final)} <span className="muted" style={{ fontSize: 14 }}>/ {fmt(max)}</span></div>
          {s.total_ai !== null && s.total_ai !== s.total_final ? <div className="small muted">AI suggested {fmt(s.total_ai)}</div> : null}
        </div>
        <div className="spacer" />
        <button className="small ghost" onClick={() => run(async () => setHistory(await get(`/submissions/${s.id}/history`)))}>History</button>
        {editable ? (
          <button className="primary" disabled={busy || missing.length > 0 || stale > 0} title={missing.length ? "Some questions have no evaluation" : stale ? "Re-evaluate questions whose rubric changed" : ""}
            onClick={() => (flagged === 0 || window.confirm(`${flagged} question(s) are flagged for review and not marked as reviewed. Approve anyway?`)) && run(async () => { await post(`/submissions/${s.id}/approve`); await refreshAll(); })}>
            Approve
          </button>
        ) : s.status === "approved" || s.status === "published" ? (
          <button disabled={busy} onClick={() => {
            const reason = window.prompt(s.status === "published" ? "Reopening withdraws the published result from the student. Reason:" : "Reason for reopening:");
            if (reason !== null) run(async () => { await post(`/submissions/${s.id}/reopen`, { reason }); await refreshAll(); });
          }}>Reopen</button>
        ) : null}
      </div>
      <ErrorBanner error={error} />
      {processing ? <div className="banner info small">This script is being processed. The page refreshes automatically.</div> : null}
      {anyMock ? <div className="banner demo small">DEMO evaluation: these marks come from keyword overlap, not an AI model. Mark every criterion yourself.</div> : null}
      {s.status === "approved" ? <div className="banner ok small">Approved{s.approved_at ? ` ${fmtDate(s.approved_at)}` : ""}. Reopen to change marks.</div> : null}
      {s.status === "published" ? <div className="banner ok small">Published to the student.</div> : null}
      {s.status === "needs_attention" || s.status === "failed" ? <div className="banner error small">{s.error ?? "This script needs attention before it can be evaluated. See Scripts → Details."}</div> : null}
      {missing.length ? <div className="banner error small">No evaluation yet for question(s) {missing.map((m) => m.number).join(", ")}.</div> : null}
      {stale ? <div className="banner error small">{stale} question(s) were evaluated with an older rubric. Re-evaluate them (Scripts → Details → Re-evaluate, or the Overview tab).</div> : null}
      {data.questions.map((q) => (
        <QuestionCard key={q.id} q={q} step={data.exam.mark_step} editable={editable} active={active} setActive={setActive} onUpdate={onQuestionUpdate} />
      ))}
      {history ? (
        <Modal title="Change history" onClose={() => setHistory(null)}>
          {history.length === 0 ? <p className="muted">No changes: all values are the AI's suggestions.</p> : null}
          <table className="data">
            <tbody>
              {history.map((h, i) => (
                <tr key={i}>
                  <td className="small nowrap">{fmtDate(h.at)}<div className="muted">{h.user}</div></td>
                  <td className="small"><b>{h.field}</b>: {JSON.stringify(h.old)} → {JSON.stringify(h.new)}{h.reason ? <div className="muted">“{h.reason}”</div> : null}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Modal>
      ) : null}
    </div>
  );
}

function QuestionCard({ q, step, editable, active, setActive, onUpdate }: { q: QuestionEval; step: number; editable: boolean; active: string | null; setActive: (id: string | null) => void; onUpdate: (q: QuestionEval, t?: { total_final: number }) => void }) {
  const [open, setOpen] = useState(true);
  const [fb, setFb] = useState(q.final_feedback);
  const [note, setNote] = useState(q.teacher_note);
  const [noteOpen, setNoteOpen] = useState(false);
  const showNote = noteOpen || !!q.teacher_note;
  useEffect(() => { setFb(q.final_feedback); setNote(q.teacher_note); }, [q.id, q.final_feedback, q.teacher_note]);
  const { busy, error, run } = useAction();
  const saveQ = (body: Record<string, unknown>) => run(async () => {
    const r = await patch<{ question: QuestionEval }>(`/question-evaluations/${q.id}`, body);
    onUpdate(r.question);
  });
  return (
    <div className="qcard">
      <div className="qc-head" onClick={() => setOpen(!open)} style={{ cursor: "pointer" }}>
        <b>Q{q.question_number}</b>
        <span className="num"><b>{fmt(q.final_score)}</b> / {fmt(q.max_marks)}</span>
        {q.final_score !== q.ai_score ? <span className="small muted">(AI {fmt(q.ai_score)})</span> : null}
        <div className="spacer" />
        {q.is_mock ? <span className="badge amber">DEMO</span> : null}
        {q.failed ? <span className="badge red">not evaluated</span> : null}
        {q.stale ? <span className="badge red">rubric changed</span> : null}
        {q.requires_review && !q.reviewed ? <span className="badge amber">⚑ review</span> : null}
        {q.reviewed ? <span className="badge green">reviewed</span> : null}
        <span className="faint">{open ? "▾" : "▸"}</span>
      </div>
      {open ? (
        <div className="qc-body">
          <div className="q-text" title={q.question_text}>{q.question_text}</div>
          {!q.reviewed ? <Attention q={q} /> : null}
          <ErrorBanner error={error} />
          {q.criteria.map((c) => (
            <CriterionCard key={c.id} c={c} step={step} editable={editable} active={active === c.id}
              onActivate={() => setActive(active === c.id ? null : c.id)} onUpdate={onUpdate} />
          ))}
          {q.penalties.map((p) => <PenaltyRow key={p.id} p={p} step={step} editable={editable} onUpdate={onUpdate} />)}
          <div style={{ marginTop: 10 }}>
            <label className="field">Feedback to student
              <textarea rows={2} value={fb} disabled={!editable} onChange={(e) => setFb(e.target.value)} onBlur={() => fb !== q.final_feedback && saveQ({ final_feedback: fb })} />
            </label>
            {showNote ? (
              <label className="field" style={{ marginTop: 6 }}>Private note
                <textarea rows={2} value={note} disabled={!editable} onChange={(e) => setNote(e.target.value)} onBlur={() => note !== q.teacher_note && saveQ({ teacher_note: note })} />
              </label>
            ) : null}
            {editable ? (
              <div className="row small" style={{ marginTop: 6 }}>
                <label className="row small"><input type="checkbox" checked={q.reviewed} disabled={busy} onChange={(e) => saveQ({ reviewed: e.target.checked })} /> Reviewed</label>
                <div className="spacer" />
                {q.ai_feedback && q.ai_feedback !== fb ? <button className="small ghost" onClick={() => { setFb(q.ai_feedback); saveQ({ final_feedback: q.ai_feedback }); }}>Use AI feedback</button> : null}
                {!showNote ? <button className="small ghost" onClick={() => setNoteOpen(true)}>Add private note</button> : null}
              </div>
            ) : null}
          </div>
        </div>
      ) : null}
    </div>
  );
}

/** What needs the teacher's attention, one short line each; the rest opens on request. */
function Attention({ q }: { q: QuestionEval }) {
  const [all, setAll] = useState(false);
  const items = [
    ...(q.identification?.needs_review ? ["Answer location is uncertain: check the answer mapping."] : []),
    ...q.review_reasons.map((r) => brief(r.replace(/^[•\s]+/, ""), 1, 160)),
  ].filter((v, i, a) => v && a.indexOf(v) === i);
  if (!items.length) return null;
  const shown = all ? items : items.slice(0, 2);
  return (
    <div className="attention">
      {shown.map((r) => <div key={r}>⚑ {r}</div>)}
      {items.length > 2 ? <button className="link small" onClick={() => setAll(!all)}>{all ? "Show less" : `${items.length - 2} more`}</button> : null}
    </div>
  );
}

function CriterionCard({ c, step, editable, active, onActivate, onUpdate }: { c: CriterionEval; step: number; editable: boolean; active: boolean; onActivate: () => void; onUpdate: (q: QuestionEval, t?: { total_final: number }) => void }) {
  const [marks, setMarks] = useState(String(c.final.marks));
  const [reason, setReason] = useState(c.final.reason);
  const [comment, setComment] = useState(c.teacher_comment);
  const [why, setWhy] = useState("");
  const [editing, setEditing] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => { setMarks(String(c.final.marks)); setReason(c.final.reason); setComment(c.teacher_comment); }, [c.final.marks, c.final.reason, c.teacher_comment]);
  const { busy, error, run } = useAction();
  const dirty = Number(marks) !== c.final.marks || reason !== c.final.reason || comment !== c.teacher_comment;
  const save = (extra: Record<string, unknown> = {}) => run(async () => {
    const body: Record<string, unknown> = { ...extra };
    if (Number(marks) !== c.final.marks) body.marks = Number(marks);
    if (reason !== c.final.reason) body.final_reason = reason;
    if (comment !== c.teacher_comment) body.teacher_comment = comment;
    if (why) body.override_reason = why;
    const r = await patch<{ question: QuestionEval; total_final: number }>(`/criterion-evaluations/${c.id}`, body);
    onUpdate(r.question, { total_final: r.total_final });
    setWhy("");
    setEditing(false);
  });
  const quick = (m: number) => { setMarks(String(m)); };
  const statusCls = c.final.status === "cannot_determine" || c.final.status === "unreadable" ? "cannot_determine" : c.final.status;
  return (
    <div id={`crit-${c.id}`} ref={ref} className={`ccard ${statusCls} ${active ? "active" : ""}`} onClick={(e) => { if ((e.target as HTMLElement).closest("input,textarea,button,select")) return; onActivate(); }}>
      <div className="row">
        <span style={{ flex: 1, fontWeight: 500 }}>{c.title}</span>
        <CriterionBadge status={c.final.status} />
        <span className="num"><b>{fmt(c.final.marks)}</b>/{fmt(c.max_marks)}</span>
        {editable && !editing ? <button className="small ghost" onClick={(e) => { e.stopPropagation(); setEditing(true); }}>Adjust</button> : null}
      </div>
      {c.final.reason ? <div className="c-reason">{brief(c.final.reason)}</div> : null}
      {c.ai.requires_review && !c.overridden && c.ai.review_reason ? <div className="small warn-text">⚑ {brief(c.ai.review_reason, 1, 140)}</div> : null}
      {(c.ai.status === "satisfied" || c.ai.status === "partial") && !c.evidence.length ? <div className="small warn-text">Not located on the page.</div> : null}
      {c.overridden ? <div className="small" style={{ color: "#7a2c6e" }}>Changed by teacher (AI {fmt(c.ai.marks)}/{fmt(c.max_marks)})</div> : null}
      {c.teacher_comment && !editing ? <div className="small faint">Note: {c.teacher_comment}</div> : null}
      {editable ? (
        editing ? (
          <div onClick={(e) => e.stopPropagation()}>
            <div className="edit-grid">
              <span className="small muted">Marks</span>
              <input className="marks" type="number" min="0" max={c.max_marks} step={step} value={marks} onChange={(e) => setMarks(e.target.value)} />
              <div className="row" style={{ gap: 4 }}>
                <button className="small ghost" onClick={() => quick(0)}>0</button>
                <button className="small ghost" onClick={() => quick(c.max_marks)}>Full</button>
                {c.ai.marks !== Number(marks) ? <button className="small ghost" onClick={() => { setMarks(String(c.ai.marks)); setReason(c.ai.reason); }}>Use AI</button> : null}
              </div>
            </div>
            <label className="field" style={{ marginTop: 6 }}>Explanation for the student<textarea rows={2} value={reason} onChange={(e) => setReason(e.target.value)} /></label>
            <label className="field" style={{ marginTop: 6 }}>Private comment<input value={comment} onChange={(e) => setComment(e.target.value)} /></label>
            <label className="field" style={{ marginTop: 6 }}>Reason for change (audit)<input value={why} onChange={(e) => setWhy(e.target.value)} placeholder="optional" /></label>
            <ErrorBanner error={error} />
            <div className="row" style={{ marginTop: 6 }}>
              {Number(marks) === 0 ? <button className="small ghost" disabled={busy} onClick={() => save({ status: "cannot_determine" })} title="Mark as not determinable (0 marks)">Cannot determine</button> : null}
              <div className="spacer" />
              <button className="small" onClick={() => { setEditing(false); setMarks(String(c.final.marks)); setReason(c.final.reason); setComment(c.teacher_comment); }}>Cancel</button>
              <button className="small primary" disabled={busy || !dirty} onClick={() => save()}>Save</button>
            </div>
          </div>
        ) : null
      ) : null}
    </div>
  );
}

function PenaltyRow({ p, step, editable, onUpdate }: { p: PenaltyEval; step: number; editable: boolean; onUpdate: (q: QuestionEval, t?: { total_final: number }) => void }) {
  const { busy, error, run } = useAction();
  const set = (applied: boolean, marks?: number) => run(async () => {
    const r = await patch<{ question: QuestionEval; total_final: number }>(`/penalty-evaluations/${p.id}`, { applied, marks });
    onUpdate(r.question, { total_final: r.total_final });
  });
  return (
    <div className="ccard" style={{ borderLeftColor: p.final_applied ? "#c2372b" : undefined, cursor: "default" }}>
      <div className="row">
        <span className="mono small">{p.key}</span>
        <span style={{ flex: 1 }}>Deduction: {p.description}</span>
        {editable ? <input type="checkbox" disabled={busy} checked={p.final_applied} onChange={(e) => set(e.target.checked, e.target.checked ? p.max_marks : undefined)} /> : null}
        <span className="num">{p.final_applied ? `−${fmt(p.final_marks)}` : "not applied"}</span>
      </div>
      <div className="ai-line">AI: {p.ai_applied ? `applied −${fmt(p.ai_marks)}` : "not applied"}{p.ai_reason ? ` · ${p.ai_reason}` : ""}</div>
      {editable && p.final_applied && p.max_marks > step ? (
        <div className="row small" style={{ marginTop: 4 }}>
          amount <input className="marks" type="number" step={step} min={step} max={p.max_marks} defaultValue={p.final_marks} onBlur={(e) => Number(e.target.value) !== p.final_marks && set(true, Number(e.target.value))} />
        </div>
      ) : null}
      <ErrorBanner error={error} />
    </div>
  );
}

function MappingEditor({ sid, data, pageCount, zoom, editable, excluded, pages, onSaved }: { sid: string; data: EvaluationDetail; pageCount: number; zoom: number; editable: boolean; excluded: Set<number>; pages: PageInfo[]; onSaved: () => Promise<void> }) {
  const layout = useLoad(() => get<Layout>(`/submissions/${sid}/layout`), [sid]);
  const [map, setMap] = useState<Record<string, string[]> | null>(null);
  const [sel, setSel] = useState<Set<string>>(new Set());
  const [target, setTarget] = useState<string>(data.leaf_questions[0]?.id ?? "");
  const { busy, error, run } = useAction();
  const [msg, setMsg] = useState<string | null>(null);
  useEffect(() => {
    if (layout.data) {
      const m: Record<string, string[]> = {};
      for (const q of data.leaf_questions) m[q.id] = [];
      for (const a of layout.data.assignments) m[a.question_id] = [...a.segment_keys];
      setMap(m);
    }
  }, [layout.data, data.leaf_questions]);
  const numById = Object.fromEntries(data.leaf_questions.map((q) => [q.id, q.number]));
  const segQ: Record<string, string> = {};
  if (map) for (const [qid, keys] of Object.entries(map)) for (const k of keys) segQ[k] = numById[qid];
  const assign = (qid: string | null) => {
    if (!map) return;
    const next: Record<string, string[]> = {};
    for (const [q, keys] of Object.entries(map)) next[q] = keys.filter((k) => !sel.has(k));
    if (qid) next[qid] = [...next[qid], ...sel];
    setMap(next);
    setSel(new Set());
  };
  const original = useMemo(() => JSON.stringify(Object.fromEntries((layout.data?.assignments ?? []).map((a) => [a.question_id, [...a.segment_keys].sort()]))), [layout.data]);
  const current = useMemo(() => JSON.stringify(Object.fromEntries(Object.entries(map ?? {}).filter(([, v]) => v.length).map(([q, v]) => [q, [...v].sort()]))), [map]);
  return (
    <div>
      <div className="card tight" style={{ marginBottom: 10 }}>
        <div className="small muted" style={{ marginBottom: 6 }}>
          Each box is a text region found on the page. Green regions are assigned to the question shown in their corner.
          Click regions (Shift-click to add more) and assign them to a question. Saving re-evaluates only the questions whose answer changed.
        </div>
        <ErrorBanner error={error || layout.error} />
        {msg ? <div className="banner ok small">{msg}</div> : null}
        <div className="row wrap">
          <span className="small">{sel.size} selected</span>
          <select value={target} onChange={(e) => setTarget(e.target.value)}>
            {data.leaf_questions.map((q) => <option key={q.id} value={q.id}>Q{q.number}</option>)}
          </select>
          <button className="small" disabled={!sel.size || !editable} onClick={() => assign(target)}>Assign to Q{numById[target]}</button>
          <button className="small" disabled={!sel.size || !editable} onClick={() => assign(null)}>Unassign</button>
          <div className="spacer" />
          <button className="small" disabled={current === original} onClick={() => layout.reload()}>Discard</button>
          <button className="small primary" disabled={busy || !editable || current === original || !map} onClick={() => run(async () => {
            const r = await put<{ changed: number }>(`/submissions/${sid}/assignments`, { assignments: map });
            setMsg(r.changed ? `Saved. Re-evaluating ${r.changed} question(s)…` : "Saved; no answers changed.");
            await layout.reload();
            await onSaved();
          })}>Save mapping</button>
        </div>
        {!editable ? <div className="small warn-text">Mapping can be changed only while the script is under review.</div> : null}
      </div>
      <PageViewer pageCount={pageCount} zoom={zoom} excludedPages={excluded} pageSizes={pages}
        pageUrl={(i) => `/api/submissions/${sid}/pages/${i}.png?dpi=130`}
        segments={layout.data?.segments ?? []} segmentQuestion={segQ} selectedSegments={sel}
        onSegmentClick={(s, e) => {
          const n = new Set(e.shiftKey ? sel : []);
          if (sel.has(s.key) && e.shiftKey) n.delete(s.key); else n.add(s.key);
          setSel(n);
        }} />
    </div>
  );
}
