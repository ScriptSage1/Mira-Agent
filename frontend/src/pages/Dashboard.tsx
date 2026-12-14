import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Loupe } from "@lucasmarkes/hairline/react";
import { get, post } from "../api";
import { AreaField, Btn, ErrorBanner, MARK_STEP_HINT, Modal, TextField, Tag, fmtDate, useAction, useLoad } from "../components/ui";
import type { ExamSummary } from "../types";

export default function Dashboard() {
  const { data, error, loading } = useLoad(() => get<ExamSummary[]>("/exams"), []);
  const [creating, setCreating] = useState(false);
  return (
    <div className="page">
      <div className="page-head">
        <div className="titles">
          <h1>Examinations</h1>
          <p className="muted">Set up an examination, upload answer scripts, review the suggested marks and publish results.</p>
        </div>
        <div className="spacer" />
        {/* With no examinations the empty state carries the only "New examination" button. */}
        {data && data.length > 0 ? <Btn variant="primary" onClick={() => setCreating(true)}>New examination</Btn> : null}
      </div>
      <ErrorBanner error={error} />
      {loading && !data ? <div className="empty">Loading…</div> : null}
      {data && data.length === 0 ? (
        <div className="card">
          <div className="empty-figure">
            <div className="figure-box" aria-hidden="true"><Loupe intensity={0.5} label="A loupe over a blank ruled sheet" /></div>
            <h2>No examinations yet</h2>
            <p className="muted prose">Create one, add its questions and rubric, then upload the scanned answer scripts.</p>
            <Btn variant="primary" onClick={() => setCreating(true)}>New examination</Btn>
          </div>
        </div>
      ) : null}
      {data && data.length > 0 ? (
        <div className="card flush">
          <div className="list-head"><span>Examination</span><span>Size</span><span>Scripts</span><span /></div>
          {data.map((e) => <ExamRow key={e.id} exam={e} />)}
        </div>
      ) : null}
      {creating ? <CreateExam onClose={() => setCreating(false)} /> : null}
    </div>
  );
}

const SEGMENTS = [
  { key: "published", color: "var(--mira-ok)", label: "published" },
  { key: "approved", color: "var(--mira-review)", label: "approved" },
  { key: "review", color: "var(--mira-partial)", label: "to review" },
  { key: "processing", color: "var(--color-accent)", label: "processing" },
  { key: "waiting", color: "var(--color-border-emphasized)", label: "not evaluated" },
  { key: "attention", color: "var(--mira-bad)", label: "need attention" },
] as const;

function ExamRow({ exam }: { exam: ExamSummary }) {
  const s = exam.stats;
  const total = Math.max(1, s.uploaded);
  const counts: Record<string, number> = {
    published: s.published, approved: s.approved, review: s.evaluated + s.needs_review,
    processing: s.queued + s.processing, waiting: s.not_started, attention: s.needs_attention + s.failed,
  };
  const context = [exam.subject, exam.course, exam.semester].filter(Boolean).join(", ");
  return (
    <Link to={`/exams/${exam.id}`} className="exam-row">
      <div className="stack tight" style={{ gap: 2 }}>
        <span className="name">{exam.name}</span>
        <span className="meta">{context || "No course details"}{exam.exam_date ? `, ${exam.exam_date}` : ""}</span>
      </div>
      <div className="size">
        <span>{exam.question_count} questions</span>
        <span>{exam.max_marks} marks</span>
        <span>{s.students} student{s.students === 1 ? "" : "s"}</span>
      </div>
      <div className="state">
        {s.uploaded === 0 ? <span className="meta">No scripts uploaded</span> : (
          <>
            <div className="progress" role="img" aria-label={SEGMENTS.filter((x) => counts[x.key]).map((x) => `${counts[x.key]} ${x.label}`).join(", ")}>
              {SEGMENTS.map((x) => (counts[x.key] ? <span key={x.key} style={{ width: `${(counts[x.key] / total) * 100}%`, background: x.color }} /> : null))}
            </div>
            <div className="legend-line">
              <span><b>{s.uploaded}</b> script{s.uploaded === 1 ? "" : "s"}</span>
              {SEGMENTS.filter((x) => counts[x.key]).map((x) => (
                <span key={x.key}><span className="swatch" style={{ background: x.color }} /><b>{counts[x.key]}</b> {x.label}</span>
              ))}
            </div>
          </>
        )}
      </div>
      <div className="stack tight" style={{ alignItems: "flex-end" }}>
        {exam.published_at ? <Tag label="Results published" tone="success" /> : null}
        <span className="meta nowrap">Created {fmtDate(exam.created_at)}</span>
      </div>
    </Link>
  );
}

function CreateExam({ onClose }: { onClose: () => void }) {
  const nav = useNavigate();
  const [f, setF] = useState({ name: "", subject: "", course: "", semester: "", exam_date: "", max_marks: "100", mark_step: "0.5", instructions: "" });
  const { busy, error, run } = useAction();
  const set = (k: keyof typeof f) => (v: string) => setF({ ...f, [k]: v });
  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    run(async () => {
      const r = await post<{ id: string }>("/exams", {
        ...f,
        exam_date: f.exam_date || null,
        max_marks: Number(f.max_marks),
        mark_step: Number(f.mark_step),
      });
      nav(`/exams/${r.id}/setup`);
    });
  };
  return (
    <Modal title="New examination" onClose={onClose}>
      <ErrorBanner error={error} />
      <form onSubmit={submit} className="stack">
        <TextField label="Examination name" value={f.name} onChange={set("name")} required autoFocus />
        <div className="grid" style={{ gridTemplateColumns: "minmax(0, 2fr) minmax(0, 1fr)" }}>
          <TextField label="Subject" placeholder="For example: Software Engineering (20CS31001)" value={f.subject} onChange={set("subject")} />
          <TextField label="Semester" value={f.semester} onChange={set("semester")} />
        </div>
        <div className="grid cols-3">
          <label className="native-field">Date<input className="native" type="date" value={f.exam_date} onChange={(e) => set("exam_date")(e.target.value)} /></label>
          <TextField label="Maximum marks" value={f.max_marks} onChange={set("max_marks")} numeric required />
          <TextField label="Mark step" hint={MARK_STEP_HINT} value={f.mark_step} onChange={set("mark_step")} numeric required />
        </div>
        <AreaField label="Instructions for evaluators" value={f.instructions} onChange={set("instructions")} placeholder="General marking instructions, optional" rows={3} />
        <div className="row">
          <div className="spacer" />
          <Btn onClick={onClose}>Cancel</Btn>
          <Btn variant="primary" type="submit" disabled={busy || !f.name.trim()}>Create</Btn>
        </div>
      </form>
    </Modal>
  );
}
