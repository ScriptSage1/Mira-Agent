import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { get } from "../api";
import PageViewer, { Legend } from "../components/PageViewer";
import { CriterionBadge, ErrorBanner, fmt, fmtDate, useLoad } from "../components/ui";
import type { StudentResult } from "../types";

export default function StudentResultView() {
  const { rid } = useParams();
  const { data, error } = useLoad(() => get<StudentResult>(`/student/results/${rid}`), [rid]);
  const [active, setActive] = useState<string | null>(null);
  if (error) return <div className="page"><ErrorBanner error={error} /><Link to="/results">Back to my results</Link></div>;
  if (!data) return <div className="empty">Loading…</div>;
  return (
    <div className="page wide" style={{ maxWidth: 1400 }}>
      <div className="small"><Link to="/results">My results</Link> /</div>
      <div className="row top" style={{ marginBottom: 12 }}>
        <div>
          <h1>{data.exam.name}</h1>
          <div className="muted small">{[data.exam.subject, data.exam.course, data.exam.semester, data.exam.date].filter(Boolean).join(" · ")} · published {fmtDate(data.published_at)}</div>
        </div>
        <div className="spacer" />
        <div className="num" style={{ fontSize: 26, fontWeight: 600 }}>{fmt(data.total)}<span className="muted" style={{ fontSize: 15 }}> / {fmt(data.max_total)}</span></div>
      </div>
      <div className="grid" style={{ gridTemplateColumns: "minmax(0, 1fr) 420px", alignItems: "start" }}>
        <div className="card" style={{ background: "#e9ebef" }}>
          <div className="row" style={{ marginBottom: 10 }}>
            <Legend items={data.legend} />
            <div className="spacer" />
            {active ? <button className="small" onClick={() => setActive(null)}>Show all</button> : null}
            <a className="btn small" href={`/api/student/results/${rid}/annotated.pdf?download=true`}>Download annotated PDF</a>
          </div>
          <p className="small muted">Boxes mark where in your answer each criterion was found. Click a box or a criterion to link them.</p>
          <PageViewer pageCount={data.pages.length} pageSizes={data.pages} pageUrl={(i) => `/api/student/results/${rid}/pages/${i}.png?dpi=130`}
            boxes={data.annotations.map((a) => ({ ...a, marker: a.marker.replace(/^\d+\s+/, "") }))} activeCriterionId={active}
            onBoxClick={(b) => { setActive(b.criterion_evaluation_id); document.getElementById(`sc-${b.criterion_evaluation_id}`)?.scrollIntoView({ behavior: "smooth", block: "center" }); }} />
        </div>
        <div style={{ position: "sticky", top: 64, maxHeight: "calc(100vh - 80px)", overflowY: "auto" }}>
          {data.questions.map((q) => (
            <div key={q.number} className="qcard">
              <div className="qc-head">
                <b>Question {q.number}</b>
                <div className="spacer" />
                <span className="num"><b>{fmt(q.score)}</b> / {fmt(q.max_marks)}</span>
              </div>
              <div className="qc-body">
                <div className="small muted" style={{ marginBottom: 6 }}>{q.text}</div>
                {q.criteria.map((c) => (
                  <div key={c.criterion_evaluation_id} id={`sc-${c.criterion_evaluation_id}`}
                    className={`ccard ${c.status} ${active === c.criterion_evaluation_id ? "active" : ""}`}
                    onClick={() => setActive(active === c.criterion_evaluation_id ? null : c.criterion_evaluation_id)}>
                    <div className="row">
                      <span style={{ flex: 1 }}>{c.title}</span>
                      <CriterionBadge status={c.status} />
                      <span className="num">{fmt(c.marks)}/{fmt(c.max_marks)}</span>
                    </div>
                    {c.feedback ? <div className="small muted" style={{ marginTop: 4 }}>{c.feedback}</div> : null}
                  </div>
                ))}
                {q.penalties.map((p, i) => (
                  <div key={i} className="ccard" style={{ borderLeftColor: "#c2372b", cursor: "default" }}>
                    <div className="row"><span style={{ flex: 1 }}>Deduction: {p.description}</span><span className="num">−{fmt(p.marks)}</span></div>
                  </div>
                ))}
                {q.feedback ? <div className="ai-line" style={{ marginTop: 8 }}><b>Feedback:</b> {q.feedback}</div> : null}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
