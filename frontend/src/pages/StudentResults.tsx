import { Link } from "react-router-dom";
import { Loupe } from "@lucasmarkes/hairline/react";
import { get } from "../api";
import { ErrorBanner, fmt, fmtDate, useLoad } from "../components/ui";
import type { StudentResultSummary } from "../types";

export default function StudentResults() {
  const { data, error } = useLoad(() => get<StudentResultSummary[]>("/student/results"), []);
  return (
    <div className="page">
      <div className="page-head">
        <div className="titles">
          <h1>My results</h1>
          <p className="muted">Results appear here once your teacher has reviewed and published them.</p>
        </div>
      </div>
      <ErrorBanner error={error} />
      {!error && !data && <p role="status" className="loading-line">Loading results…</p>}
      {data && data.length === 0 ? (
        <div className="card">
          <div className="empty-figure">
            <div className="figure-box" aria-hidden="true"><Loupe intensity={0.5} label="A loupe over a blank ruled sheet" /></div>
            <h2>No published results yet</h2>
          </div>
        </div>
      ) : null}
      {data && data.length > 0 ? (
        <div className="card flush">
          {data.map((r) => (
            <Link key={r.id} to={`/results/${r.id}`} className="exam-row" style={{ gridTemplateColumns: "minmax(0, 1fr) auto" }}>
              <div className="stack tight" style={{ gap: 2 }}>
                <span className="name">{r.exam.name}</span>
                <span className="meta">{[r.exam.subject, r.exam.course, r.exam.semester, r.exam.date].filter(Boolean).join(", ")}</span>
                <span className="meta">Published {fmtDate(r.published_at)}</span>
              </div>
              <div className="ledger" style={{ border: 0, padding: 0 }}>
                <span className="score">{fmt(r.total)}</span><span className="of">of {fmt(r.max_total)}</span>
              </div>
            </Link>
          ))}
        </div>
      ) : null}
    </div>
  );
}
