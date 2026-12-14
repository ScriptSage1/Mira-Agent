import { useEffect, useState } from "react";
import { del, get, post, put } from "../api";
import { AreaField, Btn, Check, Choice, ErrorBanner, FileButton, MARK_STEP_HINT, Modal, Notice, Tag, TextField, useAction } from "../components/ui";
import type { Criterion, ExamDetail, Penalty, Question } from "../types";
import type { ExamTabProps } from "./ExamPage";

const TYPES = ["descriptive", "mathematical", "programming", "diagram", "multi_step", "short"];
const TYPE_LABELS: Record<string, string> = {
  descriptive: "Descriptive", mathematical: "Mathematical", programming: "Programming", diagram: "Diagram", multi_step: "Multi-step", short: "Short answer",
};
const TYPE_OPTIONS = TYPES.map((t) => ({ value: t, label: TYPE_LABELS[t] }));

export default function ExamSetup({ exam, reload }: ExamTabProps) {
  return (
    <div className="stack">
      <ValidationSummary exam={exam} />
      <div className="grid cols-2" style={{ alignItems: "start" }}>
        <QuestionPaper exam={exam} reload={reload} />
        <MarkingScheme exam={exam} reload={reload} />
      </div>
      <Questions exam={exam} reload={reload} />
      <AnsweringRules exam={exam} reload={reload} />
      <ExamDetails exam={exam} reload={reload} />
    </div>
  );
}

function ValidationSummary({ exam }: { exam: ExamDetail }) {
  const v = exam.validation;
  const qErrors = Object.values(v.questions).reduce((n, q) => n + q.errors.length, 0);
  if (v.ready && !v.exam_warnings.length)
    return <Notice tone="success">The questions and rubrics are complete. {v.rules ? `Under the answering rules a student can score ${v.questions_total}` : `Questions total ${v.questions_total}`} of {exam.max_marks} marks.</Notice>;
  return (
    <Notice tone={v.ready ? "warning" : "error"}>
      {v.ready ? "Ready, with warnings." : "Not ready for evaluation."}{" "}
      {[...v.exam_errors, ...v.exam_warnings].join(" ")}
      {qErrors ? ` ${qErrors} problem(s) in the questions below.` : ""}
    </Notice>
  );
}

function ExamDetails({ exam, reload }: ExamTabProps) {
  const [open, setOpen] = useState(false);
  const [f, setF] = useState(() => toForm(exam));
  useEffect(() => setF(toForm(exam)), [exam]);
  const { busy, error, run } = useAction();
  const set = (k: keyof ReturnType<typeof toForm>) => (v: string) => setF({ ...f, [k]: v });
  return (
    <div className="card">
      <div className="card-head">
        <h2>Examination details</h2>
        <div className="spacer" />
        <Btn size="sm" onClick={() => setOpen(!open)}>{open ? "Close" : "Edit"}</Btn>
      </div>
      {!open ? (
        <div className="facts">
          <span>Maximum {exam.max_marks} marks</span>
          <span>Mark step {exam.mark_step}</span>
          <span>Files kept {exam.retention_days} days</span>
          <span>{exam.instructions ? `Instructions: ${exam.instructions.slice(0, 120)}` : "No general instructions"}</span>
        </div>
      ) : (
        <form className="stack" onSubmit={(e) => {
          e.preventDefault();
          run(async () => {
            await put(`/exams/${exam.id}`, { ...f, exam_date: f.exam_date || null, max_marks: Number(f.max_marks), mark_step: Number(f.mark_step), retention_days: Number(f.retention_days) });
            await reload();
            setOpen(false);
          });
        }}>
          <ErrorBanner error={error} />
          <div className="grid cols-4">
            <TextField label="Name" value={f.name} onChange={set("name")} required />
            <TextField label="Subject" placeholder="For example: Software Engineering (20CS31001)" value={f.subject} onChange={set("subject")} />
            <TextField label="Semester" value={f.semester} onChange={set("semester")} />
            <label className="native-field">Date<input className="native" type="date" value={f.exam_date} onChange={(e) => set("exam_date")(e.target.value)} /></label>
            <TextField label="Maximum marks" numeric value={f.max_marks} onChange={set("max_marks")} />
            <TextField label="Mark step" hint={MARK_STEP_HINT} numeric value={f.mark_step} onChange={set("mark_step")} />
            <TextField label="Keep files (days)" numeric value={f.retention_days} onChange={set("retention_days")} />
          </div>
          <AreaField label="General marking instructions" value={f.instructions} onChange={set("instructions")} rows={3}
            description="Changing the instructions or mark step changes every rubric: existing evaluations become out of date." />
          <div className="row"><div className="spacer" /><Btn variant="primary" type="submit" disabled={busy}>Save</Btn></div>
        </form>
      )}
    </div>
  );
}

function toForm(e: ExamDetail) {
  return { name: e.name, subject: e.subject, course: e.course, semester: e.semester, exam_date: e.exam_date ?? "",
    max_marks: String(e.max_marks), mark_step: String(e.mark_step), retention_days: String(e.retention_days), instructions: e.instructions };
}

