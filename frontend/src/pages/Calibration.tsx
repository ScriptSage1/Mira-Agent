import { useState } from "react";
import { Link } from "react-router-dom";
import { get, put } from "../api";
import { Btn, ErrorBanner, Modal, Notice, StatusBadge, TextField, fmt, useAction, useLoad } from "../components/ui";
import type { Submission } from "../types";
import type { ExamTabProps } from "./ExamPage";

interface Stats { n: number; mean_ai?: number; mean_teacher?: number; bias?: number; mae?: number; exact_agreement?: number }
interface CritRow extends Stats { criterion_id: string; question: string; key: string; title: string; max_marks: number; summary: string; override_rate?: number }
interface Report {
  timing: { scripts: number; mean_seconds: number | null; reported_usd: number | null; priced: number };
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
  if (!r) return rep.error ? <ErrorBanner error={rep.error} /> : <p className="loading-line" role="status">Loading comparisons…</p>;
  const compared = r.review.criteria.reduce((n, row) => n + row.n, 0);
  const changes = r.review.criteria.reduce((n, row) => n + row.n * (row.override_rate ?? 0), 0);
  return (
    <div className="stack">
      <dl className="desk-metrics">
        <section><dt>Blind agreement</dt><dd>{r.blind.overall.n ? fmt((r.blind.overall.exact_agreement ?? 0) * 100, 1) + "%" : "—"}</dd></section>
        <section><dt>Marks changed in review</dt><dd>{compared ? fmt(changes / compared * 100, 1) + "%" : "—"}</dd></section>
        <section><dt>Worker time / script</dt><dd>{r.timing.mean_seconds === null ? "—" : r.timing.mean_seconds.toFixed(1) + " s"}</dd></section>
        <section><dt>Reported grading cost / script</dt><dd>{r.timing.reported_usd === null ? "N/A" : "$" + r.timing.reported_usd.toFixed(4)}</dd></section>
      </dl>
      <p className="muted">Time sums successful jobs across {r.timing.scripts} scripts, including reruns. Cost covers only current question responses with reported prices ({r.timing.priced} scripts). It excludes OCR, retries and other calls.</p>
      <ErrorBanner error={rep.error} />
      <div className="split">
        <div className="card flush">
          <div className="card-head"><h2>Calibration scripts</h2></div>
          {r && r.calibration_scripts.length === 0 ? <div className="empty">No calibration scripts yet.</div> : (
            <table className="data">
              <tbody>
                {r?.calibration_scripts.map((s) => (
                  <tr key={s.id}>
                    <td className="mono">{s.anon_code}</td>
                    <td><StatusBadge status={s.status} /></td>
                    <td className="meta">{s.blind_marks_entered ? `${s.blind_marks_entered} blind mark(s) entered` : "No blind marks yet"}</td>
                    <td className="right"><span className="actions"><Btn size="sm" variant="primary" onClick={() => setMarking(s.id)}>Enter my marks</Btn><Btn size="sm" href={`/review/${s.id}`}>Open review</Btn></span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
        <div className="card">
          <div className="card-head"><h2>How calibration works</h2></div>
          <ol className="steps">
            <li><span className="mark">1</span><span className="label">On the Scripts tab, select a few representative scripts and choose Evaluate as calibration sample.</span></li>
            <li><span className="mark">2</span><span className="label">Enter your own marks for those scripts here without looking at the proposed marks.</span></li>
            <li><span className="mark">3</span><span className="label">Compare per criterion. Tighten the rubric wording where the two disagree, then evaluate the rest.</span></li>
          </ol>
          {r?.includes_demo_evaluations ? <Notice tone="warning">Some of these evaluations come from demo mode (keyword heuristic). Agreement figures for them say nothing about a real AI model.</Notice> : null}
        </div>
      </div>
      {r ? (
        <>
          <ReportTable title="Suggestions against your blind marks" overall={r.blind.overall} rows={r.blind.criteria} note={r.note} />
          {r.blind.largest_disagreements.length ? (
            <div className="card flush">
              <div className="card-head"><h2>Largest disagreements</h2></div>
              <table className="data">
                <thead><tr><th>Script</th><th>Criterion</th><th className="right">Suggested</th><th className="right">You</th><th>Reason</th></tr></thead>
                <tbody>
                  {r.blind.largest_disagreements.map((d, i) => (
                    <tr key={i}>
                      <td className="mono top"><Link to={`/review/${d.submission_id}`}>{d.anon_code}</Link></td>
                      <td className="top">Q{d.question}, {d.criterion}</td>
                      <td className="right num top">{d.ai}</td>
                      <td className="right num top">{d.teacher}</td>
                      <td className="small muted top">{d.ai_reason}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
          <ReportTable title="Suggestions against final marks after your review (all reviewed scripts)" overall={r.review.overall} rows={r.review.criteria} withOverride />
        </>
      ) : null}
      {marking ? <BlindMarking sid={marking} onClose={() => { setMarking(null); rep.reload(); }} /> : null}
    </div>
  );
}

function ReportTable({ title, overall, rows, note, withOverride }: { title: string; overall: Stats; rows: CritRow[]; note?: string; withOverride?: boolean }) {
  return (
    <div className="card flush">
      <div className="card-head"><h2>{title}</h2></div>
      {overall.n === 0 ? <div className="empty">No data yet.</div> : (
        <>
          <div className="summary" style={{ gridTemplateColumns: "repeat(4, minmax(0, 1fr))", borderBottom: "1px solid var(--color-border)" }}>
            <div><span className="v">{overall.n}</span><span className="l">Criterion marks compared</span></div>
            <div><span className="v">{fmt(overall.bias)}</span><span className="l">Mean difference, suggested minus yours</span></div>
            <div><span className="v">{fmt(overall.mae)}</span><span className="l">Mean absolute difference</span></div>
            <div className="key"><span className="v">{fmt((overall.exact_agreement ?? 0) * 100, 0)}%</span><span className="l">Exact agreement</span></div>
          </div>
          <table className="data">
            <thead><tr><th>Criterion</th><th className="right">n</th><th className="right">Suggested mean</th><th className="right">Your mean</th><th className="right">Abs. difference</th><th className="right">Agree</th>{withOverride ? <th className="right">Changed</th> : null}<th>Reading</th></tr></thead>
            <tbody>
              {rows.map((c) => (
                <tr key={c.criterion_id}>
                  <td className="top">Q{c.question}, {c.key}<span className="cell-sub">{c.title}</span></td>
                  <td className="right num top">{c.n}</td>
                  <td className="right num top">{fmt(c.mean_ai)}</td>
                  <td className="right num top">{fmt(c.mean_teacher)}</td>
                  <td className="right num top">{fmt(c.mae)}</td>
                  <td className="right num top">{fmt((c.exact_agreement ?? 0) * 100, 0)}%</td>
                  {withOverride ? <td className="right num top">{fmt((c.override_rate ?? 0) * 100, 0)}%</td> : null}
                  <td className="small top">{c.summary}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
      {note ? <p className="meta" style={{ padding: "var(--spacing-3) var(--spacing-5) var(--spacing-4)" }}>{note}</p> : null}
    </div>
  );
}

interface BlindData {
  submission: Submission;
  questions: { question_id: string; number: string; text: string; max_marks: number; criteria: { id: string; key: string; title: string; max_marks: number; description: string }[] }[];
  marks: Record<string, number>;
}

function BlindMarking({ sid, onClose }: { sid: string; onClose: () => void }) {
  const { data, error } = useLoad(() => get<BlindData>(`/submissions/${sid}/blind-marks`), [sid]);
  const [marks, setMarks] = useState<Record<string, string>>({});
  const { busy, error: e2, run } = useAction();
  const val = (id: string) => marks[id] ?? (data?.marks[id] !== undefined ? String(data.marks[id]) : "");
  return (
    <Modal title={data ? `Blind marks for ${data.submission.anon_code}` : "Blind marks"} onClose={onClose} width={640}>
      <ErrorBanner error={error || e2} />
      <p className="muted">Read the script (<a href={`/api/submissions/${sid}/original.pdf`} target="_blank" rel="noreferrer">open the original PDF</a>) and mark each criterion. Suggested marks are hidden here on purpose.</p>
      <div>
        {data?.questions.map((q) => (
          <div key={q.question_id} className="crit">
            <div className="row"><h3>Question {q.number}</h3><span className="meta">{q.max_marks} marks</span></div>
            {q.criteria.map((c) => (
              <div key={c.id} className="row">
                <span className="crit-key">{c.key}</span>
                <span style={{ flex: 1 }} title={c.description}>{c.title}</span>
                <TextField label={`Marks for ${c.key}`} hideLabel numeric size="sm" width={72} value={val(c.id)} onChange={(v) => setMarks({ ...marks, [c.id]: v })} />
                <span className="meta num" style={{ minWidth: 36 }}>of {c.max_marks}</span>
              </div>
            ))}
          </div>
        ))}
      </div>
      <div className="row">
        <div className="spacer" />
        <Btn onClick={onClose}>Close</Btn>
        <Btn variant="primary" disabled={busy} onClick={() => run(async () => {
          const body: Record<string, number> = {};
          for (const [k, v] of Object.entries(marks)) if (v !== "") body[k] = Number(v);
          await put(`/submissions/${sid}/blind-marks`, { marks: body });
          onClose();
        })}>Save marks</Btn>
      </div>
    </Modal>
  );
}
