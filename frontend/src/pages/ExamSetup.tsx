import { useEffect, useState } from "react";
import { del, get, post, put } from "../api";
import { ErrorBanner, Modal, useAction } from "../components/ui";
import type { Criterion, ExamDetail, Penalty, Question } from "../types";
import type { ExamTabProps } from "./ExamPage";

const TYPES = ["descriptive", "mathematical", "programming", "diagram", "multi_step", "short"];

export default function ExamSetup({ exam, reload }: ExamTabProps) {
  return (
    <div className="stack">
      <ValidationSummary exam={exam} />
      <ExamDetails exam={exam} reload={reload} />
      <QuestionPaper exam={exam} reload={reload} />
      <Questions exam={exam} reload={reload} />
    </div>
  );
}

function ValidationSummary({ exam }: { exam: ExamDetail }) {
  const v = exam.validation;
  const qErrors = Object.values(v.questions).reduce((n, q) => n + q.errors.length, 0);
  if (v.ready && !v.exam_warnings.length)
    return <div className="banner ok">The questions and rubrics are complete. Questions total {v.questions_total} of {exam.max_marks} marks.</div>;
  return (
    <div className={`banner ${v.ready ? "info" : "error"}`}>
      {v.ready ? <b>Ready, with warnings.</b> : <b>Not ready for evaluation.</b>}{" "}
      {[...v.exam_errors, ...v.exam_warnings].join(" ")}
      {qErrors ? ` ${qErrors} problem(s) in the questions below.` : ""}
    </div>
  );
}