interface Draft { number: string; parent_number: string | null; text: string; max_marks: number | null; question_type: string; keep?: boolean }
interface Extracted { method: string; note: string; questions: Draft[]; answer_count: number | null; choice_groups: string[][] }

const DOC_TYPES = "application/pdf,image/jpeg,image/png,image/webp,image/tiff";

function uploadForm(files: File[]) {
  const fd = new FormData();
  files.forEach((f) => fd.append("file", f));
  return fd;
}

/** Best possible score under "best N" and alternative groups, from main-question marks. */
function achievable(mains: { number: string; marks: number }[], count: number | null, groups: string[][]) {
  const grouped = new Set(groups.flat());
  const units = mains.filter((m) => !grouped.has(m.number)).map((m) => m.marks);
  for (const g of groups) units.push(Math.max(0, ...mains.filter((m) => g.includes(m.number)).map((m) => m.marks)));
  units.sort((a, b) => b - a);
  return { choices: units.length, max: (count ? units.slice(0, count) : units).reduce((n, x) => n + x, 0) };
}

function draftMains(qs: Draft[]) {
  const marks = new Map<string, number>();
  for (const q of qs) {
    const main = q.parent_number || q.number;
    if (!q.parent_number && q.max_marks != null && qs.every((x) => x.parent_number !== q.number)) marks.set(main, q.max_marks);
    else if (q.parent_number) marks.set(main, (marks.get(main) ?? 0) + (q.max_marks ?? 0));
    else if (!marks.has(main)) marks.set(main, 0);
  }
  return [...marks].map(([number, m]) => ({ number, marks: m }));
}

const numText = (n: number | null | undefined) => (n === null || n === undefined ? "" : String(n));

function QuestionPaper({ exam, reload }: ExamTabProps) {
  const { busy, error, run } = useAction();
  const [drafts, setDrafts] = useState<Extracted | null>(null);
  const [useCount, setUseCount] = useState(true);
  const [useGroups, setUseGroups] = useState<boolean[]>([]);
  const kept = drafts ? drafts.questions.filter((q) => q.keep) : [];
  const groups = drafts ? drafts.choice_groups.filter((_, i) => useGroups[i]) : [];
  const count = drafts && useCount ? drafts.answer_count : null;
  const preview = drafts ? achievable(draftMains(kept), count, groups) : null;
  const off = !!preview && !!exam.max_marks && Math.abs(preview.max - exam.max_marks) > 1e-9;
  return (
    <div className="card">
      <div className="card-head">
        <h2>Question paper</h2>
        {exam.has_question_paper ? <a className="small" href={`/api/exams/${exam.id}/question-paper`} target="_blank" rel="noreferrer">View</a> : null}
      </div>
      <div className="stack">
        <p className="muted">Upload the paper as a PDF or as photos of its pages (JPG or PNG, every page at once). Extracted questions are drafts: check them before adding.</p>
        <ErrorBanner error={error} />
        <div className="row wrap tight">
          <FileButton size="sm" multiple accept={DOC_TYPES} label={exam.has_question_paper ? "Replace paper" : "Upload paper"} onFiles={(files) => run(async () => {
            await post(`/exams/${exam.id}/question-paper`, uploadForm(files));
            await reload();
          })} />
          <Btn size="sm" variant={exam.has_question_paper && !exam.questions.length ? "primary" : "secondary"} disabled={!exam.has_question_paper || busy} onClick={() => run(async () => {
            const r = await post<Extracted>(`/exams/${exam.id}/question-paper/extract`);
            setDrafts({ ...r, questions: r.questions.map((q) => ({ ...q, keep: true })) });
            setUseCount(true);
            setUseGroups(r.choice_groups.map(() => true));
          })}>{busy ? "Reading…" : "Extract questions"}</Btn>
        </div>
      </div>
      {drafts ? (
        <Modal title="Review extracted questions" onClose={() => setDrafts(null)} width={760}>
          <Notice tone="info">{drafts.note} ({drafts.method === "model" ? "read by the AI model" : drafts.method === "heuristic" ? "split by question numbers" : "nothing extracted"})</Notice>
          {drafts.answer_count || drafts.choice_groups.length ? (
            <div className="well stack tight">
              <h3>Answering rules printed on the paper</h3>
              {drafts.answer_count ? (
                <Check label={`Answer any ${drafts.answer_count}: count each student's best ${drafts.answer_count} questions`} checked={useCount} onChange={setUseCount} />
              ) : null}
              {drafts.choice_groups.map((g, i) => (
                <Check key={i} label={`Question ${g.join(" or ")}: alternatives, count the better one`} checked={!!useGroups[i]}
                  onChange={(v) => setUseGroups(useGroups.map((x, j) => (j === i ? v : x)))} />
              ))}
              {preview ? (
                <p className={off ? "warn-text" : "meta"}>
                  With these ticked a student can score at most {preview.max} of {exam.max_marks} marks
                  {count && count > preview.choices ? ` (the paper asks for ${count} answers but offers ${preview.choices} choices)` : ""}.
                  {off ? " Untick the rule that doesn't apply." : ""}
                </p>
              ) : null}
            </div>
          ) : null}
          {drafts.questions.length === 0 ? <p className="muted">No questions found.</p> : null}
          <div>
            {drafts.questions.map((q, i) => (
              <div key={i} className={`crit ${q.parent_number ? "indent" : ""}`}>
                <div className="row tight" style={{ alignItems: "flex-end" }}>
                  <Check label={`Keep question ${q.number}`} hideLabel checked={!!q.keep} onChange={(v) => upd(i, { keep: v })} />
                  <TextField label="Number" size="sm" width={72} value={q.number} onChange={(v) => upd(i, { number: v })} />
                  <TextField label="Part of" size="sm" width={72} value={q.parent_number ?? ""} onChange={(v) => upd(i, { parent_number: v || null })} />
                  <TextField label="Marks" size="sm" width={72} numeric value={numText(q.max_marks)} onChange={(v) => upd(i, { max_marks: v === "" ? null : Number(v) })} />
                  <Choice label="Type" size="sm" width={160} value={q.question_type} options={TYPE_OPTIONS} onChange={(v) => upd(i, { question_type: v })} />
                </div>
                <AreaField label={`Text of question ${q.number}`} hideLabel value={q.text} onChange={(v) => upd(i, { text: v })} />
                {q.max_marks === null && !drafts.questions.some((x) => x.parent_number === q.number) ? <p className="warn-text">No marks found: enter them.</p> : null}
              </div>
            ))}
          </div>
          <div className="row">
            <span className="meta">Main questions are created for their parts. Numbers already on the exam are skipped.</span>
            <div className="spacer" />
            <Btn onClick={() => setDrafts(null)}>Cancel</Btn>
            <Btn variant="primary" disabled={busy || !kept.length} onClick={() => run(async () => {
              await post(`/exams/${exam.id}/questions/bulk`, { questions: kept.map((q) => ({ ...q, max_marks: q.max_marks ?? 0 })), answer_count: count, choice_groups: groups });
              setDrafts(null);
              await reload();
            })}>{`Add ${kept.length} question${kept.length === 1 ? "" : "s"}`}</Btn>
          </div>
        </Modal>
      ) : null}
    </div>
  );

  function upd(i: number, patch: Partial<Draft>) {
    setDrafts((d) => d && { ...d, questions: d.questions.map((q, j) => (j === i ? { ...q, ...patch } : q)) });
  }
}

