import { useState } from "react";
import { get, patch, post } from "../api";
import { ErrorBanner, Modal, fmtDate, useAction, useLoad, usePoll } from "../components/ui";
import type { Job } from "../types";
import type { ExamTabProps } from "./ExamPage";

const STAGES: Record<string, string> = {
  preprocess: "Check document",
  identify: "Match answers",
  evaluate: "Evaluate",
  annotate: "Annotate PDF",
};

export default function Processing({ exam, reload }: ExamTabProps) {
  const [status, setStatus] = useState("");
  const jobs = useLoad(() => get<Job[]>(`/exams/${exam.id}/jobs${status ? `?status=${status}` : ""}`), [exam.id, status]);
  const active = (jobs.data ?? []).some((j) => j.status === "queued" || j.status === "running");
  usePoll(() => { jobs.reload(); }, active, 2500);
  const { busy, error, run } = useAction();
  const [logs, setLogs] = useState<{ job: Job; rows: { at: string; level: string; message: string }[] } | null>(null);
  const s = exam.stats;
  const refresh = async () => { await Promise.all([jobs.reload(), reload()]); };
  return (
    <div className="stack">
      <ErrorBanner error={error || jobs.error} />
      <div className="card row wrap">
        <span><b>{s.jobs_running}</b> running</span>
        <span><b>{s.jobs_queued}</b> queued</span>
        <span style={{ color: s.jobs_failed ? "#c2372b" : undefined }}><b>{s.jobs_failed}</b> failed</span>
        <span className="muted small">Failed stages are retried automatically with increasing delays; a stage that keeps failing stops and is listed here. Nothing is marked as evaluated unless it succeeded.</span>
        <div className="spacer" />
        <button disabled={busy || !s.jobs_failed} onClick={() => run(async () => { await post(`/exams/${exam.id}/jobs/retry-failed`); await refresh(); })}>Retry all failed</button>
        <button disabled={busy} onClick={() => run(async () => { await patch(`/exams/${exam.id}/processing`, { paused: !exam.processing_paused }); await refresh(); })}>
          {exam.processing_paused ? "Resume processing" : "Pause processing"}
        </button>
      </div>
      <div className="card">
        <div className="section-title">
          <h2>Jobs</h2>
          <select value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">All</option>
            <option value="queued,running">Queued / running</option>
            <option value="failed">Failed</option>
            <option value="succeeded">Succeeded</option>
          </select>
          <div className="spacer" />
          <button className="small" onClick={() => jobs.reload()}>Refresh</button>
        </div>
        <table className="data">
          <thead><tr><th>Script</th><th>Stage</th><th>Status</th><th>Attempts</th><th>Created</th><th>Last error</th><th /></tr></thead>
          <tbody>
            {jobs.data?.map((j) => (
              <tr key={j.id}>
                <td className="mono">{j.anon_code}</td>
                <td>{STAGES[j.stage] ?? j.stage}</td>
                <td><span className={`badge ${j.status === "failed" ? "red" : j.status === "succeeded" ? "green" : j.status === "cancelled" ? "gray" : "blue"}`}>{j.status}</span>
                  {j.status === "queued" && j.attempts > 0 && j.run_after ? <div className="small muted">retry at {new Date(j.run_after).toLocaleTimeString()}</div> : null}
                </td>
                <td className="num">{j.attempts}/{j.max_attempts}</td>
                <td className="small nowrap">{fmtDate(j.created_at)}</td>
                <td className="small error-text" style={{ maxWidth: 340 }}>{j.last_error}</td>
                <td className="right nowrap">
                  <button className="small ghost" onClick={() => run(async () => setLogs({ job: j, rows: await get(`/jobs/${j.id}/logs`) }))}>Log</button>
                  {j.status === "failed" ? <button className="small" disabled={busy} onClick={() => run(async () => { await post(`/jobs/${j.id}/retry`); await refresh(); })}>Retry</button> : null}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {jobs.data && jobs.data.length === 0 ? <div className="empty">No jobs.</div> : null}
      </div>
      {logs ? (
        <Modal title={`${STAGES[logs.job.stage] ?? logs.job.stage} · ${logs.job.anon_code}`} onClose={() => setLogs(null)}>
          {logs.rows.map((r, i) => (
            <div key={i} className="small" style={{ padding: "3px 0", borderBottom: "1px solid var(--line)" }}>
              <span className="faint">{new Date(r.at).toLocaleTimeString()}</span>{" "}
              <span className={r.level === "error" ? "error-text" : r.level === "warning" ? "warn-text" : ""}>{r.message}</span>
            </div>
          ))}
        </Modal>
      ) : null}
    </div>
  );
}