function ExamDetails({ exam, reload }: ExamTabProps) {
  const [open, setOpen] = useState(false);
  const [f, setF] = useState(() => toForm(exam));
  useEffect(() => setF(toForm(exam)), [exam]);
  const { busy, error, run } = useAction();
  const set = (k: keyof ReturnType<typeof toForm>) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => setF({ ...f, [k]: e.target.value });
  return (
    <div className="card">
      <div className="section-title">
        <h2>Examination details</h2>
        <div className="spacer" />
        <button className="small" onClick={() => setOpen(!open)}>{open ? "Close" : "Edit"}</button>
      </div>
      {!open ? (
        <div className="row wrap small muted" style={{ gap: 18 }}>
          <span>Maximum {exam.max_marks} marks</span>
          <span>Mark step {exam.mark_step}</span>
          <span>Retention {exam.retention_days} days</span>
          {exam.instructions ? <span>Instructions: {exam.instructions.slice(0, 120)}</span> : <span>No general instructions</span>}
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
            <label className="field">Name<input value={f.name} onChange={set("name")} required /></label>
            <label className="field">Subject<input value={f.subject} onChange={set("subject")} /></label>
            <label className="field">Course<input value={f.course} onChange={set("course")} /></label>
            <label className="field">Semester<input value={f.semester} onChange={set("semester")} /></label>
            <label className="field">Date<input type="date" value={f.exam_date} onChange={set("exam_date")} /></label>
            <label className="field">Maximum marks<input type="number" step="any" min="0" value={f.max_marks} onChange={set("max_marks")} /></label>
            <label className="field">Mark step<input type="number" step="any" min="0.01" value={f.mark_step} onChange={set("mark_step")} /></label>
            <label className="field">Keep files (days)<input type="number" min="0" value={f.retention_days} onChange={set("retention_days")} /></label>
          </div>
          <label className="field">General marking instructions<textarea value={f.instructions} onChange={set("instructions")} /></label>
          <p className="small muted">Changing the instructions or mark step changes every rubric: existing evaluations become out of date.</p>
          <div className="row"><div className="spacer" /><button className="primary" disabled={busy}>Save</button></div>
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

function QuestionPaper({ exam, reload }: ExamTabProps) {
  const { busy, error, run } = useAction();
  const [drafts, setDrafts] = useState<{ method: string; note: string; questions: Draft[] } | null>(null);
  return (
    <div className="card">
      <div className="section-title">
        <h2>Question paper</h2>
        {exam.has_question_paper ? <a className="small" href={`/api/exams/${exam.id}/question-paper`} target="_blank" rel="noreferrer">View PDF</a> : null}
        <div className="spacer" />
        <label className="btn small">
          {exam.has_question_paper ? "Replace PDF" : "Upload PDF"}
          <input type="file" accept="application/pdf" hidden onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = "";
            if (!file) return;
            run(async () => {
              const fd = new FormData();
              fd.append("file", file);
              await post(`/exams/${exam.id}/question-paper`, fd);
              await reload();
            });
          }} />
        </label>
        <button className="small" disabled={!exam.has_question_paper || busy} onClick={() => run(async () => {
          const r = await post<{ method: string; note: string; questions: Draft[] }>(`/exams/${exam.id}/question-paper/extract`);
          setDrafts({ ...r, questions: r.questions.map((q) => ({ ...q, keep: true })) });
        })}>Extract questions</button>
      </div>
      <ErrorBanner error={error} />
      <p className="muted small">Extracted questions are drafts. Check every number, text and mark before adding them; you can also add questions by hand below.</p>
      {drafts ? (
        <Modal title="Review extracted questions" onClose={() => setDrafts(null)}>
          <div className="banner info small">{drafts.note} ({drafts.method === "model" ? "read by the AI model" : drafts.method === "heuristic" ? "split by question numbers" : "nothing extracted"})</div>
          {drafts.questions.length === 0 ? <p className="muted">No questions found.</p> : null}
          {drafts.questions.map((q, i) => (
            <div key={i} className="crit">
              <div className="row">
                <input type="checkbox" checked={q.keep} onChange={(e) => upd(i, { keep: e.target.checked })} />
                <input style={{ width: 60 }} value={q.number} onChange={(e) => upd(i, { number: e.target.value })} />
                <span className="small muted">parent</span>
                <input style={{ width: 50 }} value={q.parent_number ?? ""} onChange={(e) => upd(i, { parent_number: e.target.value || null })} />
                <span className="small muted">marks</span>
                <input className="marks" type="number" step="any" value={q.max_marks ?? ""} onChange={(e) => upd(i, { max_marks: e.target.value === "" ? null : Number(e.target.value) })} />
                <select value={q.question_type} onChange={(e) => upd(i, { question_type: e.target.value })}>{TYPES.map((t) => <option key={t}>{t}</option>)}</select>
              </div>
              <textarea style={{ width: "100%", marginTop: 6 }} value={q.text} onChange={(e) => upd(i, { text: e.target.value })} />
              {q.max_marks === null ? <div className="warn-text">No marks found: enter them.</div> : null}
            </div>
          ))}
          <div className="row" style={{ marginTop: 12 }}>
            <span className="small muted">Questions with an existing number are skipped.</span>
            <div className="spacer" />
            <button onClick={() => setDrafts(null)}>Cancel</button>
            <button className="primary" disabled={busy || !drafts.questions.some((q) => q.keep)} onClick={() => run(async () => {
              await post(`/exams/${exam.id}/questions/bulk`, { questions: drafts.questions.filter((q) => q.keep).map((q) => ({ ...q, max_marks: q.max_marks ?? 0 })) });
              setDrafts(null);
              await reload();
            })}>Add selected questions</button>
          </div>
        </Modal>
      ) : null}
    </div>
  );

  function upd(i: number, patch: Partial<Draft>) {
    setDrafts((d) => d && { ...d, questions: d.questions.map((q, j) => (j === i ? { ...q, ...patch } : q)) });
  }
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
  return (
    <div className="card">
      <div className="section-title">
        <h2>Questions and rubrics</h2>
        <span className="muted small">{exam.validation.questions_total} / {exam.max_marks} marks</span>
        <div className="spacer" />
        <button className="small primary" onClick={() => setAdding({ parent: null })}>Add question</button>
      </div>
      <ErrorBanner error={error} />
      <p className="muted small">
        The rubric is the evaluation contract: the AI awards marks only for the criteria written here and may not add requirements.
        Questions with sub-questions are marked through their sub-questions.
      </p>
      {ordered.length === 0 ? <div className="empty">No questions yet.</div> : null}
      {ordered.map((q) => (
        <QuestionRow key={q.id} exam={exam} q={q} isParent={hasChildren.has(q.id)} reload={reload}
          onMove={(d) => move(q, d)} busy={busy} onAddSub={() => setAdding({ parent: q })} />
      ))}
      {adding ? <QuestionForm exam={exam} parent={adding.parent} onClose={() => setAdding(null)} reload={reload} /> : null}
    </div>
  );
}

function QuestionRow({ exam, q, isParent, reload, onMove, busy, onAddSub }: { exam: ExamDetail; q: Question; isParent: boolean; reload: () => Promise<void>; onMove: (d: -1 | 1) => void; busy: boolean; onAddSub: () => void }) {
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(false);
  const v = exam.validation.questions[q.id] ?? { errors: [], warnings: [] };
  const { error, run } = useAction();
  const critTotal = q.criteria.reduce((n, c) => n + c.max_marks, 0);
  return (
    <div className={`qrow ${q.parent_id ? "child" : ""}`}>
      <div className="qhead">
        <b style={{ minWidth: 34 }}>Q{q.number}</b>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{q.text || <span className="faint">No question text</span>}</div>
          <div className="small muted">
            {q.max_marks} marks · {q.question_type}
            {!isParent ? ` · ${q.criteria.length} criteria (${critTotal} marks)` : " · marked through sub-questions"}
            {q.penalties.length ? ` · ${q.penalties.length} deduction(s)` : ""}
          </div>
        </div>
        {v.errors.length ? <span className="badge red">{v.errors.length} problem(s)</span> : v.warnings.length ? <span className="badge amber">{v.warnings.length} warning(s)</span> : <span className="badge green">OK</span>}
        <button className="ghost small" title="Move up" disabled={busy} onClick={() => onMove(-1)}>↑</button>
        <button className="ghost small" title="Move down" disabled={busy} onClick={() => onMove(1)}>↓</button>
        {!q.parent_id ? <button className="small" onClick={onAddSub}>+ Sub-question</button> : null}
        <button className="small" onClick={() => setEditing(true)}>Edit</button>
        <button className="small danger" onClick={() => window.confirm(`Delete question ${q.number}${isParent ? " and its sub-questions" : ""}? Evaluations of it are deleted too.`) && run(async () => { await del(`/exams/${exam.id}/questions/${q.id}`); await reload(); })}>Delete</button>
        {!isParent ? <button className="small primary" onClick={() => setOpen(!open)}>{open ? "Close rubric" : "Rubric"}</button> : null}
      </div>
      <ErrorBanner error={error} />
      {(v.errors.length || v.warnings.length) && !open ? (
        <div style={{ padding: "0 12px 10px" }}>
          {v.errors.map((e) => <div key={e} className="error-text">• {e}</div>)}
          {v.warnings.map((e) => <div key={e} className="warn-text">• {e}</div>)}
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
    <Modal title={existing ? `Edit question ${existing.number}` : parent ? `Add sub-question to Q${parent.number}` : "Add question"} onClose={onClose}>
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
          <label className="field">Number<input value={f.number} onChange={(e) => setF({ ...f, number: e.target.value })} required /></label>
          <label className="field">Marks<input type="number" step="any" min="0" value={f.max_marks} onChange={(e) => setF({ ...f, max_marks: e.target.value })} required /></label>
          <label className="field">Type<select value={f.question_type} onChange={(e) => setF({ ...f, question_type: e.target.value })}>{TYPES.map((t) => <option key={t}>{t}</option>)}</select></label>
        </div>
        <label className="field">Question text<textarea rows={4} value={f.text} onChange={(e) => setF({ ...f, text: e.target.value })} /></label>
        <label className="field">Instructions for this question (optional)<textarea value={f.instructions} onChange={(e) => setF({ ...f, instructions: e.target.value })} /></label>
        <div className="row"><div className="spacer" /><button type="button" onClick={onClose}>Cancel</button><button className="primary" disabled={busy}>Save</button></div>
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
  return (
    <div>
      <div className="row" style={{ marginTop: 10 }}>
        <span className={total > q.max_marks ? "error-text" : total < q.max_marks ? "warn-text" : "small muted"}>
          Criteria total {total} of {q.max_marks} marks (mark step {exam.mark_step})
        </span>
        <div className="spacer" />
        <button className="small" onClick={() => run(async () => setTemplates(await get<Template[]>("/rubric-templates")))}>Use template…</button>
        <button className="small" disabled={!q.criteria.length || dirty} title={dirty ? "Save first" : ""} onClick={() => {
          const name = window.prompt("Template name", `Q${q.number} rubric`);
          if (name) run(async () => { await post("/rubric-templates", { name, question_id: q.id }); });
        }}>Save as template</button>
      </div>
      <ErrorBanner error={error} />
      {crit.map((c, i) => (
        <div className="crit" key={i}>
          <div className="row">
            <b className="mono" style={{ minWidth: 26 }}>C{i + 1}</b>
            <input style={{ flex: 1 }} placeholder="Criterion title, e.g. “Defines a stack as LIFO”" value={c.title} onChange={(e) => updC(i, { title: e.target.value })} />
            <span className="small muted">marks</span>
            <input className="marks" type="number" step="any" min="0" value={c.max_marks} onChange={(e) => updC(i, { max_marks: e.target.value as unknown as number })} />
            <button className="ghost small" onClick={() => moveC(i, -1)} title="Move up">↑</button>
            <button className="ghost small" onClick={() => moveC(i, 1)} title="Move down">↓</button>
            <button className="ghost small" onClick={() => { setCrit(crit.filter((_, j) => j !== i)); setDirty(true); }} title="Remove">✕</button>
          </div>
          <div className="grid cols-2" style={{ marginTop: 8 }}>
            <label className="field">What a correct answer must show<textarea value={c.description} onChange={(e) => updC(i, { description: e.target.value })} /></label>
            <label className="field">Full-credit condition (optional)<textarea value={c.full_credit} onChange={(e) => updC(i, { full_credit: e.target.value })} /></label>
            <label className="field">Acceptable alternatives<textarea value={c.alternatives} onChange={(e) => updC(i, { alternatives: e.target.value })} placeholder="Other valid methods or wordings" /></label>
            <label className="field">Common mistakes<textarea value={c.common_mistakes} onChange={(e) => updC(i, { common_mistakes: e.target.value })} /></label>
          </div>
          <label className="field" style={{ marginTop: 8 }}>Evaluator instructions<input value={c.instructions} onChange={(e) => updC(i, { instructions: e.target.value })} placeholder="e.g. ignore spelling; accept diagrams" /></label>
          <div style={{ marginTop: 8 }}>
            <div className="small muted">Partial credit: only these amounts may be awarded below the maximum</div>
            {c.partial_rules.map((p, k) => (
              <div className="row" key={k} style={{ marginTop: 4 }}>
                <input style={{ flex: 1 }} placeholder="Condition, e.g. “Defines LIFO without an example”" value={p.condition} onChange={(e) => updC(i, { partial_rules: c.partial_rules.map((x, m) => (m === k ? { ...x, condition: e.target.value } : x)) })} />
                <input className="marks" type="number" step="any" min="0" value={p.marks} onChange={(e) => updC(i, { partial_rules: c.partial_rules.map((x, m) => (m === k ? { ...x, marks: e.target.value as unknown as number } : x)) })} />
                <button className="ghost small" onClick={() => updC(i, { partial_rules: c.partial_rules.filter((_, m) => m !== k) })}>✕</button>
              </div>
            ))}
            <button className="ghost small" onClick={() => updC(i, { partial_rules: [...c.partial_rules, { condition: "", marks: exam.mark_step }] })}>+ partial-credit rule</button>
          </div>
        </div>
      ))}
      <button className="small" style={{ marginTop: 8 }} onClick={() => { setCrit([...crit, emptyCriterion()]); setDirty(true); }}>+ Add criterion</button>
      <h3 style={{ marginTop: 14 }}>Deductions</h3>
      <p className="small muted">Deductions apply only for the specific faults described here.</p>
      {pens.map((p, i) => (
        <div className="row" key={i} style={{ marginTop: 4 }}>
          <b className="mono">D{i + 1}</b>
          <input style={{ flex: 1 }} value={p.description} placeholder="e.g. Missing units in the final answer" onChange={(e) => { setPens(pens.map((x, j) => (j === i ? { ...x, description: e.target.value } : x))); setDirty(true); }} />
          <span className="small muted">−</span>
          <input className="marks" type="number" step="any" min="0" value={p.marks} onChange={(e) => { setPens(pens.map((x, j) => (j === i ? { ...x, marks: e.target.value as unknown as number } : x))); setDirty(true); }} />
          <button className="ghost small" onClick={() => { setPens(pens.filter((_, j) => j !== i)); setDirty(true); }}>✕</button>
        </div>
      ))}
      <button className="ghost small" onClick={() => { setPens([...pens, { description: "", marks: exam.mark_step }]); setDirty(true); }}>+ Add deduction</button>
      {result ? (
        <div style={{ marginTop: 10 }}>
          {result.errors.map((e) => <div key={e} className="error-text">• {e}</div>)}
          {result.warnings.map((e) => <div key={e} className="warn-text">• {e}</div>)}
          {!result.errors.length && !result.warnings.length ? <div className="small" style={{ color: "#1a8c45" }}>Saved. The rubric is valid.</div> : null}
        </div>
      ) : null}
      <div className="row" style={{ marginTop: 12 }}>
        <span className="small muted">Saving a changed rubric marks earlier evaluations of this question as out of date.</span>
        <div className="spacer" />
        <button className="primary" disabled={busy} onClick={save}>{dirty ? "Save rubric" : "Save"}</button>
      </div>
      {templates ? (
        <Modal title="Rubric templates" onClose={() => setTemplates(null)}>
          {templates.length === 0 ? <p className="muted">No saved templates. Save a rubric as a template to reuse it.</p> : null}
          {templates.map((t) => (
            <div key={t.id} className="crit row">
              <div style={{ flex: 1 }}>
                <b>{t.name}</b>
                <div className="small muted">{t.criteria.length} criteria · {t.total_marks} marks · {t.question_type}</div>
              </div>
              <button className="small primary" onClick={() => {
                setCrit(t.criteria.map((c) => ({ ...emptyCriterion(), ...c })));
                setPens(t.penalties.map((p) => ({ ...p })));
                setDirty(true);
                setTemplates(null);
              }}>Apply</button>
              <button className="small danger" onClick={() => run(async () => { await del(`/rubric-templates/${t.id}`); setTemplates(await get<Template[]>("/rubric-templates")); })}>Delete</button>
            </div>
          ))}
          <p className="small muted" style={{ marginTop: 10 }}>Applying a template replaces the criteria in the editor; adjust marks to this question, then save.</p>
        </Modal>
      ) : null}
    </div>
  );
}
