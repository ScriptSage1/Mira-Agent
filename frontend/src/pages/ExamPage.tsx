import { useState } from "react";
import { NavLink, Route, Routes, useNavigate, useParams } from "react-router-dom";
import { del, get, post } from "../api";
import { useAuth } from "../auth";
import { ErrorBanner, fmtDate, useAction, useLoad, usePoll } from "../components/ui";
import type { ExamDetail, Submission } from "../types";
import ExamSetup from "./ExamSetup";
import Roster from "./Roster";
import Scripts from "./Scripts";
import Processing from "./Processing";
import Calibration from "./Calibration";

export interface ExamTabProps {
  exam: ExamDetail;
  reload: () => Promise<void>;
}

export default function ExamPage() {
  const { examId } = useParams();
  const { data: exam, error, reload } = useLoad(() => get<ExamDetail>(`/exams/${examId}`), [examId]);
  const busy = !!exam && (exam.stats.jobs_queued > 0 || exam.stats.jobs_running > 0);
  usePoll(reload, busy, 3000);
  if (error && !exam) return <div className="page"><ErrorBanner error={error} /></div>;
  if (!exam) return <div className="empty">Loading…</div>;
  const s = exam.stats;
  const base = `/exams/${exam.id}`;
  const toReview = s.evaluated + s.needs_review;
  return (
    <div className="page">
      <div className="row top">
        <div>
          <div className="small muted"><NavLink to="/">Examinations</NavLink> /</div>
          <h1>{exam.name}</h1>
          <div className="muted small">
            {[exam.subject, exam.course, exam.semester, exam.exam_date].filter(Boolean).join(" · ")} · {exam.max_marks} marks
          </div>
        </div>
        <div className="spacer" />
        {busy ? <span className="badge blue">Processing {s.jobs_running + s.jobs_queued} job(s)…</span> : null}
        {exam.processing_paused ? <span className="badge amber">Processing paused</span> : null}
      </div>
      <nav className="tabs">
        <NavLink to={base} end>Overview</NavLink>
        <NavLink to={`${base}/setup`}>
          Questions &amp; rubric{!exam.validation.ready ? <span className="count" style={{ background: "#fbe9e7", color: "#c2372b" }}>!</span> : null}
        </NavLink>
        <NavLink to={`${base}/students`}>Students<span className="count">{s.students}</span></NavLink>
        <NavLink to={`${base}/scripts`}>Scripts<span className="count">{s.uploaded}</span></NavLink>
        <NavLink to={`${base}/processing`}>Processing{s.jobs_failed ? <span className="count" style={{ background: "#fbe9e7", color: "#c2372b" }}>{s.jobs_failed}</span> : null}</NavLink>
        <NavLink to={`${base}/calibration`}>Calibration</NavLink>
        <NavLink to={`${base}/publish`}>Publish{toReview ? <span className="count">{toReview} to review</span> : null}</NavLink>
        <NavLink to={`${base}/audit`}>Audit log</NavLink>
      </nav>
      <Routes>
        <Route index element={<Overview exam={exam} reload={reload} />} />
        <Route path="setup" element={<ExamSetup exam={exam} reload={reload} />} />
        <Route path="students" element={<Roster exam={exam} reload={reload} />} />
        <Route path="scripts" element={<Scripts exam={exam} reload={reload} />} />
        <Route path="processing" element={<Processing exam={exam} reload={reload} />} />
        <Route path="calibration" element={<Calibration exam={exam} reload={reload} />} />
        <Route path="publish" element={<Publish exam={exam} reload={reload} />} />
        <Route path="audit" element={<Audit exam={exam} reload={reload} />} />
      </Routes>
    </div>
  );
}

function Stat({ v, l, tone }: { v: number | string; l: string; tone?: string }) {
  return (
    <div className="card stat">
      <div className="v" style={tone ? { color: tone } : undefined}>{v}</div>
      <div className="l">{l}</div>
    </div>
  );
}

