import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { get } from "../api";
import PageViewer, { Legend } from "../components/PageViewer";
import { Btn, CriterionBadge, ErrorBanner, Tag, fmt, fmtDate, useLoad } from "../components/ui";
import type { StudentResult } from "../types";

export default function StudentResultView() {
  const { rid } = useParams();
  const { data, error } = useLoad(() => get<StudentResult>(`/student/results/${rid}`), [rid]);
  const [active, setActive] = useState<string | null>(null);
  if (error) return <div className="page"><ErrorBanner error={error} /><Link to="/results">Back to my results</Link></div>;
  if (!data) return <div className="empty">Loading…</div>;
  return (
    <div className="page">
      <div className="page-head">
        <div className="titles">
          <span className="crumb"><Link to="/results">My results</Link></span>
          <h1>{data.exam.name}</h1>
          <div className="facts">
            {[data.exam.subject, data.exam.course, data.exam.semester, data.exam.date].filter(Boolean).map((f) => <span key={f as string}>{f}</span>)}
            <span>Published {fmtDate(data.published_at)}</span>
          </div>
        </div>
        <div className="spacer" />
        <div className="ledger" style={{ border: 0, padding: 0 }}>
          <span className="score">{fmt(data.total)}</span>
          <div className="stack tight" style={{ gap: 0 }}>
            <span className="of">of {fmt(data.max_total)}</span>
            {data.rules ? <span className="meta">Counted: {data.rules}</span> : null}
          </div>
        </div>
      </div>
      <div className="grid" style={{ gridTemplateColumns: "minmax(0, 1fr) 420px", alignItems: "start" }}>
        <div className="card" style={{ background: "var(--mira-page-well)", borderColor: "transparent" }}>
          <div className="row wrap" style={{ marginBottom: "var(--spacing-3)" }}>
            <Legend items={data.legend} />
            <div className="spacer" />
            {active ? <Btn size="sm" variant="ghost" onClick={() => setActive(null)}>Show all</Btn> : null}
            <a className="btn small" href={`/api/student/results/${rid}/annotated.pdf?download=true`}>Download annotated PDF</a>
          </div>
          <p className="meta" style={{ marginBottom: "var(--spacing-3)" }}>Boxes mark where in your answer each criterion was found. Click a box or a criterion to link them.</p>
          <PageViewer pageCount={data.pages.length} pageSizes={data.pages} pageUrl={(i) => `/api/student/results/${rid}/pages/${i}.png?dpi=130`}
            boxes={data.annotations.map((a) => ({ ...a, marker: a.marker.replace(/^\d+\s+/, "") }))} activeCriterionId={active}
            onBoxClick={(b) => { setActive(b.criterion_evaluation_id); document.getElementById(`sc-${b.criterion_evaluation_id}`)?.scrollIntoView({ behavior: "smooth", block: "center" }); }} />
        </div>
        <div className="stack" style={{ position: "sticky", top: 72, maxHeight: "calc(100dvh - 88px)", overflowY: "auto", gap: "var(--spacing-3)" }}>
          {data.questions.map((q) => (
            <div key={q.number} className="qcard open">
              <div className="qc-head" style={{ cursor: "default" }}>
                <span className="q">Q{q.number}</span>
                {q.counted === false ? <Tag label="Not counted" /> : null}
                <div className="spacer" />
                <span className="fig"><b>{fmt(q.score)}</b> <span className="of">of {fmt(q.max_marks)}</span></span>
              </div>
              <div className="qc-body">
                <div className="q-text">{q.text}</div>
                {q.criteria.map((c) => (
                  <div key={c.criterion_evaluation_id} id={`sc-${c.criterion_evaluation_id}`}
                    className={`crit-row ${c.status} ${active === c.criterion_evaluation_id ? "active" : ""}`}
                    onClick={() => setActive(active === c.criterion_evaluation_id ? null : c.criterion_evaluation_id)}>
                    <div className="crit-top">
                      <span className="t">{c.title}</span>
                      <CriterionBadge status={c.status} />
                      <span className="fig"><b>{fmt(c.marks)}</b><span className="of">/{fmt(c.max_marks)}</span></span>
                    </div>
                    {c.feedback ? <div className="c-reason">{c.feedback}</div> : null}
                  </div>
                ))}
                {q.penalties.map((p, i) => (
                  <div key={i} className="crit-row penalty applied static">
                    <div className="crit-top"><span className="t">Deduction: {p.description}</span><span className="fig">−{fmt(p.marks)}</span></div>
                  </div>
                ))}
                {q.feedback ? <div className="ai-line"><b>Feedback:</b> {q.feedback}</div> : null}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
