import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { get, patch, post, put } from "../api";
import PageViewer from "../components/PageViewer";
import {
  AreaField, Btn, Check, Choice, CriterionBadge, ErrorBanner, FLAG_LABELS, Icon, Modal, Notice, StatusBadge, Tag, TextField,
  fmt, fmtDate, pagesText, useAction, useLoad, usePoll,
} from "../components/ui";
import type { AnnotationBox, CriterionEval, EvaluationDetail, Flag, Layout, PageInfo, PenaltyEval, QuestionEval, Submission, SubmissionDetail } from "../types";

type MainMark = { number: string; score: number; max_marks: number; counted: boolean };

function MarksSummary({ data, close }: { data: EvaluationDetail; close: () => void }) {
  const { submission: s, exam } = data;
  const marks = useLoad(() => get<MainMark[]>(`/submissions/${s.id}/marks`), [s.id]);
  return (
    <Modal title="Marks summary" width={560} onClose={close}>
      <p className="muted">{s.anon_code} · {exam.name}</p>
      {marks.error ? <ErrorBanner error={marks.error} /> : !marks.data ? <p>Loading marks…</p> : <>
        <table className="data">
          <thead><tr><th>Question</th><th>Included in total</th><th className="right">Marks</th></tr></thead>
          <tbody>{marks.data.map(m => (
            <tr key={m.number}>
              <td>Q{m.number}</td>
              <td>{m.counted ? <Tag label="Counted" tone="success" /> : <span className="muted">Excluded</span>}</td>
              <td className="right num"><strong>{fmt(m.score)}</strong> / {fmt(m.max_marks)}</td>
            </tr>
          ))}</tbody>
          <tfoot><tr><th colSpan={2}>Total</th><th className="right num">{fmt(s.total_final)} / {fmt(exam.max_marks)}</th></tr></tfoot>
        </table>
        {exam.rules && <p className="muted">{exam.rules}</p>}
      </>}
    </Modal>
  );
}

const COLORS = { satisfied: "var(--mira-ok)", partial: "var(--mira-partial)", review: "var(--mira-review)" };

