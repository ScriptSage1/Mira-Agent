import { useState } from "react";
import { Link, Route, Routes, useLocation, useNavigate, useParams } from "react-router-dom";
import { TabList, Tab } from "@astryxdesign/core/TabList";
import { del, get, post } from "../api";
import { useAuth } from "../auth";
import { Btn, ErrorBanner, Icon, Notice, Tag, fmtDate, useAction, useLoad, usePoll } from "../components/ui";
import type { ExamDetail, Submission } from "../types";
import ExamSetup from "./ExamSetup";
import Roster from "./Roster";
import Scripts from "./Scripts";
import Processing from "./Processing";
import PixelProgress from "../components/PixelProgress";
import Calibration from "./Calibration";

export interface ExamTabProps {
  exam: ExamDetail;
  reload: () => Promise<void>;
}

export default function ExamPage() {
  const { examId } = useParams();
  const loc = useLocation();
  const { data: exam, error, reload } = useLoad(() => get<ExamDetail>(`/exams/${examId}`), [examId]);
  const busy = !!exam && (exam.stats.jobs_queued > 0 || exam.stats.jobs_running > 0);
  usePoll(reload, busy, 3000);
  if (error && !exam) return <div className="page"><ErrorBanner error={error} /></div>;
  if (!exam) return <div className="empty">Loading…</div>;
  const s = exam.stats;
  const base = `/exams/${exam.id}`;
  const toReview = s.evaluated + s.needs_review;
  const current = loc.pathname.slice(base.length).replace(/^\//, "").split("/")[0] || "overview";
  const facts = [exam.subject, exam.course, exam.semester, exam.exam_date].filter(Boolean) as string[];
  return (
    <div className="page">
      <div className="page-head" style={{ marginBottom: "var(--spacing-4)" }}>
        <div className="titles">
          <span className="crumb"><Link to="/">Examinations</Link></span>
          <h1>{exam.name}</h1>
          <div className="facts">
            {facts.map((f) => <span key={f}>{f}</span>)}
            <span>{exam.max_marks} marks</span>
          </div>
        </div>
        <div className="spacer" />
        {exam.processing_paused && !busy ? <Tag label="Processing paused" tone="warning" /> : null}
      </div>
      <PixelProgress examId={exam.id} paused={exam.processing_paused} busy={busy} />
      <div className="exam-tabs">
        <TabList value={current} onChange={() => undefined} hasDivider edge="outsetStart">
          <Tab value="overview" label="Overview" href={base} />
          <Tab value="setup" label="Questions and rubric" href={`${base}/setup`}
            endContent={!exam.validation.ready ? <Icon icon={"warning" as never} size="sm" color="error" label="Not ready" /> : undefined} />
          <Tab value="students" label="Students" href={`${base}/students`} endContent={<span className="count">{s.students}</span>} />
          <Tab value="scripts" label="Scripts" href={`${base}/scripts`} endContent={<span className="count">{s.uploaded}</span>} />
          <Tab value="processing" label="Processing" href={`${base}/processing`}
            endContent={s.jobs_failed ? <span className="count error-text">{s.jobs_failed} failed</span> : undefined} />
          <Tab value="calibration" label="Calibration" href={`${base}/calibration`} />
          <Tab value="review" label="Review" href={`${base}/review`} endContent={toReview ? <b className="count">{toReview}</b> : undefined} />
          <Tab value="publish" label="Publish" href={`${base}/publish`} />
          <Tab value="audit" label="Audit log" href={`${base}/audit`} />
          <Tab value="settings" label="Settings" href={`${base}/settings`} />
        </TabList>
      </div>
      <Routes>
        <Route index element={<Overview exam={exam} reload={reload} />} />
        <Route path="setup" element={<ExamSetup exam={exam} reload={reload} />} />
        <Route path="students" element={<Roster exam={exam} reload={reload} />} />
        <Route path="scripts" element={<Scripts exam={exam} reload={reload} />} />
        <Route path="processing" element={<Processing exam={exam} reload={reload} />} />
        <Route path="calibration" element={<Calibration exam={exam} reload={reload} />} />
        <Route path="settings" element={<Retention exam={exam} reload={reload} />} />
        <Route path="review" element={<Publish key="review" review exam={exam} reload={reload} />} />
        <Route path="publish" element={<Publish exam={exam} reload={reload} />} />
        <Route path="audit" element={<Audit exam={exam} reload={reload} />} />
      </Routes>
    </div>
  );
}

function Overview({ exam, reload }: ExamTabProps) {
  const s = exam.stats;
  const { config } = useAuth();
  const { busy, error, run } = useAction();
  const toReview = s.evaluated + s.needs_review;
  const attention = s.needs_attention + s.failed;
  const steps: [string, boolean, string, string][] = [
    ["Add questions and a rubric for every question", exam.validation.ready, "setup", "Open setup"],
    ["Add students to the roster", s.students > 0, "students", "Add students"],
    ["Upload answer scripts", s.uploaded > 0, "scripts", "Upload"],
    ["Calibrate on a few scripts (recommended)", false, "calibration", "Calibrate"],
    ["Evaluate all scripts", s.uploaded > 0 && s.pending === 0 && s.processing === 0 && s.evaluated + s.needs_review + s.approved + s.published > 0, "scripts", "Evaluate"],
    ["Review and approve every script", s.uploaded > 0 && s.approved + s.published === s.uploaded, "review", "Review"],
    ["Publish results to students", s.published > 0, "publish", "Publish"],
  ];
  const next = steps.findIndex(([, done], i) => !done && i !== 3);
  return (
    <div className="stack">
      {exam.stale_evaluations ? (
        <Notice tone="error" action={<Btn size="sm" disabled={busy} onClick={() => run(async () => { await post(`/exams/${exam.id}/reevaluate-stale`); await reload(); })}>Re-evaluate affected questions</Btn>}>
          The rubric changed after {exam.stale_evaluations} question evaluation(s) in {exam.stale_scripts} script(s) were produced. Those marks are out of date.
        </Notice>
      ) : null}
      <ErrorBanner error={error} />
      <div className="card flush summary">
        <div className="key"><span className="v">{toReview}</span><span className="l">Waiting for your review{s.needs_review ? `, ${s.needs_review} flagged` : ""}</span></div>
        <div><span className="v">{s.uploaded}</span><span className="l">Scripts uploaded</span></div>
        <div><span className="v">{s.pending + s.processing}</span><span className="l">Not yet evaluated</span></div>
        <div><span className={`v ${attention ? "alert" : ""}`}>{attention}</span><span className="l">Need attention or failed</span></div>
        <div><span className="v">{s.approved + s.published}</span><span className="l">Approved, {s.published} published</span></div>
      </div>
      <div className="split">
        <div className="card">
          <div className="card-head"><h2>Workflow</h2></div>
          <ol className="steps">
            {steps.map(([label, done, to, action], i) => (
              <li key={i} className={done ? "done" : ""}>
                <span className="mark">{done ? <Icon icon={"check" as never} size="xsm" label="Done" /> : i + 1}</span>
                <span className="label">{label}</span>
                <Btn size="sm" variant={i === next ? "primary" : "secondary"} href={`/exams/${exam.id}/${to}`}>{action}</Btn>
              </li>
            ))}
          </ol>
        </div>
        <div className="card">
          <div className="card-head"><h2>How marks are made</h2></div>
          <div className="stack tight">
            {config && !config.demo_mode ? <p>Evaluations use <b>{config.model}</b> through {config.provider}.</p> : null}
            <p className="muted">Every mark is a suggestion until you approve it. Check each suggestion against the rubric and the highlighted answer. Confirm every flagged question before approval.</p>
            <p className="muted">Nothing reaches a student until you approve the script and publish the results.</p>
          </div>
        </div>
      </div>
    </div>
  );
}

function Publish({ exam, reload, review = false }: ExamTabProps & { review?: boolean }) {
  const { busy, error, run } = useAction();
  const { data: subs, error: loadError, reload: reloadSubs } = useLoad(() => get<Submission[]>(`/exams/${exam.id}/submissions`), [exam.id]);
  const nav = useNavigate();
  const approved = subs?.filter((s) => s.status === "approved") ?? [];
  const toReview = subs?.filter((s) => s.status === "evaluated" || s.status === "needs_review") ?? [];
  const published = subs?.filter((s) => s.status === "published") ?? [];
  const [result, setResult] = useState<string | null>(null);
  if (!subs) return loadError ? <ErrorBanner error={loadError} /> : <p className="loading-line" role="status">Loading scripts…</p>;
  return (
    <div className="stack">
      <ErrorBanner error={error || loadError} />
      {result ? <Notice tone="success">{result}</Notice> : null}
      {review ? <>
      <nav className="row wrap"><p className="muted">Check flagged questions before approving each script.</p>
        <Link className="btn small" to={`/exams/${exam.id}/publish`}>Approved ({approved.length}) → Publish</Link></nav>
      <div className="card flush">
        <div className="card-head"><h2>Waiting for review</h2><span className="aside">{toReview.length}</span></div>
        {toReview.length === 0 ? <div className="empty">Nothing waiting for review.</div> : (
          <table className="data">
            <thead><tr><th>Script</th><th>Student</th><th>Status</th><th className="right">Suggested total</th><th className="right">Current total</th><th /></tr></thead>
            <tbody>
              {toReview.map((s) => (
                <tr key={s.id} className="clickable" onClick={() => nav(`/review/${s.id}`)}>
                  <td className="mono">{s.anon_code}</td>
                  <td>{s.student ? <>{s.student.name}<span className="cell-sub">{s.student.roll_number}</span></> : <span className="warn-text">Not linked</span>}</td>
                  <td><div className="row tight">{s.status === "needs_review" ? <Tag label="Flagged" tone="warning" /> : <Tag label="Ready" tone="success" />}{s.stale ? <Tag label="Rubric changed" tone="error" /> : null}</div></td>
                  <td className="right num">{s.total_ai ?? "–"}</td>
                  <td className="right num">{s.total_final ?? "–"}</td>
                  <td className="right"><Btn size="sm" href={`/review/${s.id}`}>Review</Btn></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      </> : <>
      {toReview.length > 0 && <Link to={`/exams/${exam.id}/review`}>{toReview.length} still awaiting review →</Link>}
      <div className="card">
        <div className="card-head">
          <h2>Approved, not yet published</h2><span className="aside">{approved.length}</span>
          <div className="spacer" />
          <Btn variant="primary" disabled={busy || approved.length === 0}
            onClick={() => run(async () => {
              if (!window.confirm(`Release ${approved.length} approved result(s) to linked students?`)) return;
              const r = await post<{ published: number; skipped: { submission_id: string; reason: string }[] }>(`/exams/${exam.id}/publish`, { submission_ids: approved.map(s => s.id) });
              setResult(`Published ${r.published} result${r.published === 1 ? "" : "s"}.` + (r.skipped.length ? ` Skipped ${r.skipped.length}: ${[...new Set(r.skipped.map((x) => x.reason))].join("; ")}.` : ""));
              await Promise.all([reload(), reloadSubs()]);
            })}>
            Publish approved results
          </Btn>
        </div>
        <p className="muted prose">Students see only their own published result: final marks, criterion outcomes, approved feedback and evidence boxes. Internal notes, AI reasoning you did not approve and review flags are never shown.</p>
        {approved.length ? (
          <table className="data" style={{ marginTop: "var(--spacing-3)" }}>
            <tbody>
              {approved.map((s) => (
                <tr key={s.id}>
                  <td className="mono">{s.anon_code}</td>
                  <td>{s.student ? `${s.student.roll_number}, ${s.student.name}` : <span className="warn-text">No student linked: will be skipped</span>}</td>
                  <td className="right num">{s.total_final}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
      </div>
      <div className="card">
        <div className="card-head">
          <h2>Published</h2><span className="aside">{published.length}</span>
          <div className="spacer" />
          {published.length > 0 && <a className="btn small" href={`/api/exams/${exam.id}/marks.csv`} download>Export as CSV</a>}
          <Btn variant="danger" disabled={busy || published.length === 0}
            onClick={() => window.confirm("Withdraw all published results from students?") && run(async () => {
              const r = await post<{ withdrawn: number }>(`/exams/${exam.id}/unpublish`);
              setResult(`Withdrew ${r.withdrawn} result(s).`);
              await Promise.all([reload(), reloadSubs()]);
            })}>
            Withdraw all
          </Btn>
        </div>
        <p className="muted">{exam.published_at ? `Last published ${fmtDate(exam.published_at)}.` : "Nothing published yet."}</p>
      </div>
      </>}
    </div>
  );
}

function Retention({ exam, reload }: ExamTabProps) {
  const { busy, error, run } = useAction();
  const nav = useNavigate();
  const [msg, setMsg] = useState<string | null>(null);
  return (
    <div className="card">
      <div className="card-head"><h2>Data retention</h2></div>
      <div className="stack">
        <p className="muted prose">Script files are kept for {exam.retention_days} days after publication (set on the setup page) and then deleted by the <code>purge-expired</code> maintenance command. Marks, the audit trail and the annotated copies students see are kept. You can delete files now.</p>
        <ErrorBanner error={error} />
        {msg ? <Notice tone="success">{msg}</Notice> : null}
        <div className="row">
          <Btn variant="danger" disabled={busy} onClick={() => window.confirm("Delete all uploaded script PDFs and working copies for this examination? Marks and the annotated copies already published to students are kept. Deleted files cannot be recovered, and unreviewed scripts can no longer be viewed or re-evaluated.") && run(async () => {
            const r = await post<{ files_deleted: number }>(`/exams/${exam.id}/purge-files`, { include_published: false });
            setMsg(`Deleted ${r.files_deleted} file(s).`);
            await reload();
          })}>Delete script files now</Btn>
          <Btn variant="danger" disabled={busy} onClick={() => window.confirm(`Delete the examination "${exam.name}" with all scripts, marks and published results? This cannot be undone.`) && run(async () => {
            await del(`/exams/${exam.id}`);
            nav("/");
          })}>Delete examination</Btn>
        </div>
      </div>
    </div>
  );
}

interface AuditRow { id: number; at: string; user: string; action: string; entity_type: string; entity_id: string; details: Record<string, unknown> }

function Audit({ exam }: ExamTabProps) {
  const { data, error } = useLoad(() => get<AuditRow[]>(`/exams/${exam.id}/audit`), [exam.id]);
  return (
    <div className="card flush">
      <ErrorBanner error={error} />
      {!error && !data && <p role="status" className="loading-line">Loading activity…</p>}
      <table className="data">
        <thead><tr><th>When</th><th>Who</th><th>Action</th><th>Details</th></tr></thead>
        <tbody>
          {data?.map((r) => (
            <tr key={r.id}>
              <td className="nowrap small top">{fmtDate(r.at)}</td>
              <td className="top">{r.user}</td>
              <td className="mono top">{r.action}</td>
              <td className="small muted mono top">{Object.entries(r.details || {}).map(([k, v]) => `${k}=${typeof v === "object" ? JSON.stringify(v) : String(v)}`).join("  ")}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {data && data.length === 0 ? <div className="empty">No activity yet.</div> : null}
    </div>
  );
}
