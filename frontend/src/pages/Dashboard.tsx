import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { get, post } from "../api";
import { ErrorBanner, Modal, fmtDate, useAction, useLoad } from "../components/ui";
import type { ExamSummary } from "../types";

export default function Dashboard() {
  const { data, error, loading } = useLoad(() => get<ExamSummary[]>("/exams"), []);
  const [creating, setCreating] = useState(false);
  return (
    <div className="page">
      <div className="row" style={{ marginBottom: 16 }}>
        <div>
          <h1>Examinations</h1>
          <p className="muted">Set up an examination, upload scripts, review AI-suggested marks and publish results.</p>
        </div>
        <div className="spacer" />
        <button className="primary" onClick={() => setCreating(true)}>
          New examination
        </button>
      </div>
      <ErrorBanner error={error} />
      {loading && !data ? <div className="empty">Loading…</div> : null}
      {data && data.length === 0 ? (
        <div className="card empty">No examinations yet. Create one to get started.</div>
      ) : null}
      <div className="grid cols-2">
        {data?.map((e) => <ExamCard key={e.id} exam={e} />)}
      </div>
      {creating ? <CreateExam onClose={() => setCreating(false)} /> : null}
    </div>
  );
}

function ExamCard({ exam }: { exam: ExamSummary }) {
  const s = exam.stats;
  const total = Math.max(1, s.uploaded);
  const seg = [
    { n: s.published, c: "#1a8c45", l: "published" },
    { n: s.approved, c: "#596b99", l: "approved" },
    { n: s.evaluated + s.needs_review, c: "#d98505", l: "to review" },
    { n: s.queued + s.processing, c: "#7a2c6e", l: "processing" },
    { n: s.not_started, c: "#a3abb8", l: "not evaluated" },
    { n: s.needs_attention + s.failed, c: "#c2372b", l: "attention" },
  ];
  return (
    <Link to={`/exams/${exam.id}`} className="card" style={{ color: "inherit", display: "block", textDecoration: "none" }}>
      <div className="row top">
        <div>
          <h2 style={{ marginBottom: 2 }}>{exam.name}</h2>
          <div className="muted small">
            {[exam.subject, exam.course, exam.semester].filter(Boolean).join(" · ") || "–"}
            {exam.exam_date ? ` · ${exam.exam_date}` : ""}
          </div>
        </div>
        <div className="spacer" />
        {exam.published_at ? <span className="badge green">Results published</span> : null}
      </div>
      <div className="row small muted" style={{ margin: "12px 0 6px", gap: 16 }}>
        <span>{exam.question_count} questions</span>
        <span>{exam.max_marks} marks</span>
        <span>{s.students} students</span>
        <span>{s.uploaded} scripts</span>
      </div>
      <div className="progress" title={seg.map((x) => `${x.n} ${x.l}`).join(", ")}>
        {seg.map((x) => (x.n ? <div key={x.l} style={{ width: `${(x.n / total) * 100}%`, background: x.c }} /> : null))}
      </div>
      <div className="row small muted wrap" style={{ marginTop: 6, gap: 12 }}>
        {seg.filter((x) => x.n).map((x) => (
          <span key={x.l}>
            <span style={{ color: x.c }}>●</span> {x.n} {x.l}
          </span>
        ))}
        {s.uploaded === 0 ? <span>No scripts uploaded</span> : null}
        <span className="spacer" />
        <span className="faint">Created {fmtDate(exam.created_at)}</span>
      </div>
    </Link>
  );
}

function CreateExam({ onClose }: { onClose: () => void }) {
  const nav = useNavigate();
  const [f, setF] = useState({ name: "", subject: "", course: "", semester: "", exam_date: "", max_marks: "100", mark_step: "0.5", instructions: "" });
  const { busy, error, run } = useAction();
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => setF({ ...f, [k]: e.target.value });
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
        <label className="field">
          Examination name
          <input value={f.name} onChange={set("name")} required autoFocus />
        </label>
        <div className="grid cols-3">
          <label className="field">Subject<input value={f.subject} onChange={set("subject")} /></label>
          <label className="field">Course<input value={f.course} onChange={set("course")} /></label>
          <label className="field">Semester<input value={f.semester} onChange={set("semester")} /></label>
        </div>
        <div className="grid cols-3">
          <label className="field">Date<input type="date" value={f.exam_date} onChange={set("exam_date")} /></label>
          <label className="field">Maximum marks<input type="number" min="0" step="any" value={f.max_marks} onChange={set("max_marks")} required /></label>
          <label className="field">Mark step<input type="number" min="0.01" step="any" value={f.mark_step} onChange={set("mark_step")} required /></label>
        </div>
        <label className="field">
          Instructions for evaluators
          <textarea value={f.instructions} onChange={set("instructions")} placeholder="General marking instructions (optional)" />
        </label>
        <div className="row">
          <div className="spacer" />
          <button type="button" onClick={onClose}>Cancel</button>
          <button className="primary" disabled={busy}>Create</button>
        </div>
      </form>
    </Modal>
  );
}