/** The first `n` sentences of a text, capped in length: the full text stays available in the edit form. */
export function brief(text: string | null | undefined, n = 2, max = 240): string {
  const t = (text ?? "").replace(/\s+/g, " ").trim();
  if (!t) return "";
  // Split only where a sentence ends and the next starts with a capital, digit or quote, so "i.e." or "0.5" stay whole.
  const parts = t.split(/(?<=[.!?])\s+(?=[A-Z0-9"'(“])/);
  let out = parts.slice(0, n).join(" ").trim();
  if (out.length > max) out = out.slice(0, max - 1).replace(/\s+\S*$/, "") + "…";
  return out;
}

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
      <div className="side-label">Checks on this script</div>
      {[...groups.values()].map((g) => (
        <div key={g.label} className={`flag ${g.severity}`}>
          <span>{g.label}{g.pages.length ? <span className="flag-pages">, {pagesText(g.pages)}</span> : null}</span>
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
          : { title: `Q${q.question_number}, ${c.title}`, marks: `${fmt(c.final.marks)}/${fmt(c.max_marks)}`, text: brief(c.final.reason) };
        noted.add(e.page_index);
        out.push({ criterion_evaluation_id: c.id, evidence_id: e.id, marker: `Q${q.question_number} ${c.key} ${fmt(c.final.marks)}/${fmt(c.max_marks)}`,
          status: style, color: COLORS[style as keyof typeof COLORS], page_index: e.page_index, x: e.x, y: e.y, w: e.w, h: e.h, note });
      }
    }
  }
  return out;
}

const LIST_STATE: Partial<Record<Submission["status"], [string, string]>> = {
  needs_review: ["warning", "Flagged"],
  approved: ["check", "Approved"],
  published: ["checkDouble", "Published"],
  needs_attention: ["error", "Needs attention"],
};

export default function ReviewWorkspace() {
  const { sid } = useParams();
  const nav = useNavigate();

  const ev = useLoad(() => get<EvaluationDetail>(`/submissions/${sid}/evaluation`), [sid]);
  const sub = useLoad(() => get<SubmissionDetail>(`/submissions/${sid}`), [sid]);
  const [active, setActive] = useState<string | null>(null);
  const [mode, setMode] = useState<"evidence" | "mapping">("evidence");
  const [zoom, setZoom] = useState(100);
  const [sidebar, setSidebar] = useState(false);
  const [summary, setSummary] = useState(false);
  const [present, setPresent] = useState(false);
  useEffect(() => {
    const exit = (e: KeyboardEvent) => { if (e.key === "Escape") setPresent(false); };
    window.addEventListener("keydown", exit);
    return () => window.removeEventListener("keydown", exit);
  }, []);
  const data = ev.data;
  const examId = data?.exam.id ?? sub.data?.exam_id;
  const list = useLoad(() => (examId ? get<Submission[]>(`/exams/${examId}/submissions`) : Promise.resolve([] as Submission[])), [examId]);
  const processing = !!sub.data && ["queued", "processing"].includes(sub.data.status);
  usePoll(() => { ev.reload(); sub.reload(); }, processing, 2500);

  useEffect(() => { setSummary(false); setActive(null); setMode("evidence"); setZoom(100); }, [sid]);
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

  if (sub.error && !sub.data) return <ErrorBanner error={sub.error} />;
  if (ev.error && !data) return <div className="page"><ErrorBanner error={ev.error} /><Link to="/">Back</Link></div>;
  if (!data || !sub.data || data.submission.id !== sid || sub.data.id !== sid) return <div className="empty">Loading…</div>;
  const s = data.submission;
  const editable = s.status === "evaluated" || s.status === "needs_review";
  const canSummarize = (editable || s.status === "approved" || s.status === "published") &&
    s.total_final !== null && data.leaf_questions.every(l => data.questions.some(q => q.question_id === l.id)) &&
    !data.questions.some(q => q.stale || ((q.requires_review || q.failed || q.is_mock) && !q.reviewed));
  const waiting = s.status === "needs_attention";
  const pageCount = sub.data.pages.length || s.page_count;
  const excluded = new Set(sub.data.pages.filter((p) => p.excluded).map((p) => p.index));

  return (
    <div className={`workspace ${sidebar && !present ? "with-list" : ""} ${present ? "present" : ""}`}>
      <header className="review-strip">
        {!present && <>
          <Link to={`/exams/${data.exam.id}/review`}>← Review queue</Link>
          <button className="btn small" aria-expanded={sidebar} onClick={() => setSidebar(!sidebar)}>{sidebar ? "Hide scripts" : "Scripts"}</button>
        </>}
        <strong>{s.anon_code}{!present && s.student ? " · " + s.student.name : ""}</strong>
        <StatusBadge status={s.status} />
        {canSummarize && <button className="btn small" onClick={() => setSummary(true)}>Marks summary</button>}
        {!present && <Link to={`/exams/${data.exam.id}/publish`}>Publish</Link>}
        <button className="btn small" aria-pressed={present} onClick={() => { setPresent(!present); setMode("evidence"); }}>{present ? "Exit presentation" : "Present"}</button>
      </header>
      {summary && canSummarize && <MarksSummary data={data} close={() => setSummary(false)} />}
      <aside className="ws-left" aria-label="Script navigation">
        <Link to={`/exams/${data.exam.id}/scripts`} className="crumb">{data.exam.name}</Link>
        <div className="script-id">
          <span className="code">{s.anon_code}</span>
          <span className="meta">{s.student ? `${s.student.name}, ${s.student.roll_number}` : "No student linked"}</span>
          <div className="row tight" style={{ marginTop: "var(--spacing-1)" }}><StatusBadge status={s.status} />{s.is_calibration ? <Tag label="Calibration" /> : null}</div>
        </div>
        <div className="row tight">
          <Btn size="sm" icon="chevronLeft" disabled={!data.prev_id} onClick={() => nav(`/review/${data.prev_id}`)} title="Alt+Left">Prev</Btn>
          <Btn size="sm" icon="chevronRight" disabled={!data.next_id} onClick={() => nav(`/review/${data.next_id}`)} title="Alt+Right">Next</Btn>
        </div>
        <PageChecks flags={s.flags} />
        <div>
          <div className="side-label">Scripts in this examination</div>
          <div className="sub-list">
            {list.data?.map((x) => {
              const st = LIST_STATE[x.status];
              return (
                <Link key={x.id} to={`/review/${x.id}`} className={x.id === sid ? "active" : ""}>
                  <span className="row tight"><span className="mono">{x.anon_code}</span>{st ? <Icon icon={st[0] as never} size="xsm" color="secondary" label={st[1]} /> : null}</span>
                  <span className="st">{(x.id === sid ? s.total_final : x.total_final) ?? ""}</span>
                </Link>
              );
            })}
          </div>
        </div>
      </aside>

      <main key={sid} className="ws-center">
        <div className="ws-toolbar">
          {!present && <div className="seg" role="group" aria-label="View">
            <button aria-pressed={mode === "evidence"} onClick={() => setMode("evidence")}>Evidence</button>
            <button aria-pressed={mode === "mapping"} onClick={() => setMode("mapping")}>Answer mapping</button>
          </div>}
          <Btn size="sm" variant="ghost" disabled={zoom <= 60} onClick={() => setZoom(Math.max(60, zoom - 20))}>Zoom out</Btn>
          <button className="linkish" title="Fit to width" onClick={() => setZoom(100)}>{zoom}%</button>
          <Btn size="sm" variant="ghost" disabled={zoom >= 240} onClick={() => setZoom(Math.min(240, zoom + 20))}>Zoom in</Btn>
          {active ? <Btn size="sm" variant="ghost" onClick={() => setActive(null)}>Show all boxes</Btn> : null}
          <div className="spacer" />
          {!present && <><a className="btn small" href={`/api/submissions/${sid}/original.pdf`} target="_blank" rel="noreferrer">Original PDF</a>
          <a className="btn small" href={`/api/submissions/${sid}/annotated.pdf?basis=${s.status === "approved" || s.status === "published" ? "final" : "ai"}`} target="_blank" rel="noreferrer">{["approved", "published"].includes(s.status) ? "Final PDF" : "Suggested PDF"}</a></>}
        </div>
        {mode === "evidence" ? (
          <PageViewer pageCount={pageCount} pageUrl={(i) => `/api/submissions/${sid}/pages/${i}.png?dpi=130&v=${sub.data!.pages[i]?.rotation_correction ?? 0}`}
            boxes={boxes} activeCriterionId={active} scale={zoom} showNotes={false} excludedPages={excluded} pageSizes={sub.data!.pages}
            onBoxClick={(b) => { setActive(b.criterion_evaluation_id); }} />
        ) : (
          <MappingEditor sid={sid!} data={data} pageCount={pageCount} zoom={zoom} editable={editable || waiting} waiting={waiting} excluded={excluded} pages={sub.data.pages} onSaved={refreshAll} />
        )}
      </main>

      <aside className="ws-right" key={sid}>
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
  const [approvalError, setApprovalError] = useState("");
  const [history, setHistory] = useState<null | { at: string; user: string; field: string; old: unknown; new: unknown; reason: string }[]>(null);
  const missing = data.leaf_questions.filter((l) => !data.questions.some((q) => q.question_id === l.id));
  const max = data.exam.max_marks;  // under the paper's answering rules, not the sum of every question
  const pending = data.questions.filter(q => (q.requires_review || q.failed || q.is_mock) && !q.reviewed);
  const flagged = pending.length;
  const stale = data.questions.filter((q) => q.stale).length;
  return (
    <>
      <div className="ledger">
        <div className="stack tight" style={{ gap: 0 }}>
          <span className="side-label">Current total</span>
          <div className="row tight" style={{ alignItems: "baseline" }}>
            <span className="score">{fmt(s.total_final)}</span><span className="of">of {fmt(max)}</span>
          </div>
          <div className="notes">
            {s.total_ai !== null ? <span>Suggested {fmt(s.total_ai)}{s.total_ai !== s.total_final && s.total_final !== null ? ` · Change ${s.total_final > s.total_ai ? "+" : ""}${fmt(s.total_final - s.total_ai)}` : ""}</span> : null}
            {data.exam.rules ? <span>Counted: {data.exam.rules}</span> : null}
          </div>
        </div>
        <div className="spacer" />
        <div className="stack tight" style={{ alignItems: "flex-end" }}>
          {editable ? (
            <Btn variant="primary" disabled={busy || missing.length > 0 || stale > 0 || flagged > 0} title={flagged ? "Review every flagged question first" : missing.length ? "Some questions have no evaluation" : stale ? "Re-evaluate questions whose rubric changed" : undefined}
              onClick={() => {
                if (document.querySelector(".ws-right .editor, .ws-right [data-pending='true']")) {
                  setApprovalError("Finish saving or cancel outstanding edits before approval.");
                  return;
                }
                setApprovalError("");
                run(async () => { await post(`/submissions/${s.id}/approve`); await refreshAll(); });
              }}>
              Approve script
            </Btn>
          ) : s.status === "approved" || s.status === "published" ? (
            <Btn disabled={busy} onClick={() => {
              const reason = window.prompt(s.status === "published" ? "Reopening withdraws the published result from the student. Reason:" : "Reason for reopening:");
              if (reason !== null) run(async () => { await post(`/submissions/${s.id}/reopen`, { reason }); await refreshAll(); });
            }}>Reopen</Btn>
          ) : null}
          <Btn size="sm" variant="ghost" onClick={() => run(async () => setHistory(await get(`/submissions/${s.id}/history`)))}>Change history</Btn>
        </div>
      </div>
      <ErrorBanner error={error} />
      {approvalError && <Notice tone="warning">{approvalError}</Notice>}
      {processing ? <Notice tone="info">This script is being processed. The page refreshes by itself.</Notice> : null}
      {editable && <nav className="question-jumps" aria-label="Question review status">
        <strong>{flagged ? `${flagged} to review` : "All flags cleared"}</strong>
        {data.questions.map(q => <button key={q.id} className={pending.includes(q) ? "pending" : ""} onClick={() => {
          const el = document.getElementById("question-" + q.id);
          if (el?.getAttribute("aria-expanded") === "false") el.click();
          el?.scrollIntoView({block: "start", behavior: "smooth"});
          setActive(q.criteria.find(c => c.evidence.length && ["satisfied", "partial"].includes(c.final.status))?.id ?? null);
        }}>Q{q.question_number}{q.reviewed ? " ✓" : ""}</button>)}
      </nav>}
      {s.status === "approved" ? <Notice tone="success">Approved{s.approved_at ? ` ${fmtDate(s.approved_at)}` : ""}. Reopen to change marks.</Notice> : null}
      {s.status === "published" ? <Notice tone="success">Published to the student.</Notice> : null}
      {s.status === "needs_attention" || s.status === "failed" ? <Notice tone="error">{s.flags.find((f) => f.severity === "blocking")?.message ?? s.error ?? "This script needs attention before it can be evaluated. Open Details on the Scripts tab."}</Notice> : null}
      {missing.length ? <Notice tone="error">No evaluation yet for question(s) {missing.map((m) => m.number).join(", ")}.</Notice> : null}
      {stale ? <Notice tone="error">{stale} question(s) were evaluated with an older rubric. Re-evaluate them from the script's Details on the Scripts tab, or from the Overview tab.</Notice> : null}
      {data.questions.map((q) => (
        <QuestionCard key={q.id} q={q} step={data.exam.mark_step} editable={editable} active={active} setActive={setActive} onUpdate={onQuestionUpdate} />
      ))}
      {history ? (
        <Modal title="Change history" onClose={() => setHistory(null)} width={640}>
          {history.length === 0 ? <p className="muted">No mark changes recorded.</p> : (
            <table className="data">
              <tbody>
                {history.map((h, i) => (
                  <tr key={i}>
                    <td className="small nowrap top">{fmtDate(h.at)}<span className="cell-sub">{h.user}</span></td>
                    <td className="small top"><b>{h.field}</b>: {JSON.stringify(h.old)} to {JSON.stringify(h.new)}{h.reason ? <span className="cell-sub">“{h.reason}”</span> : null}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Modal>
      ) : null}
    </>
  );
}

function QuestionCard({ q, step, editable, active, setActive, onUpdate }: { q: QuestionEval; step: number; editable: boolean; active: string | null; setActive: (id: string | null) => void; onUpdate: (q: QuestionEval, t?: { total_final: number }) => void }) {
  const [open, setOpen] = useState(true);
  useEffect(() => {
    if (!active || !q.criteria.some(c => c.id === active)) return;
    setOpen(true);
    const frame = requestAnimationFrame(() => {
      const el = document.getElementById("crit-" + active);
      const panel = el?.closest(".ws-right");
      if (el && panel && window.innerWidth > 860)
        panel.scrollBy({ top: el.getBoundingClientRect().top - panel.getBoundingClientRect().top - panel.clientHeight * 0.38, behavior: "smooth" });
    });
    return () => cancelAnimationFrame(frame);
  }, [active, q.id]);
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
    <div data-pending={busy || fb !== q.final_feedback || note !== q.teacher_note} className={`qcard ${open ? "open" : ""}`}>
      <div id={"question-" + q.id} className="qc-head" onClick={() => setOpen(!open)} role="button" tabIndex={0} aria-expanded={open}
        onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setOpen(!open); } }}>
        <span className="q">Q{q.question_number}</span>
        <span className="fig"><b>{fmt(q.final_score)}</b> <span className="of">of {fmt(q.max_marks)}</span></span>
        {q.final_score !== q.ai_score ? <span className="meta">Suggested {fmt(q.ai_score)}</span> : null}
        <div className="spacer" />

        {q.failed ? <Tag label="Not evaluated" tone="error" /> : null}
        {q.stale ? <Tag label="Rubric changed" tone="error" /> : null}
        {(q.requires_review || q.is_mock || q.failed) && !q.reviewed ? <Tag label="Review" tone="warning" /> : null}
        {q.reviewed ? <Tag label="Reviewed" tone="success" /> : null}
        <Icon icon={(open ? "chevronDown" : "chevronRight") as never} size="sm" color="secondary" />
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
          <div className="stack tight" style={{ marginTop: "var(--spacing-2)" }}>
            <AreaField label="Feedback to student" value={fb} disabled={!editable} onChange={setFb} onBlur={() => fb !== q.final_feedback && saveQ({ final_feedback: fb })} />
            {showNote ? (
              <AreaField label="Private note" value={note} disabled={!editable} onChange={setNote} onBlur={() => note !== q.teacher_note && saveQ({ teacher_note: note })} />
            ) : null}
            {editable ? (
              <div className="row tight">
                <Check label="Reviewed" checked={q.reviewed} disabled={busy} onChange={(v) => saveQ({ reviewed: v })} />
                <div className="spacer" />
                {!q.is_mock && q.ai_feedback && q.ai_feedback !== fb ? <Btn size="sm" variant="ghost" onClick={() => { setFb(q.ai_feedback); saveQ({ final_feedback: q.ai_feedback }); }}>Use AI feedback</Btn> : null}
                {!showNote ? <Btn size="sm" variant="ghost" onClick={() => setNoteOpen(true)}>Add private note</Btn> : null}
              </div>
            ) : null}
          </div>
        </div>
      ) : null}
    </div>
  );
}

/** What needs the teacher's attention for the whole answer, one short line each; the rest opens on request.
 *  Notes about a single criterion are shown on that criterion, so they are not repeated here. */
function Attention({ q }: { q: QuestionEval }) {
  const [all, setAll] = useState(false);
  const keys = new Set(q.criteria.map((c) => c.key));
  const items = [
    ...(q.identification?.needs_review ? ["Check that the right writing was matched to this question (Answer mapping tab)."] : []),
    ...q.review_reasons
      .filter(r => !q.is_mock || !/demo mode|keyword matching/i.test(r))
      .map((r) => r.replace(/^[•\s]+/, ""))
      // Older evaluations: mapping notes and per-criterion notes ("C3: …") were copied up to the question.
      .filter((r) => !/^question identification is uncertain/i.test(r) && !/^check that the right writing/i.test(r))
      .filter((r) => !(r.match(/\b[A-Z]{1,3}\d{1,2}\b/g) ?? []).some((k) => keys.has(k)))
      .map((r) => brief(r, 1, 160)),
  ].filter((v, i, a) => v && a.indexOf(v) === i);
  if (!items.length) return null;
  const shown = all ? items : items.slice(0, 2);
  return (
    <div className="attention">
      {shown.map((r) => <div key={r} className="row tight" style={{ alignItems: "flex-start" }}><Icon icon={"warning" as never} size="sm" color="warning" /><span>{r}</span></div>)}
      {items.length > 2 ? <button className="linkish" onClick={() => setAll(!all)} style={{ alignSelf: "flex-start" }}>{all ? "Show less" : `${items.length - 2} more`}</button> : null}
    </div>
  );
}

function CriterionCard({ c, step, editable, active, onActivate, onUpdate }: { c: CriterionEval; step: number; editable: boolean; active: boolean; onActivate: () => void; onUpdate: (q: QuestionEval, t?: { total_final: number }) => void }) {
  const [marks, setMarks] = useState(String(c.final.marks));
  const [reason, setReason] = useState(c.final.reason);
  const [comment, setComment] = useState(c.teacher_comment);
  const [why, setWhy] = useState("");
  const [editing, setEditing] = useState(false);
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
  const statusCls = c.final.status === "cannot_determine" || c.final.status === "unreadable" ? "cannot_determine" : c.final.status;
  return (
    <div id={`crit-${c.id}`} className={`crit-row ${statusCls} ${active ? "active" : ""}`}
      onClick={(e) => { if ((e.target as HTMLElement).closest("input,textarea,button,select,[role=combobox],.editor")) return; onActivate(); }}>
      <div className="crit-top">
        <button className="t criterion-link" aria-pressed={active} onClick={onActivate}>{c.title}</button>
        <CriterionBadge status={c.final.status} />
        <span className="fig"><b>{fmt(c.final.marks)}</b><span className="of">/{fmt(c.max_marks)}</span></span>
        {editable && !editing ? <Btn size="sm" variant="ghost" onClick={(e) => { e.stopPropagation(); setEditing(true); setWhy(""); }}>Adjust</Btn> : null}
      </div>
      {c.final.reason ? <div className="c-reason">{active ? c.final.reason : brief(c.final.reason)}</div> : null}
      {active && <p className="meta">{c.evidence.length ? "Evidence on page " + [...new Set(c.evidence.map(e => e.page_index + 1))].join(", ") : "No linked evidence. Check the original answer."}</p>}
      {c.ai.requires_review && !c.overridden && c.ai.review_reason && !c.ai.review_reason.startsWith("Demo mode") ? <div className="c-flag">{brief(c.ai.review_reason, 1, 140)}</div> : null}
      {(c.ai.status === "satisfied" || c.ai.status === "partial") && !c.evidence.length ? <div className="c-flag">Not located on the page.</div> : null}
      {c.overridden ? <div className="c-changed">Adjusted · suggested {fmt(c.ai.marks)}/{fmt(c.max_marks)}</div> : null}
      {c.teacher_comment && !editing ? <div className="meta">Note: {c.teacher_comment}</div> : null}
      {editable && editing ? (
        <div className="editor" onClick={(e) => e.stopPropagation()}>
          <div className="row tight" style={{ alignItems: "flex-end" }}>
            <TextField label="Marks" numeric size="sm" width={88} value={marks} onChange={setMarks} description={`of ${fmt(c.max_marks)}, steps of ${step}`} />
            <Btn size="sm" variant="ghost" onClick={() => setMarks("0")}>None</Btn>
            <Btn size="sm" variant="ghost" onClick={() => setMarks(String(c.max_marks))}>Full</Btn>
            {c.ai.marks !== Number(marks) ? <Btn size="sm" variant="ghost" onClick={() => { setMarks(String(c.ai.marks)); setReason(c.ai.reason.startsWith("[DEMO:") ? "" : c.ai.reason); }}>Reset</Btn> : null}
          </div>
          <AreaField label="Explanation for the student" value={reason} onChange={setReason} />
          <TextField label="Private comment" value={comment} onChange={setComment} size="sm" />
          <TextField label="Reason for change" description="Optional, kept in the audit log" value={why} onChange={setWhy} size="sm" />
          <ErrorBanner error={error} />
          <div className="row tight">
            {Number(marks) === 0 ? <Btn size="sm" variant="ghost" disabled={busy} onClick={() => save({ status: "cannot_determine" })} title="Mark as not determinable (0 marks)">Cannot determine</Btn> : null}
            <div className="spacer" />
            <Btn size="sm" onClick={() => { setEditing(false); setMarks(String(c.final.marks)); setReason(c.final.reason); setComment(c.teacher_comment); }}>Cancel</Btn>
            <Btn size="sm" variant="primary" disabled={busy || !dirty || !marks.trim() || !Number.isFinite(Number(marks))} onClick={() => save()}>Save</Btn>
          </div>
        </div>
      ) : null}
    </div>
  );
}

function PenaltyRow({ p, step, editable, onUpdate }: { p: PenaltyEval; step: number; editable: boolean; onUpdate: (q: QuestionEval, t?: { total_final: number }) => void }) {
  const { busy, error, run } = useAction();
  const [amount, setAmount] = useState(String(p.final_marks));
  useEffect(() => setAmount(String(p.final_marks)), [p.final_marks]);
  const set = (applied: boolean, marks?: number) => run(async () => {
    const r = await patch<{ question: QuestionEval; total_final: number }>(`/penalty-evaluations/${p.id}`, { applied, marks });
    onUpdate(r.question, { total_final: r.total_final });
  });
  return (
    <div data-pending={busy || (p.final_applied && Number(amount) !== p.final_marks)} className={`crit-row penalty static ${p.final_applied ? "applied" : ""}`}>
      <div className="crit-top">
        <span className="t">Deduction: {p.description}</span>
        <span className="fig">{p.final_applied ? `−${fmt(p.final_marks)}` : <span className="meta">Not applied</span>}</span>
      </div>
      <div className="ai-line">Suggested deduction: {p.ai_applied ? `applied −${fmt(p.ai_marks)}` : "not applied"}{p.ai_reason ? `. ${p.ai_reason}` : ""}</div>
      {editable ? (
        <div className="row tight" style={{ marginTop: "var(--spacing-2)", alignItems: "flex-end" }}>
          <Check label="Apply this deduction" checked={p.final_applied} disabled={busy} onChange={(v) => set(v, v ? p.max_marks : undefined)} />
          {p.final_applied && p.max_marks > step ? (
            <>
              <div className="spacer" />
              <TextField label="Amount" hideLabel numeric size="sm" width={72} value={amount} onChange={setAmount}
                onEnter={() => Number(amount) !== p.final_marks && set(true, Number(amount))} />
              {Number(amount) !== p.final_marks ? <Btn size="sm" onClick={() => set(true, Number(amount))}>Set</Btn> : null}
            </>
          ) : null}
        </div>
      ) : null}
      <ErrorBanner error={error} />
    </div>
  );
}

function MappingEditor({ sid, data, pageCount, zoom, editable, waiting, excluded, pages, onSaved }: { sid: string; data: EvaluationDetail; pageCount: number; zoom: number; editable: boolean; waiting: boolean; excluded: Set<number>; pages: PageInfo[]; onSaved: () => Promise<void> }) {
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
      <div className="card tight stack tight" style={{ marginBottom: "var(--spacing-3)" }}>
        <p className="meta">
          Each box is a text region found on the page. Green regions belong to the question shown in their corner.
          Click regions (Shift-click to add more) and assign them to a question. Saving re-evaluates only the questions whose answer changed.
        </p>
        <ErrorBanner error={error || layout.error} />
        {msg ? <Notice tone="success">{msg}</Notice> : null}
        <div className="row wrap tight">
          <span className="meta num">{sel.size} selected</span>
          <Choice label="Question" hideLabel size="sm" width={110} value={target} onChange={setTarget}
            options={data.leaf_questions.map((q) => ({ value: q.id, label: `Q${q.number}` }))} />
          <Btn size="sm" disabled={!sel.size || !editable} onClick={() => assign(target)}>{`Assign to Q${numById[target] ?? ""}`}</Btn>
          <Btn size="sm" variant="ghost" disabled={!sel.size || !editable} onClick={() => assign(null)}>Unassign</Btn>
          <div className="spacer" />
          <Btn size="sm" variant="ghost" disabled={current === original} onClick={() => layout.reload()}>Discard</Btn>
          <Btn size="sm" variant="primary" disabled={busy || !editable || (current === original && !waiting) || !map} onClick={() => run(async () => {
            const r = await put<{ changed: number }>(`/submissions/${sid}/assignments`, { assignments: map });
            setMsg(waiting ? "Saved. Marking every question with this mapping…" : r.changed ? `Saved. Re-evaluating ${r.changed} question(s)…` : "Saved; no answers changed.");
            await layout.reload();
            await onSaved();
          })}>{waiting ? "Save mapping and mark" : "Save mapping"}</Btn>
        </div>
        {!editable ? <div className="warn-text">The mapping can be changed only while the script is under review.</div> : null}
      </div>
      <PageViewer pageCount={pageCount} scale={zoom} excludedPages={excluded} pageSizes={pages}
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