/** "Answer any N" and alternatives, changed with a click. Saved immediately; totals are recounted. */
function AnsweringRules({ exam, reload }: ExamTabProps) {
  const { busy, error, run } = useAction();
  const mains = [...exam.questions].filter((q) => !q.parent_id).sort((a, b) => a.order_index - b.order_index);
  const groupMap = new Map<string, string[]>();
  for (const q of mains) if (q.choice_group) groupMap.set(q.choice_group, [...(groupMap.get(q.choice_group) ?? []), q.number]);
  const groups = [...groupMap.values()];
  const [pair, setPair] = useState<[string, string]>(["", ""]);
  if (mains.length < 2) return null;
  const save = (answer_count: number | null, choice_groups: string[][]) => run(async () => {
    await put(`/exams/${exam.id}/choice-rules`, { answer_count, choice_groups });
    await reload();
  });
  const grouped = new Set(groups.flat());
  const free = mains.filter((q) => !grouped.has(q.number));
  const freeOptions = [{ value: "", label: "Choose" }, ...free.map((q) => ({ value: q.number, label: `Q${q.number}` }))];
  const v = exam.validation;
  return (
    <div className="card">
      <div className="card-head">
        <h2>Answering rules</h2>
        <span className="aside">{v.rules ? `Counted: ${v.rules}` : "Every question counts"}</span>
      </div>
      <ErrorBanner error={error} />
      <div className="stack tight">
        <div className="row tight wrap">
          <Check label="Students answer only some questions. Count each student's best" checked={!!exam.answer_count} disabled={busy}
            onChange={(on) => save(on ? Math.min(mains.length, Math.max(1, exam.answer_count ?? mains.length - 1)) : null, groups)} />
          <Choice label="Number of questions counted" hideLabel size="sm" width={72} disabled={busy || !exam.answer_count}
            value={exam.answer_count ? String(exam.answer_count) : ""} placeholder="–"
            options={mains.map((_, i) => ({ value: String(i + 1), label: String(i + 1) }))} onChange={(x) => save(Number(x), groups)} />
          <span>questions</span>
        </div>
        {groups.map((g, i) => (
          <Check key={g.join("/")} label={`Question ${g.join(" or ")}: alternatives, count the better one`} checked disabled={busy}
            onChange={() => save(exam.answer_count, groups.filter((_, j) => j !== i))} />
        ))}
        {free.length >= 2 ? (
          <div className="row tight wrap">
            <span className="muted">Make alternatives:</span>
            <Choice label="First alternative" hideLabel size="sm" width={110} value={pair[0]} options={freeOptions} onChange={(x) => setPair([x, pair[1]])} />
            <span className="muted">or</span>
            <Choice label="Second alternative" hideLabel size="sm" width={110} value={pair[1]} options={freeOptions} onChange={(x) => setPair([pair[0], x])} />
            <Btn size="sm" disabled={busy || !pair[0] || !pair[1] || pair[0] === pair[1]} onClick={() => { save(exam.answer_count, [...groups, pair]); setPair(["", ""]); }}>Add</Btn>
          </div>
        ) : null}
        <p className="meta">
          Under these rules a student can score at most <b className="num">{v.questions_total}</b> of {exam.max_marks} marks (the paper carries {v.paper_total}).
          When a student answers more than required, the best answers count.
        </p>
      </div>
    </div>
  );
}