function Overview({ exam, reload }: ExamTabProps) {
  const s = exam.stats;
  const { config } = useAuth();
  const { busy, error, run } = useAction();
  const steps: [string, boolean, string, string][] = [
    ["Add questions and a rubric for every question", exam.validation.ready, "setup", "Open setup"],
    ["Add students to the roster", s.students > 0, "students", "Add students"],
    ["Upload answer scripts", s.uploaded > 0, "scripts", "Upload"],
    ["Calibrate on a few scripts (recommended)", false, "calibration", "Calibrate"],
    ["Evaluate all scripts", s.uploaded > 0 && s.pending === 0 && s.processing === 0 && s.evaluated + s.needs_review + s.approved + s.published > 0, "scripts", "Evaluate"],
    ["Review and approve every script", s.uploaded > 0 && s.approved + s.published === s.uploaded, "publish", "Review"],
    ["Publish results to students", s.published > 0, "publish", "Publish"],
  ];
  return (
    <div className="stack">
      {config?.demo_mode ? (
        <div className="banner demo">
          <b>Demo mode.</b> No AI model is configured (MODEL_PROVIDER=mock). Suggested marks come from keyword overlap with
          the rubric, are labelled “DEMO” and always flagged for review. Configure a model provider for real evaluation.
        </div>
      ) : config ? (
        <div className="banner info small">Evaluations use <b>{config.model}</b> via {config.provider}. AI marks are suggestions; nothing reaches students until you approve and publish.</div>
      ) : null}
      {exam.stale_evaluations ? (
        <div className="banner error row">
          <span>
            The rubric changed after {exam.stale_evaluations} question evaluation(s) in {exam.stale_scripts} script(s) were produced.
            Those marks are out of date.
          </span>
          <div className="spacer" />
          <button className="small" disabled={busy} onClick={() => run(async () => { await post(`/exams/${exam.id}/reevaluate-stale`); await reload(); })}>
            Re-evaluate affected questions
          </button>
        </div>
      ) : null}
      <ErrorBanner error={error} />
      <div className="grid stats">
        <Stat v={s.uploaded} l="Scripts uploaded" />
        <Stat v={s.pending + s.processing} l="Not yet evaluated" tone="#7a2c6e" />
        <Stat v={s.needs_attention} l="Need attention" tone={s.needs_attention ? "#c2372b" : undefined} />
        <Stat v={s.failed} l="Failed" tone={s.failed ? "#c2372b" : undefined} />
        <Stat v={s.evaluated + s.needs_review} l="Awaiting review" tone="#d98505" />
        <Stat v={s.needs_review} l="Flagged for review" />
        <Stat v={s.approved} l="Approved" />
        <Stat v={s.published} l="Published" tone="#1a8c45" />
      </div>
      <div className="card">
        <h2>Workflow</h2>
        <table className="data">
          <tbody>
            {steps.map(([label, done, to, action], i) => (
              <tr key={i}>
                <td style={{ width: 28 }}>{done ? <span style={{ color: "#1a8c45" }}>✓</span> : <span className="faint">{i + 1}</span>}</td>
                <td>{label}</td>
                <td className="right"><NavLink className="btn small" to={`/exams/${exam.id}/${to}`}>{action}</NavLink></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function Publish({ exam, reload }: ExamTabProps) {
  const { busy, error, run } = useAction();
  const { data: subs, reload: reloadSubs } = useLoad(() => get<Submission[]>(`/exams/${exam.id}/submissions`), [exam.id]);
  const nav = useNavigate();
  const approved = subs?.filter((s) => s.status === "approved") ?? [];
  const toReview = subs?.filter((s) => s.status === "evaluated" || s.status === "needs_review") ?? [];
  const published = subs?.filter((s) => s.status === "published") ?? [];
  const [result, setResult] = useState<string | null>(null);
  return (
    <div className="stack">
      <ErrorBanner error={error} />
      {result ? <div className="banner ok">{result}</div> : null}
      <div className="card">
        <div className="section-title"><h2>Awaiting review</h2><span className="badge amber">{toReview.length}</span></div>
        {toReview.length === 0 ? <p className="muted">Nothing waiting for review.</p> : (
          <table className="data">
            <thead><tr><th>Script</th><th>Student</th><th>Status</th><th className="right">AI total</th><th className="right">Current total</th><th /></tr></thead>
            <tbody>
              {toReview.map((s) => (
                <tr key={s.id} className="clickable" onClick={() => nav(`/review/${s.id}`)}>
                  <td className="mono">{s.anon_code}</td>
                  <td>{s.student ? `${s.student.roll_number} · ${s.student.name}` : <span className="warn-text">not linked</span>}</td>
                  <td>{s.status === "needs_review" ? <span className="badge amber">Flagged</span> : <span className="badge green">Ready</span>} {s.stale ? <span className="badge red">Rubric changed</span> : null}</td>
                  <td className="right num">{s.total_ai ?? "–"}</td>
                  <td className="right num">{s.total_final ?? "–"}</td>
                  <td className="right"><span className="btn small">Review →</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      <div className="card">
        <div className="section-title">
          <h2>Approved, not yet published</h2><span className="badge slate">{approved.length}</span>
          <div className="spacer" />
          <button className="primary" disabled={busy || approved.length === 0}
            onClick={() => run(async () => {
              const r = await post<{ published: number; skipped: { submission_id: string; reason: string }[] }>(`/exams/${exam.id}/publish`, {});
              setResult(`Published ${r.published} result(s).` + (r.skipped.length ? ` Skipped ${r.skipped.length}: ${[...new Set(r.skipped.map((x) => x.reason))].join("; ")}.` : ""));
              await Promise.all([reload(), reloadSubs()]);
            })}>
            Publish approved results
          </button>
        </div>
        <p className="muted small">Students see only their own published result: final marks, criterion outcomes, approved feedback and evidence boxes. Internal notes, AI reasoning you did not approve and review flags are never shown.</p>
        {approved.map((s) => (
          <div key={s.id} className="row small" style={{ padding: "4px 0" }}>
            <span className="mono">{s.anon_code}</span>
            <span>{s.student ? `${s.student.roll_number} · ${s.student.name}` : <span className="warn-text">no student linked: will be skipped</span>}</span>
            <span className="spacer" />
            <span className="num">{s.total_final}</span>
          </div>
        ))}
      </div>
      <div className="card">
        <div className="section-title">
          <h2>Published</h2><span className="badge green">{published.length}</span>
          <div className="spacer" />
          <button className="danger" disabled={busy || published.length === 0}
            onClick={() => window.confirm("Withdraw all published results from students?") && run(async () => {
              const r = await post<{ withdrawn: number }>(`/exams/${exam.id}/unpublish`);
              setResult(`Withdrew ${r.withdrawn} result(s).`);
              await Promise.all([reload(), reloadSubs()]);
            })}>
            Withdraw all
          </button>
        </div>
        {exam.published_at ? <p className="muted small">Last published {fmtDate(exam.published_at)}.</p> : <p className="muted">Nothing published yet.</p>}
      </div>
      <Retention exam={exam} reload={reload} />
    </div>
  );
}

function Retention({ exam, reload }: ExamTabProps) {
  const { busy, error, run } = useAction();
  const nav = useNavigate();
  const [msg, setMsg] = useState<string | null>(null);
  return (
    <div className="card">
      <h2>Data retention</h2>
      <p className="muted small">Script files are kept for {exam.retention_days} days after publication (set on the setup page) and then deleted by the <code>purge-expired</code> maintenance command. Marks, the audit trail and the annotated copies students see are kept. You can delete files now.</p>
      <ErrorBanner error={error} />
      {msg ? <div className="banner ok">{msg}</div> : null}
      <div className="row">
        <button className="danger" disabled={busy} onClick={() => window.confirm("Delete all uploaded script PDFs and working copies for this examination? Marks and the annotated copies already published to students are kept. Deleted files cannot be recovered, and unreviewed scripts can no longer be viewed or re-evaluated.") && run(async () => {
          const r = await post<{ files_deleted: number }>(`/exams/${exam.id}/purge-files`, { include_published: false });
          setMsg(`Deleted ${r.files_deleted} file(s).`);
          await reload();
        })}>Delete script files now</button>
        <button className="danger" disabled={busy} onClick={() => window.confirm(`Delete the examination "${exam.name}" with all scripts, marks and published results? This cannot be undone.`) && run(async () => {
          await del(`/exams/${exam.id}`);
          nav("/");
        })}>Delete examination</button>
      </div>
    </div>
  );
}

interface AuditRow { id: number; at: string; user: string; action: string; entity_type: string; entity_id: string; details: Record<string, unknown> }

function Audit({ exam }: ExamTabProps) {
  const { data, error } = useLoad(() => get<AuditRow[]>(`/exams/${exam.id}/audit`), [exam.id]);
  return (
    <div className="card">
      <ErrorBanner error={error} />
      <table className="data">
        <thead><tr><th>When</th><th>Who</th><th>Action</th><th>Details</th></tr></thead>
        <tbody>
          {data?.map((r) => (
            <tr key={r.id}>
              <td className="nowrap small">{fmtDate(r.at)}</td>
              <td>{r.user}</td>
              <td className="mono">{r.action}</td>
              <td className="small muted mono">{Object.entries(r.details || {}).map(([k, v]) => `${k}=${typeof v === "object" ? JSON.stringify(v) : String(v)}`).join("  ")}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {data && data.length === 0 ? <div className="empty">No activity yet.</div> : null}
    </div>
  );
}
