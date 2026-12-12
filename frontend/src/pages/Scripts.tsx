import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { del, get, patch, post } from "../api";
import { useAuth } from "../auth";
import { ErrorBanner, FlagList, Modal, StatusBadge, useAction, useLoad, usePoll } from "../components/ui";
import type { StudentRef, Submission, SubmissionDetail } from "../types";
import type { ExamTabProps } from "./ExamPage";

interface UploadResult { filename: string; ok: boolean; submission_id: string | null; student_roll: string | null; message: string }

export default function Scripts({ exam, reload }: ExamTabProps) {
  const { config } = useAuth();
  const nav = useNavigate();
  const [filter, setFilter] = useState("");
  const [query, setQuery] = useState("");
  const subsQ = useLoad(() => get<Submission[]>(`/exams/${exam.id}/submissions`), [exam.id]);
  const roster = useLoad(() => get<StudentRef[]>(`/exams/${exam.id}/students`), [exam.id]);
  const subs = subsQ.data ?? [];
  const active = subs.some((s) => s.status === "queued" || s.status === "processing");
  usePoll(() => { subsQ.reload(); }, active, 2500);
  const { busy, error, run } = useAction();
  const [uploadResults, setUploadResults] = useState<UploadResult[] | null>(null);
  const [over, setOver] = useState(false);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [detail, setDetail] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  const refresh = async () => { await Promise.all([subsQ.reload(), reload()]); };

  const upload = (files: FileList | File[]) => run(async () => {
    const list = Array.from(files);
    if (!list.length) return;
    const fd = new FormData();
    list.forEach((f) => fd.append("files", f));
    const r = await post<{ results: UploadResult[] }>(`/exams/${exam.id}/submissions`, fd);
    setUploadResults(r.results);
    await refresh();
  });

  const shown = useMemo(() => subs.filter((s) => {
    if (filter && s.status !== filter && !(filter === "attention" && (s.status === "needs_attention" || s.status === "failed")) && !(filter === "unlinked" && !s.student)) return false;
    if (filter === "unlinked" && s.student) return false;
    if (query) {
      const q = query.toLowerCase();
      return s.original_filename.toLowerCase().includes(q) || s.anon_code.toLowerCase().includes(q) || !!s.student && (s.student.roll_number.toLowerCase().includes(q) || s.student.name.toLowerCase().includes(q));
    }
    return true;
  }), [subs, filter, query]);

  const notStarted = subs.filter((s) => s.status === "uploaded").length;
  const reviewable = shown.filter((s) => selected.has(s.id) && (s.status === "evaluated" || s.status === "needs_review"));
  const linked = new Map(subs.filter((s) => s.student).map((s) => [s.student!.id, s.anon_code]));

  return (
    <div className="stack">
      <ErrorBanner error={error || subsQ.error} />
      {msg ? <div className="banner ok">{msg}</div> : null}
      <div className="grid cols-2">
        <div className="card">
          <h2>Upload answer scripts</h2>
          <div className={`dropzone ${over ? "over" : ""}`}
            onDragOver={(e) => { e.preventDefault(); setOver(true); }}
            onDragLeave={() => setOver(false)}
            onDrop={(e) => { e.preventDefault(); setOver(false); upload(e.dataTransfer.files); }}>
            <p>Drop PDF files or a ZIP of PDFs here</p>
            <label className="btn primary">
              Choose files…
              <input type="file" multiple accept="application/pdf,.pdf,.zip,application/zip" hidden onChange={(e) => { const f = e.target.files; if (f) upload(f); e.target.value = ""; }} />
            </label>
            <p className="small faint" style={{ marginTop: 8 }}>Up to {config?.max_upload_mb ?? 60} MB per file. Name files by roll number (e.g. <code>22CS001.pdf</code>) to link them to students automatically.</p>
          </div>
          {busy ? <p className="small muted">Working…</p> : null}
        </div>
        <div className="card">
          <h2>Evaluate</h2>
          {!exam.validation.ready ? <div className="banner error small">Complete the questions and rubric before evaluating.</div> : null}
          {config?.demo_mode ? <div className="banner demo small">Demo mode: results will be keyword heuristics, not AI evaluations.</div> : null}
          <p className="small muted">{notStarted} script(s) not yet processed. Each script is checked (readability, rotation, blank pages), answers are matched to questions, then each question is evaluated against its rubric.</p>
          <p className="small muted">Tip: evaluate a small calibration sample first and compare with your own marks on the Calibration tab.</p>
          <div className="row wrap">
            <button className="primary" disabled={busy || !exam.validation.ready || notStarted === 0} onClick={() => run(async () => {
              const r = await post<{ queued: number; skipped: number }>(`/exams/${exam.id}/evaluate`, {});
              setMsg(`Queued ${r.queued} script(s) for evaluation.`);
              await refresh();
            })}>Evaluate {notStarted} new script(s)</button>
            <button disabled={busy} onClick={() => run(async () => {
              await patch(`/exams/${exam.id}/processing`, { paused: !exam.processing_paused });
              await refresh();
            })}>{exam.processing_paused ? "Resume processing" : "Pause processing"}</button>
          </div>
        </div>
      </div>

      {uploadResults ? (
        <Modal title="Upload results" onClose={() => setUploadResults(null)}>
          <table className="data">
            <tbody>
              {uploadResults.map((r, i) => (
                <tr key={i}>
                  <td>{r.ok ? <span style={{ color: "#1a8c45" }}>✓</span> : <span style={{ color: "#c2372b" }}>✕</span>}</td>
                  <td className="small">{r.filename}</td>
                  <td className="small">{r.ok ? (r.student_roll ? `Linked to ${r.student_roll}` : <span className="warn-text">No student match: link manually</span>) : <span className="error-text">{r.message}</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Modal>
      ) : null}

      <div className="card">
        <div className="section-title">
          <h2>Scripts</h2>
          <select value={filter} onChange={(e) => setFilter(e.target.value)}>
            <option value="">All ({subs.length})</option>
            <option value="uploaded">Not started</option>
            <option value="attention">Needs attention / failed</option>
            <option value="needs_review">Flagged for review</option>
            <option value="evaluated">Evaluated</option>
            <option value="approved">Approved</option>
            <option value="published">Published</option>
            <option value="unlinked">No student linked</option>
          </select>
          <input placeholder="Search roll, name, code…" value={query} onChange={(e) => setQuery(e.target.value)} />
          <div className="spacer" />
          {selected.size ? (
            <>
              <span className="small muted">{selected.size} selected</span>
              <button className="small" disabled={busy || !exam.validation.ready} onClick={() => run(async () => {
                const r = await post<{ queued: number; skipped: number }>(`/exams/${exam.id}/evaluate`, { submission_ids: [...selected], calibration: true });
                setMsg(`Queued ${r.queued} calibration script(s)${r.skipped ? `; ${r.skipped} skipped (already processed)` : ""}.`);
                setSelected(new Set());
                await refresh();
              })}>Evaluate as calibration sample</button>
              <button className="small" disabled={busy || reviewable.length === 0} onClick={() => window.confirm(`Approve ${reviewable.length} script(s) without opening them? Flagged scripts should be reviewed individually.`) && run(async () => {
                const r = await post<{ approved: number; errors: { anon_code: string; error: string }[] }>(`/exams/${exam.id}/approve`, { submission_ids: reviewable.map((s) => s.id) });
                setMsg(`Approved ${r.approved}.` + r.errors.map((e) => ` ${e.anon_code}: ${e.error}`).join(""));
                setSelected(new Set());
                await refresh();
              })}>Approve selected ({reviewable.length})</button>
            </>
          ) : null}
        </div>
        <table className="data">
          <thead>
            <tr>
              <th style={{ width: 28 }}><input type="checkbox" checked={shown.length > 0 && shown.every((s) => selected.has(s.id))} onChange={(e) => setSelected(e.target.checked ? new Set(shown.map((s) => s.id)) : new Set())} /></th>
              <th>Code</th><th>File</th><th>Student</th><th>Pages</th><th>Status</th><th>Issues</th><th className="right">Total</th><th />
            </tr>
          </thead>
          <tbody>
            {shown.map((s) => (
              <tr key={s.id}>
                <td><input type="checkbox" checked={selected.has(s.id)} onChange={(e) => { const n = new Set(selected); if (e.target.checked) n.add(s.id); else n.delete(s.id); setSelected(n); }} /></td>
                <td className="mono">{s.anon_code}{s.is_calibration ? <div><span className="badge outline">calibration</span></div> : null}</td>
                <td className="small" style={{ maxWidth: 180, overflowWrap: "anywhere" }}>{s.original_filename}</td>
                <td>
                  <StudentLink sub={s} roster={roster.data ?? []} linked={linked} onChanged={refresh} />
                </td>
                <td className="num">{s.page_count || "–"}</td>
                <td><StatusBadge status={s.status} />{s.stale ? <div><span className="badge red">rubric changed</span></div> : null}</td>
                <td style={{ maxWidth: 260 }}>
                  {s.error ? <div className="flag blocking">{s.error}</div> : null}
                  <FlagList flags={s.flags.filter((f) => f.severity !== "info")} limit={2} />
                </td>
                <td className="right num">{s.total_final ?? "–"}</td>
                <td className="right nowrap">
                  <button className="small" onClick={() => setDetail(s.id)}>Details</button>{" "}
                  {["evaluated", "needs_review", "approved", "published"].includes(s.status) ? <button className="small primary" onClick={() => nav(`/review/${s.id}`)}>Review</button> : null}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {shown.length === 0 ? <div className="empty">{subs.length ? "No scripts match." : "No scripts uploaded yet."}</div> : null}
      </div>
      {detail ? <ScriptDetail sid={detail} onClose={() => setDetail(null)} onChanged={refresh} /> : null}
    </div>
  );
}

function StudentLink({ sub, roster, linked, onChanged }: { sub: Submission; roster: StudentRef[]; linked: Map<string, string>; onChanged: () => Promise<void> }) {
  const { busy, error, run } = useAction();
  const locked = sub.status === "published";
  return (
    <div>
      <select disabled={busy || locked} value={sub.student?.id ?? ""} style={{ maxWidth: 210 }}
        onChange={(e) => run(async () => {
          await patch(`/submissions/${sub.id}`, e.target.value ? { student_id: e.target.value } : { unlink_student: true });
          await onChanged();
        })}>
        <option value="">— not linked —</option>
        {roster.map((r) => (
          <option key={r.id} value={r.id} disabled={linked.has(r.id) && linked.get(r.id) !== sub.anon_code}>
            {r.roll_number} · {r.name}{linked.has(r.id) && linked.get(r.id) !== sub.anon_code ? " (has a script)" : ""}
          </option>
        ))}
      </select>
      {error ? <div className="error-text">{String((error as Error).message)}</div> : null}
    </div>
  );
}

function ScriptDetail({ sid, onClose, onChanged }: { sid: string; onClose: () => void; onChanged: () => Promise<void> }) {
  const { data, error, reload } = useLoad(() => get<SubmissionDetail>(`/submissions/${sid}`), [sid]);
  const { busy, error: actErr, run } = useAction();
  const nav = useNavigate();
  const act = (fn: () => Promise<unknown>) => run(async () => { await fn(); await Promise.all([reload(), onChanged()]); });
  return (
    <Modal title={data ? `Script ${data.anon_code}` : "Script"} onClose={onClose}>
      <ErrorBanner error={error || actErr} />
      {data ? (
        <div className="stack">
          <div className="row wrap small">
            <StatusBadge status={data.status} />
            <span className="muted">{data.original_filename}</span>
            <span className="muted">{data.page_count} page(s)</span>
            <a href={`/api/submissions/${sid}/original.pdf`} target="_blank" rel="noreferrer">Original PDF</a>
          </div>
          {data.error ? <div className="flag blocking">{data.error}</div> : null}
          <FlagList flags={data.flags} />
          <h3>Pages</h3>
          <table className="data">
            <thead><tr><th>#</th><th>Text from</th><th>Notes</th><th>Use</th></tr></thead>
            <tbody>
              {data.pages.map((p) => (
                <tr key={p.index}>
                  <td>{p.index + 1}</td>
                  <td className="small">{({ text_layer: "PDF text", ocr_model: "OCR (AI model)", ocr_tesseract: "OCR (Tesseract)", none: "not read" } as Record<string, string>)[p.text_source] ?? p.text_source}</td>
                  <td className="small muted">{[p.is_blank ? "blank" : "", p.rotation_correction ? `rotated ${p.rotation_correction}°` : ""].filter(Boolean).join(", ") || "–"}</td>
                  <td><label className="row small"><input type="checkbox" checked={!p.excluded} onChange={(e) => act(() => patch(`/submissions/${sid}/pages/${p.index}`, { excluded: !e.target.checked }))} /> include</label></td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="small muted">After excluding pages or fixing problems, re-run processing so the change takes effect.</p>
          <div className="row wrap">
            {data.status === "needs_attention" ? <button disabled={busy} onClick={() => act(() => post(`/submissions/${sid}/acknowledge`))}>Continue with readable content</button> : null}
            {!["approved", "published", "processing", "queued"].includes(data.status) ? (
              <>
                <button disabled={busy} onClick={() => act(() => post(`/submissions/${sid}/reprocess`, { stage: "preprocess" }))}>Re-run from the start</button>
                <button disabled={busy} onClick={() => act(() => post(`/submissions/${sid}/reprocess`, { stage: "evaluate" }))}>Re-evaluate</button>
                <button disabled={busy} onClick={() => window.confirm("Mark every question for manual grading? No AI suggestions will be used for this script.") && act(async () => { await post(`/submissions/${sid}/manual-grading`); nav(`/review/${sid}`); })}>Grade manually</button>
              </>
            ) : null}
            <label className="row small"><input type="checkbox" checked={data.is_calibration} onChange={(e) => act(() => patch(`/submissions/${sid}`, { is_calibration: e.target.checked }))} /> calibration script</label>
            <div className="spacer" />
            {data.status !== "published" ? <button className="danger" disabled={busy} onClick={() => window.confirm("Delete this script and its evaluations?") && run(async () => { await del(`/submissions/${sid}`); await onChanged(); onClose(); })}>Delete</button> : null}
          </div>
          <h3>Recent jobs</h3>
          {data.jobs.length === 0 ? <p className="muted small">No processing yet.</p> : null}
          {data.jobs.map((j) => (
            <div key={j.id} className="row small" style={{ padding: "2px 0" }}>
              <span className="mono" style={{ width: 80 }}>{j.stage}</span>
              <span className={`badge ${j.status === "failed" ? "red" : j.status === "succeeded" ? "green" : "blue"}`}>{j.status}</span>
              <span className="muted">attempt {j.attempts}/{j.max_attempts}</span>
              {j.last_error ? <span className="error-text">{j.last_error}</span> : null}
            </div>
          ))}
        </div>
      ) : <div className="empty">Loading…</div>}
    </Modal>
  );
}