interface SchemeCriterion { title: string; max_marks: number; description: string; partial_rules: { condition: string; marks: number }[]; alternatives: string }
interface SchemeDraft { question_id: string; number: string; question_marks: number; existing_criteria: number; criteria: SchemeCriterion[]; criteria_total: number; problems: string[]; keep?: boolean }
interface SchemeResult { method: string; note: string; rubrics: SchemeDraft[]; unmatched: string[]; missing: string[]; general_notes: string[]; unreadable: string[] }

function MarkingScheme({ exam, reload }: ExamTabProps) {
  const { busy, error, run } = useAction();
  const [res, setRes] = useState<SchemeResult | null>(null);
  const [notes, setNotes] = useState(true);
  const leaves = exam.questions.filter((q) => !exam.questions.some((c) => c.parent_id === q.id));
  const upd = (i: number, f: (d: SchemeDraft) => SchemeDraft) => setRes((r) => r && { ...r, rubrics: r.rubrics.map((d, j) => (j === i ? f(d) : d)) });
  const updC = (i: number, k: number, patch: Partial<SchemeCriterion>) => upd(i, (d) => {
    const criteria = d.criteria.map((c, j) => (j === k ? { ...c, ...patch } : c));
    const total = criteria.reduce((n, c) => n + (Number(c.max_marks) || 0), 0);
    return { ...d, criteria, criteria_total: total, problems: Math.abs(total - d.question_marks) < 1e-9 ? [] : [`Criteria add up to ${total}; the part is worth ${d.question_marks}.`] };
  });
  const chosen = res ? res.rubrics.filter((d) => d.keep) : [];
  return (
    <div className="card">
      <div className="card-head">
        <h2>Marking scheme</h2>
        {exam.has_marking_scheme ? <a className="small" href={`/api/exams/${exam.id}/marking-scheme`} target="_blank" rel="noreferrer">View</a> : null}
      </div>
      <div className="stack">
        <p className="muted">
          Upload your own marking scheme (typed, or handwritten and photographed, every page at once) after adding the questions.
          It is read into draft rubrics, one per part, exactly as written. Nothing changes until you apply them.
        </p>
        <ErrorBanner error={error} />
        <div className="row wrap tight">
          <FileButton size="sm" multiple accept={DOC_TYPES} label={exam.has_marking_scheme ? "Replace scheme" : "Upload scheme"} onFiles={(files) => run(async () => {
            await post(`/exams/${exam.id}/marking-scheme`, uploadForm(files));
            await reload();
          })} />
          <Btn size="sm" disabled={!exam.has_marking_scheme || !leaves.length || busy} onClick={() => run(async () => {
            const r = await post<SchemeResult>(`/exams/${exam.id}/marking-scheme/extract`);
            setRes({ ...r, rubrics: r.rubrics.map((d) => ({ ...d, keep: true })) });
            setNotes(true);
          })}>{busy ? "Reading…" : "Read into rubrics"}</Btn>
        </div>
      </div>
      {res ? (
        <Modal title="Review rubrics from the marking scheme" onClose={() => setRes(null)} width={760}>
          <Notice tone={res.method === "none" ? "error" : "info"}>{res.note}</Notice>
          {res.unreadable.length ? <Notice tone="error">Could not read: {res.unreadable.join("; ")}</Notice> : null}
          {res.missing.length && res.method !== "none" ? <p className="warn-text">No rubric found for: {res.missing.join(", ")}.</p> : null}
          {res.unmatched.length ? <p className="warn-text">The scheme also mentions {res.unmatched.join(", ")}, which are not questions on this exam.</p> : null}
          {res.general_notes.length ? (
            <div className="well">
              <Check label="Add to the general marking instructions" description={res.general_notes.join(" ")} checked={notes} onChange={setNotes} />
            </div>
          ) : null}
          <div>
            {res.rubrics.map((d, i) => (
              <div key={d.question_id} className="crit">
                <div className="row tight">
                  <Check label={`Q${d.number}`} checked={!!d.keep} onChange={(v) => upd(i, (x) => ({ ...x, keep: v }))} />
                  <span className={d.problems.length ? "warn-text" : "meta"}>{d.criteria.length} criteria, {d.criteria_total} of {d.question_marks} marks</span>
                  <div className="spacer" />
                  {d.existing_criteria ? <Tag label={`Replaces ${d.existing_criteria} existing`} tone="warning" /> : null}
                </div>
                {d.problems.map((p) => <p key={p} className="warn-text">{p} Correct the marks below or fix the part's marks.</p>)}
                {d.criteria.map((c, k) => (
                  <div key={k} className="crit indent">
                    <div className="row tight" style={{ alignItems: "flex-end" }}>
                      <div style={{ flex: 1 }}><TextField label={`Criterion ${k + 1}`} size="sm" value={c.title} onChange={(v) => updC(i, k, { title: v })} width="100%" /></div>
                      <TextField label="Marks" size="sm" width={72} numeric value={String(c.max_marks)} onChange={(v) => updC(i, k, { max_marks: Number(v) })} />
                    </div>
                    <AreaField label="What a correct answer must show" hideLabel value={c.description} onChange={(v) => updC(i, k, { description: v })} />
                    {c.partial_rules.length ? <p className="meta">Partial credit: {c.partial_rules.map((r) => `${r.condition} = ${r.marks}`).join("; ")}</p> : null}
                    {c.alternatives ? <p className="meta">Also accept: {c.alternatives}</p> : null}
                  </div>
                ))}
              </div>
            ))}
          </div>
          <div className="row">
            <span className="meta">Applying replaces the selected parts' criteria. Deductions are kept.</span>
            <div className="spacer" />
            <Btn onClick={() => setRes(null)}>Cancel</Btn>
            <Btn variant="primary" disabled={busy || !chosen.length} onClick={() => run(async () => {
              await post(`/exams/${exam.id}/rubrics/bulk`, {
                rubrics: chosen.map((d) => ({ question_id: d.question_id, criteria: d.criteria.map((c) => ({ ...c, full_credit: "", common_mistakes: "", instructions: "" })) })),
                append_instructions: notes ? res.general_notes.join(" ") : "",
              });
              setRes(null);
              await reload();
            })}>{`Apply ${chosen.length} rubric${chosen.length === 1 ? "" : "s"}`}</Btn>
          </div>
        </Modal>
      ) : null}
    </div>
  );
}

function Questions({ exam, reload }: ExamTabProps) {
  const { busy, error, run } = useAction();
  const [adding, setAdding] = useState<{ parent: Question | null } | null>(null);
  const ordered = [...exam.questions].sort((a, b) => a.order_index - b.order_index);
  const hasChildren = new Set(exam.questions.map((q) => q.parent_id).filter(Boolean));
  const move = (q: Question, dir: -1 | 1) => run(async () => {
    const ids = ordered.map((x) => x.id);
    const i = ids.indexOf(q.id);
    const j = i + dir;
    if (j < 0 || j >= ids.length) return;
    [ids[i], ids[j]] = [ids[j], ids[i]];
    await post(`/exams/${exam.id}/questions/reorder`, { ids });
    await reload();
  });
  const v = exam.validation;
  return (
    <div className="card">
      <div className="card-head">
        <h2>Questions and rubrics</h2>
        <span className="aside num">{v.rules ? `${v.paper_total} marks on the paper, ${v.questions_total} of ${exam.max_marks} counted` : `${v.questions_total} of ${exam.max_marks} marks`}</span>
        <div className="spacer" />
        <Btn size="sm" variant="primary" onClick={() => setAdding({ parent: null })}>Add question</Btn>
      </div>
      <ErrorBanner error={error} />
      <p className="muted prose" style={{ marginBottom: "var(--spacing-3)" }}>
        The rubric is the evaluation contract: the AI awards marks only for the criteria written here and may not add requirements.
        Questions with sub-questions are marked through their sub-questions.
      </p>
      {ordered.length === 0 ? <div className="empty">No questions yet. Extract them from the question paper or add them one at a time.</div> : null}
      <div className="qlist">
        {ordered.map((q, i) => (
          <QuestionRow key={q.id} exam={exam} q={q} isParent={hasChildren.has(q.id)} reload={reload} first={i === 0} last={i === ordered.length - 1}
            onMove={(d) => move(q, d)} busy={busy} onAddSub={() => setAdding({ parent: q })} />
        ))}
      </div>
      {adding ? <QuestionForm exam={exam} parent={adding.parent} onClose={() => setAdding(null)} reload={reload} /> : null}
    </div>
  );
}

function QuestionRow({ exam, q, isParent, reload, onMove, busy, onAddSub, first, last }: { exam: ExamDetail; q: Question; isParent: boolean; reload: () => Promise<void>; onMove: (d: -1 | 1) => void; busy: boolean; onAddSub: () => void; first: boolean; last: boolean }) {
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(false);
  const v = exam.validation.questions[q.id] ?? { errors: [], warnings: [] };
  const { error, run } = useAction();
  const critTotal = q.criteria.reduce((n, c) => n + c.max_marks, 0);
  const facts = [
    `${q.max_marks} marks`,
    TYPE_LABELS[q.question_type] ?? q.question_type,
    q.choice_group ? `alternatives ${q.choice_group.replace(/\//g, " or ")}` : "",
    isParent ? "marked through sub-questions" : `${q.criteria.length} criteria (${critTotal} marks)`,
    q.penalties.length ? `${q.penalties.length} deduction${q.penalties.length === 1 ? "" : "s"}` : "",
  ].filter(Boolean);
  return (
    <div className={`qrow ${q.parent_id ? "child" : ""}`}>
      <div className="qhead">
        <span className="qnum">Q{q.number}</span>
        <div className="qmain">
          <span className="qtext">{q.text || <span className="muted">No question text</span>}</span>
          <span className="facts">{facts.map((f) => <span key={f}>{f}</span>)}</span>
        </div>
        {v.errors.length ? <Tag label={`${v.errors.length} problem${v.errors.length === 1 ? "" : "s"}`} tone="error" /> : v.warnings.length ? <Tag label={`${v.warnings.length} warning${v.warnings.length === 1 ? "" : "s"}`} tone="warning" /> : <Tag label="Ready" tone="success" />}
        <span className="actions">
          <Btn size="sm" variant="ghost" icon="arrowUp" iconOnly title="Move up" disabled={busy || first} onClick={() => onMove(-1)}>Move up</Btn>
          <Btn size="sm" variant="ghost" icon="arrowDown" iconOnly title="Move down" disabled={busy || last} onClick={() => onMove(1)}>Move down</Btn>
          {!q.parent_id ? <Btn size="sm" variant="ghost" onClick={onAddSub}>Add part</Btn> : null}
          <Btn size="sm" variant="ghost" onClick={() => setEditing(true)}>Edit</Btn>
          <Btn size="sm" variant="ghost" onClick={() => window.confirm(`Delete question ${q.number}${isParent ? " and its sub-questions" : ""}? Evaluations of it are deleted too.`) && run(async () => { await del(`/exams/${exam.id}/questions/${q.id}`); await reload(); })}>Delete</Btn>
          {!isParent ? <Btn size="sm" onClick={() => setOpen(!open)}>{open ? "Close rubric" : "Rubric"}</Btn> : null}
        </span>
      </div>
      <ErrorBanner error={error} />
      {(v.errors.length || v.warnings.length) && !open ? (
        <div className="qnotes">
          {v.errors.map((e) => <span key={e} className="error-text">{e}</span>)}
          {v.warnings.map((e) => <span key={e} className="warn-text">{e}</span>)}
        </div>
      ) : null}
      {open && !isParent ? <div className="qbody"><RubricEditor exam={exam} q={q} reload={reload} /></div> : null}
      {editing ? <QuestionForm exam={exam} existing={q} parent={exam.questions.find((x) => x.id === q.parent_id) ?? null} onClose={() => setEditing(false)} reload={reload} /> : null}
    </div>
  );
}

function QuestionForm({ exam, existing, parent, onClose, reload }: { exam: ExamDetail; existing?: Question; parent: Question | null; onClose: () => void; reload: () => Promise<void> }) {
  const [f, setF] = useState({
    number: existing?.number ?? (parent ? `${parent.number}${String.fromCharCode(97 + exam.questions.filter((q) => q.parent_id === parent.id).length)}` : String(exam.questions.filter((q) => !q.parent_id).length + 1)),
    text: existing?.text ?? "",
    max_marks: String(existing?.max_marks ?? ""),
    question_type: existing?.question_type ?? "descriptive",
    instructions: existing?.instructions ?? "",
  });
  const { busy, error, run } = useAction();
  return (
    <Modal title={existing ? `Edit question ${existing.number}` : parent ? `Add a part to Q${parent.number}` : "Add question"} onClose={onClose}>
      <ErrorBanner error={error} />
      <form className="stack" onSubmit={(e) => {
        e.preventDefault();
        run(async () => {
          const body = { ...f, max_marks: Number(f.max_marks), parent_id: parent?.id ?? null };
          if (existing) await put(`/exams/${exam.id}/questions/${existing.id}`, body);
          else await post(`/exams/${exam.id}/questions`, body);
          await reload();
          onClose();
        });
      }}>
        <div className="grid cols-3">
          <TextField label="Number" value={f.number} onChange={(v) => setF({ ...f, number: v })} required />
          <TextField label="Marks" numeric value={f.max_marks} onChange={(v) => setF({ ...f, max_marks: v })} required />
          <Choice label="Type" value={f.question_type} options={TYPE_OPTIONS} onChange={(v) => setF({ ...f, question_type: v })} />
        </div>
        <AreaField label="Question text" rows={4} value={f.text} onChange={(v) => setF({ ...f, text: v })} />
        <AreaField label="Instructions for this question" description="Optional" value={f.instructions} onChange={(v) => setF({ ...f, instructions: v })} />
        <div className="row"><div className="spacer" /><Btn onClick={onClose}>Cancel</Btn><Btn variant="primary" type="submit" disabled={busy || !f.number.trim() || f.max_marks === ""}>Save</Btn></div>
      </form>
    </Modal>
  );
}

const emptyCriterion = (): Criterion => ({ title: "", description: "", max_marks: 1, full_credit: "", partial_rules: [], alternatives: "", common_mistakes: "", instructions: "" });

interface Template { id: string; name: string; description: string; question_type: string; criteria: Criterion[]; penalties: Penalty[]; total_marks: number }

function RubricEditor({ exam, q, reload }: { exam: ExamDetail; q: Question; reload: () => Promise<void> }) {
  const [crit, setCrit] = useState<Criterion[]>(() => (q.criteria.length ? q.criteria.map((c) => ({ ...c })) : [emptyCriterion()]));
  const [pens, setPens] = useState<Penalty[]>(() => q.penalties.map((p) => ({ ...p })));
  const [result, setResult] = useState<{ errors: string[]; warnings: string[] } | null>(null);
  const [dirty, setDirty] = useState(false);
  const [templates, setTemplates] = useState<Template[] | null>(null);
  const [naming, setNaming] = useState<string | null>(null);
  const { busy, error, run } = useAction();
  const total = crit.reduce((n, c) => n + (Number(c.max_marks) || 0), 0);
  const updC = (i: number, p: Partial<Criterion>) => { setCrit(crit.map((c, j) => (j === i ? { ...c, ...p } : c))); setDirty(true); };
  const moveC = (i: number, d: number) => {
    const j = i + d;
    if (j < 0 || j >= crit.length) return;
    const n = [...crit];
    [n[i], n[j]] = [n[j], n[i]];
    setCrit(n);
    setDirty(true);
  };
  const save = () => run(async () => {
    const r = await put<{ validation: { errors: string[]; warnings: string[] } }>(`/exams/${exam.id}/questions/${q.id}/rubric`, {
      criteria: crit.map((c) => ({ ...c, max_marks: Number(c.max_marks), partial_rules: c.partial_rules.map((p) => ({ ...p, marks: Number(p.marks) })) })),
      penalties: pens.map((p) => ({ ...p, marks: Number(p.marks) })),
    });
    setResult(r.validation);
    setDirty(false);
    await reload();
  });
  // Marks are edited as text and converted on save, so a half-typed "0." is not lost.
  const asNum = (v: string) => v as unknown as number;
  return (
    <div className="stack">
      <div className="row tight wrap">
        <span className={total > q.max_marks ? "error-text" : total < q.max_marks ? "warn-text" : "meta"}>
          Criteria total <span className="num">{total}</span> of {q.max_marks} marks, mark step {exam.mark_step}
        </span>
        <div className="spacer" />
        <Btn size="sm" onClick={() => run(async () => setTemplates(await get<Template[]>("/rubric-templates")))}>Use a template</Btn>
        <Btn size="sm" disabled={!q.criteria.length || dirty} title={dirty ? "Save first" : undefined} onClick={() => setNaming(`Q${q.number} rubric`)}>Save as template</Btn>
      </div>
      <ErrorBanner error={error} />
      <div>
        {crit.map((c, i) => (
          <div className="crit" key={i}>
            <div className="row tight" style={{ alignItems: "flex-end" }}>
              <span className="crit-key" style={{ paddingBottom: 6 }}>C{i + 1}</span>
              <div style={{ flex: 1 }}><TextField label="Criterion" size="sm" width="100%" placeholder="For example: defines a stack as last in, first out" value={c.title} onChange={(v) => updC(i, { title: v })} /></div>
              <TextField label="Marks" size="sm" width={72} numeric value={String(c.max_marks)} onChange={(v) => updC(i, { max_marks: asNum(v) })} />
              <Btn size="sm" variant="ghost" icon="arrowUp" iconOnly title="Move up" disabled={i === 0} onClick={() => moveC(i, -1)}>Move up</Btn>
              <Btn size="sm" variant="ghost" icon="arrowDown" iconOnly title="Move down" disabled={i === crit.length - 1} onClick={() => moveC(i, 1)}>Move down</Btn>
              <Btn size="sm" variant="ghost" icon="close" iconOnly title="Remove criterion" onClick={() => { setCrit(crit.filter((_, j) => j !== i)); setDirty(true); }}>Remove criterion</Btn>
            </div>
            <div className="grid cols-2">
              <AreaField label="What a correct answer must show" value={c.description} onChange={(v) => updC(i, { description: v })} />
              <AreaField label="Full-credit condition" placeholder="Optional" value={c.full_credit} onChange={(v) => updC(i, { full_credit: v })} />
              <AreaField label="Acceptable alternatives" placeholder="Other valid methods or wordings" value={c.alternatives} onChange={(v) => updC(i, { alternatives: v })} />
              <AreaField label="Common mistakes" value={c.common_mistakes} onChange={(v) => updC(i, { common_mistakes: v })} />
            </div>
            <TextField label="Evaluator instructions" placeholder="For example: ignore spelling, accept diagrams" value={c.instructions} onChange={(v) => updC(i, { instructions: v })} width="100%" />
            <div className="subrules">
              <span className="meta">Partial credit: only these amounts may be awarded below the maximum.</span>
              {c.partial_rules.map((p, k) => (
                <div className="row tight" key={k}>
                  <div style={{ flex: 1 }}><TextField label={`Partial-credit condition ${k + 1}`} hideLabel size="sm" width="100%" placeholder="Condition, for example: defines LIFO without an example" value={p.condition}
                    onChange={(v) => updC(i, { partial_rules: c.partial_rules.map((x, m) => (m === k ? { ...x, condition: v } : x)) })} /></div>
                  <TextField label={`Marks for condition ${k + 1}`} hideLabel size="sm" width={72} numeric value={String(p.marks)}
                    onChange={(v) => updC(i, { partial_rules: c.partial_rules.map((x, m) => (m === k ? { ...x, marks: asNum(v) } : x)) })} />
                  <Btn size="sm" variant="ghost" icon="close" iconOnly title="Remove rule" onClick={() => updC(i, { partial_rules: c.partial_rules.filter((_, m) => m !== k) })}>Remove rule</Btn>
                </div>
              ))}
              <div><Btn size="sm" variant="ghost" onClick={() => updC(i, { partial_rules: [...c.partial_rules, { condition: "", marks: exam.mark_step }] })}>Add partial-credit rule</Btn></div>
            </div>
          </div>
        ))}
      </div>
      <div><Btn size="sm" onClick={() => { setCrit([...crit, emptyCriterion()]); setDirty(true); }}>Add criterion</Btn></div>
      <div className="section stack tight">
        <h3>Deductions</h3>
        <p className="meta">Deductions apply only for the specific faults described here.</p>
        {pens.map((p, i) => (
          <div className="row tight" key={i}>
            <span className="crit-key">D{i + 1}</span>
            <div style={{ flex: 1 }}><TextField label={`Deduction ${i + 1}`} hideLabel size="sm" width="100%" value={p.description} placeholder="For example: missing units in the final answer"
              onChange={(v) => { setPens(pens.map((x, j) => (j === i ? { ...x, description: v } : x))); setDirty(true); }} /></div>
            <span className="meta">minus</span>
            <TextField label={`Marks for deduction ${i + 1}`} hideLabel size="sm" width={72} numeric value={String(p.marks)}
              onChange={(v) => { setPens(pens.map((x, j) => (j === i ? { ...x, marks: asNum(v) } : x))); setDirty(true); }} />
            <Btn size="sm" variant="ghost" icon="close" iconOnly title="Remove deduction" onClick={() => { setPens(pens.filter((_, j) => j !== i)); setDirty(true); }}>Remove deduction</Btn>
          </div>
        ))}
        <div><Btn size="sm" variant="ghost" onClick={() => { setPens([...pens, { description: "", marks: exam.mark_step }]); setDirty(true); }}>Add deduction</Btn></div>
      </div>
      {result ? (
        <div className="stack tight">
          {result.errors.map((e) => <span key={e} className="error-text">{e}</span>)}
          {result.warnings.map((e) => <span key={e} className="warn-text">{e}</span>)}
          {!result.errors.length && !result.warnings.length ? <span className="ok-text">Saved. The rubric is valid.</span> : null}
        </div>
      ) : null}
      <div className="row">
        <span className="meta">Saving a changed rubric marks earlier evaluations of this question as out of date.</span>
        <div className="spacer" />
        <Btn variant="primary" disabled={busy} onClick={save}>{dirty ? "Save rubric" : "Save"}</Btn>
      </div>
      {naming !== null ? (
        <Modal title="Save as template" onClose={() => setNaming(null)} width={440}>
          <TextField label="Template name" value={naming} onChange={setNaming} autoFocus onEnter={() => naming.trim() && run(async () => { await post("/rubric-templates", { name: naming.trim(), question_id: q.id }); setNaming(null); })} />
          <div className="row"><div className="spacer" /><Btn onClick={() => setNaming(null)}>Cancel</Btn>
            <Btn variant="primary" disabled={busy || !naming.trim()} onClick={() => run(async () => { await post("/rubric-templates", { name: naming.trim(), question_id: q.id }); setNaming(null); })}>Save template</Btn></div>
        </Modal>
      ) : null}
      {templates ? (
        <Modal title="Rubric templates" onClose={() => setTemplates(null)}>
          {templates.length === 0 ? <p className="muted">No saved templates. Save a rubric as a template to reuse it.</p> : null}
          <div>
            {templates.map((t) => (
              <div key={t.id} className="crit" style={{ flexDirection: "row", alignItems: "center" }}>
                <div style={{ flex: 1 }} className="stack tight">
                  <b>{t.name}</b>
                  <span className="meta">{t.criteria.length} criteria, {t.total_marks} marks, {TYPE_LABELS[t.question_type] ?? t.question_type}</span>
                </div>
                <Btn size="sm" variant="primary" onClick={() => {
                  setCrit(t.criteria.map((c) => ({ ...emptyCriterion(), ...c })));
                  setPens(t.penalties.map((p) => ({ ...p })));
                  setDirty(true);
                  setTemplates(null);
                }}>Apply</Btn>
                <Btn size="sm" variant="ghost" onClick={() => run(async () => { await del(`/rubric-templates/${t.id}`); setTemplates(await get<Template[]>("/rubric-templates")); })}>Delete</Btn>
              </div>
            ))}
          </div>
          <p className="meta">Applying a template replaces the criteria in the editor. Adjust the marks to this question, then save.</p>
        </Modal>
      ) : null}
    </div>
  );
}
