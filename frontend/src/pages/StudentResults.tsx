import { Link } from "react-router-dom";
import { get } from "../api";
import { ErrorBanner, fmt, fmtDate, useLoad } from "../components/ui";
import type { StudentResultSummary } from "../types";

export default function StudentResults() {
  const { data, error } = useLoad(() => get<StudentResultSummary[]>("/student/results"), []);
  return (
    <div className="page">
      <h1>My results</h1>
      <p className="muted">Results appear here once your teacher has reviewed and published them.</p>
      <ErrorBanner error={error} />
      {data && data.length === 0 ? <div className="card empty">No published results yet.</div> : null}
      <div className="grid cols-2" style={{ marginTop: 14 }}>
        {data?.map((r) => (
          <Link key={r.id} to={`/results/${r.id}`} className="card" style={{ color: "inherit", textDecoration: "none" }}>
            <div className="row top">
              <div>
                <h2 style={{ marginBottom: 2 }}>{r.exam.name}</h2>
                <div className="small muted">{[r.exam.subject, r.exam.course, r.exam.semester, r.exam.date].filter(Boolean).join(" · ")}</div>
              </div>
              <div className="spacer" />
              <div className="num" style={{ fontSize: 22, fontWeight: 600 }}>{fmt(r.total)}<span className="muted" style={{ fontSize: 14 }}> / {fmt(r.max_total)}</span></div>
            </div>
            <div className="small faint" style={{ marginTop: 8 }}>Published {fmtDate(r.published_at)}</div>
          </Link>
        ))}
      </div>
    </div>
  );
}
