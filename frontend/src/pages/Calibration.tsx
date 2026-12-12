import { useState } from "react";
import { Link } from "react-router-dom";
import { get, put } from "../api";
import { ErrorBanner, Modal, StatusBadge, fmt, useAction, useLoad } from "../components/ui";
import type { Submission } from "../types";
import type { ExamTabProps } from "./ExamPage";

interface Stats { n: number; mean_ai?: number; mean_teacher?: number; bias?: number; mae?: number; exact_agreement?: number }
interface CritRow extends Stats { criterion_id: string; question: string; key: string; title: string; max_marks: number; summary: string; override_rate?: number }
interface Report {
  calibration_scripts: { id: string; anon_code: string; status: Submission["status"]; blind_marks_entered: number }[];
  blind: { overall: Stats; criteria: CritRow[]; largest_disagreements: { submission_id: string; anon_code: string; question: string; criterion: string; ai: number; teacher: number; ai_reason: string }[] };
  review: { overall: Stats; criteria: CritRow[] };
  includes_demo_evaluations: boolean;
  note: string;
}

export default function Calibration({ exam }: ExamTabProps) {
  const rep = useLoad(() => get<Report>(`/exams/${exam.id}/calibration`), [exam.id]);
  const [marking, setMarking] = useState<string | null>(null);
  const r = rep.data;
  return (
    <div className="stack">
      <ErrorBanner error={rep.error} />
      <div className="card">
        <h2>How calibration works</h2>
        <ol className="small muted" style={{ margin: 0, paddingLeft: 18 }}>
          <li>On the Scripts tab, select a few representative scripts and choose <i>Evaluate as calibration sample</i>.</li>
          <li>Enter your own marks for those scripts below <b>without looking at the AI marks</b> (blind marking).</li>
          <li>Compare: the report shows, per criterion, how far the AI is from your marks. Tighten the rubric wording where it disagrees, then evaluate the rest.</li>
        </ol>
        {r?.includes_demo_evaluations ? <div className="banner demo small" style={{ marginTop: 10 }}>Some of these evaluations come from demo mode (keyword heuristic). Agreement figures for them say nothing about a real AI model.</div> : null}
      </div>
      <div className="card">
        <h2>Calibration scripts</h2>
        {r && r.calibration_scripts.length === 0 ? <p className="muted">No calibration scripts yet.</p> : null}
        <table className="data">
          <tbody>
            {r?.calibration_scripts.map((s) => (
              <tr key={s.id}>
                <td className="mono">{s.anon_code}</td>
                <td><StatusBadge status={s.status} /></td>
                <td className="small muted">{s.blind_marks_entered ? `${s.blind_marks_entered} blind mark(s) entered` : "no blind marks yet"}</td>
                <td className="right"><button className="small primary" onClick={() => setMarking(s.id)}>Enter my marks</button> <Link className="btn small" to={`/review/${s.id}`}>Open review</Link></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {r ? (
        <>
          <ReportTable title="AI vs your blind marks" overall={r.blind.overall} rows={r.blind.criteria} note={r.note} />
          {r.blind.largest_disagreements.length ? (
            <div className="card">
              <h2>Largest disagreements</h2>
              <table className="data">
                <thead><tr><th>Script</th><th>Criterion</th><th className="right">AI</th><th className="right">You</th><th>AI reason</th></tr></thead>
                <tbody>
                  {r.blind.largest_disagreements.map((d, i) => (
                    <tr key={i}>
                      <td className="mono"><Link to={`/review/${d.submission_id}`}>{d.anon_code}</Link></td>
                      <td>Q{d.question} · {d.criterion}</td>
                      <td className="right num">{d.ai}</td>
                      <td className="right num">{d.teacher}</td>
                      <td className="small muted">{d.ai_reason}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
          <ReportTable title="AI vs final marks after your review (all reviewed scripts)" overall={r.review.overall} rows={r.review.criteria} withOverride />
        </>
      ) : null}
      {marking ? <BlindMarking sid={marking} step={exam.mark_step} onClose={() => { setMarking(null); rep.reload(); }} /> : null}
    </div>
  );
}

function ReportTable({ title, overall, rows, note, withOverride }: { title: string; overall: Stats; rows: CritRow[]; note?: string; withOverride?: boolean }) {
  return (
    <div className="card">
      <h2>{title}</h2>
      {overall.n === 0 ? <p className="muted">No data yet.</p> : (
        <>
          <div className="row wrap small" style={{ gap: 20, marginBottom: 10 }}>
            <span>{overall.n} criterion marks compared</span>
            <span>Mean difference (AI − you): <b>{fmt(overall.bias)}</b></span>
            <span>Mean absolute difference: <b>{fmt(overall.mae)}</b></span>
            <span>Exact agreement: <b>{fmt((overall.exact_agreement ?? 0) * 100, 0)}%</b></span>
          </div>
          <table className="data">
            <thead><tr><th>Criterion</th><th className="right">n</th><th className="right">AI mean</th><th className="right">Your mean</th><th className="right">Abs. diff</th><th className="right">Agree</th>{withOverride ? <th className="right">Changed</th> : null}<th>Reading</th></tr></thead>
            <tbody>
              {rows.map((c) => (
                <tr key={c.criterion_id}>
                  <td>Q{c.question} · {c.key} <span className="muted small">{c.title}</span></td>
                  <td className="right num">{c.n}</td>
                  <td className="right num">{fmt(c.mean_ai)}</td>
                  <td className="right num">{fmt(c.mean_teacher)}</td>
                  <td className="right num">{fmt(c.mae)}</td>
                  <td className="right num">{fmt((c.exact_agreement ?? 0) * 100, 0)}%</td>
                  {withOverride ? <td className="right num">{fmt((c.override_rate ?? 0) * 100, 0)}%</td> : null}
                  <td className="small">{c.summary}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
      {note ? <p className="small faint" style={{ marginTop: 8 }}>{note}</p> : null}
    </div>
  );
}

interface BlindData {
  submission: Submission;
  questions: { question_id: string; number: string; text: string; max_marks: number; criteria: { id: string; key: string; title: string; max_marks: number; description: string }[] }[];
  marks: Record<string, number>;
}

function BlindMarking({ sid, step, onClose }: { sid: string; step: number; onClose: () => void }) {
  const { data, error } = useLoad(() => get<BlindData>(`/submissions/${sid}/blind-marks`), [sid]);
  const [marks, setMarks] = useState<Record<string, string>>({});
  const { busy, error: e2, run } = useAction();
  const val = (id: string) => marks[id] ?? (data?.marks[id] !== undefined ? String(data.marks[id]) : "");
  return (
    <Modal title={data ? `Blind marks · ${data.submission.anon_code}` : "Blind marks"} onClose={onClose}>
      <ErrorBanner error={error || e2} />
      <p className="small muted">Read the script (<a href={`/api/submissions/${sid}/original.pdf`} target="_blank" rel="noreferrer">open original PDF</a>) and mark each criterion. AI marks are hidden here on purpose.</p>
      {data?.questions.map((q) => (
        <div key={q.question_id} className="crit">
          <b>Q{q.number}</b> <span className="small muted">{q.max_marks} marks</span>
          {q.criteria.map((c) => (
            <div key={c.id} className="row" style={{ marginTop: 6 }}>
              <span className="mono small" style={{ width: 26 }}>{c.key}</span>
              <span className="small" style={{ flex: 1 }} title={c.description}>{c.title}</span>
              <input className="marks" type="number" min="0" max={c.max_marks} step={step} value={val(c.id)} onChange={(e) => setMarks({ ...marks, [c.id]: e.target.value })} />
              <span className="small muted">/ {c.max_marks}</span>
            </div>
          ))}
        </div>
      ))}
      <div className="row" style={{ marginTop: 12 }}>
        <div className="spacer" />
        <button onClick={onClose}>Close</button>
        <button className="primary" disabled={busy} onClick={() => run(async () => {
          const body: Record<string, number> = {};
          for (const [k, v] of Object.entries(marks)) if (v !== "") body[k] = Number(v);
          await put(`/submissions/${sid}/blind-marks`, { marks: body });
          onClose();
        })}>Save marks</button>
      </div>
    </Modal>
  );
}
