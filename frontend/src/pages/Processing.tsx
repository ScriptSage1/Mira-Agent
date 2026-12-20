import { useState } from "react";
import { get, patch, post } from "../api";
import { Btn, Choice, ErrorBanner, Modal, Tag, fmtDate, useAction, useLoad, usePoll } from "../components/ui";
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
  if (!jobs.data) return jobs.error ? <ErrorBanner error={jobs.error} /> : <p className="loading-line" role="status">Loading jobs…</p>;
  return (
    <div className="stack">
      <ErrorBanner error={error || jobs.error} />
      <div className="card flush">
        <div className="summary" style={{ gridTemplateColumns: "repeat(3, minmax(0, 1fr)) minmax(0, 2fr)" }}>
          <div><span className="v">{s.jobs_running}</span><span className="l">Running</span></div>
          <div><span className="v">{s.jobs_queued}</span><span className="l">Queued</span></div>
          <div><span className={`v ${s.jobs_failed ? "alert" : ""}`}>{s.jobs_failed}</span><span className="l">Failed</span></div>
          <div className="stack tight" style={{ justifyContent: "center" }}>
            <p className="meta">Failed stages are retried automatically with growing delays. A stage that keeps failing stops and is listed here. Nothing is marked as evaluated unless it succeeded.</p>
            <div className="row tight">
              <Btn size="sm" disabled={busy || !s.jobs_failed} onClick={() => run(async () => { await post(`/exams/${exam.id}/jobs/retry-failed`); await refresh(); })}>Retry all failed</Btn>
              <Btn size="sm" disabled={busy} onClick={() => run(async () => { await patch(`/exams/${exam.id}/processing`, { paused: !exam.processing_paused }); await refresh(); })}>
                {exam.processing_paused ? "Resume processing" : "Pause processing"}
              </Btn>
            </div>
          </div>
        </div>
      </div>
      <div className="card flush">
        <div className="card-head">
          <h2>Jobs</h2>
          <Choice label="Show jobs" hideLabel size="sm" width={200} value={status} onChange={setStatus}
            options={[{ value: "", label: "All jobs" }, { value: "queued,running", label: "Queued or running" }, { value: "failed", label: "Failed" }, { value: "succeeded", label: "Succeeded" }]} />
          <div className="spacer" />
          <Btn size="sm" variant="ghost" onClick={() => jobs.reload()}>Refresh</Btn>
        </div>
        <table className="data">
          <thead><tr><th>Script</th><th>Stage</th><th>Status</th><th className="right">Attempts</th><th>Created</th><th>Last error</th><th /></tr></thead>
          <tbody>
            {jobs.data?.map((j) => (
              <tr key={j.id}>
                <td className="mono">{j.anon_code}</td>
                <td>{STAGES[j.stage] ?? j.stage}</td>
                <td>
                  <Tag label={j.status.charAt(0).toUpperCase() + j.status.slice(1)} tone={j.status === "failed" ? "error" : j.status === "succeeded" ? "success" : "neutral"} />
                  {j.status === "queued" && j.attempts > 0 && j.run_after ? <span className="cell-sub">Retry at {new Date(j.run_after).toLocaleTimeString()}</span> : null}
                </td>
                <td className="right num">{j.attempts} of {j.max_attempts}</td>
                <td className="small nowrap">{fmtDate(j.created_at)}</td>
                <td className="error-text" style={{ maxWidth: 340 }}>{j.last_error}</td>
                <td className="right">
                  <span className="actions">
                    <Btn size="sm" variant="ghost" onClick={() => run(async () => setLogs({ job: j, rows: await get(`/jobs/${j.id}/logs`) }))}>Log</Btn>
                    {j.status === "failed" ? <Btn size="sm" disabled={busy} onClick={() => run(async () => { await post(`/jobs/${j.id}/retry`); await refresh(); })}>Retry</Btn> : null}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {jobs.data && jobs.data.length === 0 ? <div className="empty">No jobs.</div> : null}
      </div>
      {logs ? (
        <Modal title={`${STAGES[logs.job.stage] ?? logs.job.stage}, ${logs.job.anon_code}`} onClose={() => setLogs(null)}>
          <table className="data">
            <tbody>
              {logs.rows.map((r, i) => (
                <tr key={i}>
                  <td className="small muted nowrap num top">{new Date(r.at).toLocaleTimeString()}</td>
                  <td className={r.level === "error" ? "error-text" : r.level === "warning" ? "warn-text" : "small"}>{r.message}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Modal>
      ) : null}
    </div>
  );
}
