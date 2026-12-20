import PixelSky from "../components/PixelSky";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Loupe } from "@lucasmarkes/hairline/react";
import { get, post } from "../api";
import { AreaField, Btn, ErrorBanner, MARK_STEP_HINT, Modal, TextField, fmtDate, useAction, useLoad, usePoll } from "../components/ui";
import type { ExamSummary } from "../types";

export default function Dashboard() {
  const { data, error, loading, reload } = useLoad(() => get<ExamSummary[]>("/exams"), []);
  type Event = { id: number; at: string; exam: string; exam_id: string; action: string };
  const activity = useLoad(() => get<Event[]>("/dashboard/activity"), []);
  const exams = data ?? [];
  const needsReview = (e: ExamSummary) => e.stats.evaluated + e.stats.needs_review;
  const needsHelp = (e: ExamSummary) => e.stats.needs_attention + e.stats.failed;
  const queue = exams.find(needsReview);
  const issues = exams.filter(needsHelp);
  const blockedJobs = exams.filter(e => e.stats.jobs_failed && !needsHelp(e));
  const sum = (fn: (e: ExamSummary) => number) => exams.reduce((n, e) => n + fn(e), 0);
  const waiting = sum(e => e.stats.not_started);
  const processing = sum(e => e.stats.processing + e.stats.queued);

  const review = sum(needsReview);
  const actions: Record<string, string> = {
    "scripts.upload": "Scripts uploaded", "exam.evaluate": "Evaluation started", "exam.publish": "Results published",
    "submission.approve": "Script approved", "question.review": "Question reviewed", "submission.reopen": "Script reopened",
    "evaluation.override": "Mark or feedback changed", "roster.import": "Roster imported", "exam.create": "Exam created", "question.unreview": "Review reopened",
  };
  usePoll(() => { reload(); activity.reload(); }, exams.some(e => e.stats.processing + e.stats.queued > 0), 3500);
  const [creating, setCreating] = useState(false);
  return (
    <main className="page dashboard">
      <header className="desk-banner">
        <PixelSky />
        <section>
          <small>FACULTY WORKSPACE</small>
          <h1>{!data ? "Examinations" : review ? `${review} script${review === 1 ? "" : "s"} awaiting review` : issues.length ? "Scripts need attention" : "Examinations"}</h1>
          <nav className="row wrap">
            {queue ? <Link className="btn resume" to={`/exams/${queue.id}/review`}>Continue reviewing →</Link> :
              issues.length ? <Link className="btn resume" to={`/exams/${issues[0].id}/scripts?filter=attention`}>Check scripts →</Link> : null}
            {exams.length > 0 && <button className="btn create" onClick={() => setCreating(true)}>＋ New examination</button>}
          </nav>
        </section>
      </header>
      {data && <dl className="desk-metrics">
        {[[exams.length, "Examinations"], [sum(e => e.stats.uploaded), "Scripts uploaded"], [review, "Awaiting review"], [sum(e => e.stats.published), "Published results"]].map(([value,label]) =>
          <section key={label}><dt>{label}</dt><dd>{value}</dd></section>)}
      </dl>}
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
          <header className="list-head"><b>Examination</b><b>Details</b><b>Script progress</b><b>Next step</b></header>
          {data.map((e) => <ExamRow key={e.id} exam={e} />)}
        </div>
      ) : null}
      {exams.length > 0 && <section className="desk-bottom">
        <article className="card">
          <h2>Needs attention</h2>
          {blockedJobs.map(e => <Link key={e.id} className="desk-event" to={`/exams/${e.id}/processing`}>
            <strong>{e.name}</strong><b>{e.stats.jobs_failed} failed jobs →</b></Link>)}
          {issues.length ? issues.map(e => <Link className="desk-event" key={e.id} to={`/exams/${e.id}/scripts?filter=attention`}>
            <strong>{e.name}</strong><b className="error-text">{needsHelp(e)} to check →</b></Link>) :
            !blockedJobs.length && <p className="muted">No failed or blocked scripts.</p>}
          {queue && <Link className="desk-event" to={`/exams/${queue.id}/review`}><strong>{queue.name}<small>Next examination to review</small></strong><b>{needsReview(queue)} to review →</b></Link>}
          {(waiting + processing > 0) && <p className="muted">{waiting} waiting to start · {processing} in progress</p>}
          {exams.filter(e => e.stats.approved > 0).map(e => <Link className="desk-event" key={e.id} to={`/exams/${e.id}/publish`}>
            <strong>{e.name}</strong><b>{e.stats.approved} ready to publish →</b></Link>)}
        </article>
        <article className="card">
          <h2>Recent activity</h2>
          <ErrorBanner error={activity.error} />
          {activity.data?.slice(0,4).map(a => <Link className="desk-event" key={a.id} to={`/exams/${a.exam_id}/audit`}>
            <strong className="event-name">{actions[a.action] ?? a.action.replace(/[._]/g, " ")}<small>{a.exam}</small></strong>
            <time>{fmtDate(a.at)}</time></Link>)}
          {activity.data?.length === 0 && <p className="muted">Activity will appear here as you work.</p>}
        </article>
      </section>}
      {creating ? <CreateExam onClose={() => setCreating(false)} /> : null}
    </main>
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
  const [target, action] = counts.attention ? ["scripts?filter=attention", "Check issues"] :
    counts.review ? ["review", "Review"] : s.approved ? ["publish", "Publish"] :
    counts.processing ? ["processing", "Track"] : !exam.question_count ? ["setup", "Set up"] :
    !s.students ? ["students", "Add students"] : counts.published && !counts.waiting ? ["publish", "Results"] :
    ["scripts", counts.waiting ? "Evaluate" : "Upload"];
  return (
    <article className="exam-row">
      <div className="stack tight" style={{ gap: 2 }}>
        <Link className="name" to={`/exams/${exam.id}`}>{exam.name}</Link>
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
      <nav className="row wrap tight">
        <Link className="btn small" to={`/exams/${exam.id}/${target}`}>
          {action} →
        </Link>
      </nav>
    </article>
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
