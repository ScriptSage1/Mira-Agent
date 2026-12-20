import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Riffle } from "@lucasmarkes/hairline/react";
import { del, get, patch, post } from "../api";
import { useAuth } from "../auth";
import { Btn, Check, Choice, ErrorBanner, FileButton, FlagList, Icon, Modal, Notice, StatusBadge, Tag, TextField, useAction, useLoad, usePoll } from "../components/ui";
import type { StudentRef, Submission, SubmissionDetail } from "../types";
import type { ExamTabProps } from "./ExamPage";

interface UploadResult { flags?: { code: string; message: string }[]; filename: string; ok: boolean; submission_id: string | null; student_roll: string | null; message: string }

const FILTERS = [
  { value: "", label: "All scripts" },
  { value: "uploaded", label: "Not started" },
  { value: "attention", label: "Needs attention or failed" },
  { value: "needs_review", label: "Flagged for review" },
  { value: "evaluated", label: "Ready to review" },
  { value: "approved", label: "Approved" },
  { value: "published", label: "Published" },
  { value: "unlinked", label: "No student linked" },
];

export default function Scripts({ exam, reload }: ExamTabProps) {
  const { config } = useAuth();
  const nav = useNavigate();
  const [filter, setFilter] = useState(() => new URLSearchParams(window.location.search).get("filter") === "attention" ? "attention" : "");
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
  if (!subsQ.data) return subsQ.error ? <ErrorBanner error={subsQ.error} /> : <p className="loading-line" role="status">Loading scripts…</p>;
  const allShown = shown.length > 0 && shown.every((s) => selected.has(s.id));

  return (
    <div className="stack">
      <ErrorBanner error={error || subsQ.error} />
      {msg ? <Notice tone="success">{msg}</Notice> : null}
      <div className="split">
        <div className="card">
          <div className="card-head"><h2>Upload answer scripts</h2></div>
          <div className={`dropzone ${over ? "over" : ""}`}
            onDragOver={(e) => { e.preventDefault(); setOver(true); }}
            onDragLeave={() => setOver(false)}
            onDrop={(e) => { e.preventDefault(); setOver(false); upload(e.dataTransfer.files); }}>
            <div className="figure-box" aria-hidden="true"><Riffle intensity={0.55} label="A tray of answer scripts" /></div>
            <div className="copy">
              <p>Drop PDF files or a ZIP of PDFs here</p>
              <FileButton primary label="Choose files" accept="application/pdf,.pdf,.zip,application/zip" multiple onFiles={upload} />
              <p className="meta">Up to {config?.max_upload_mb ?? 60} MB per file. Name each file by roll number (for example <code>22CS001.pdf</code>) to link it to its student.</p>
              {busy ? <p className="meta">Working…</p> : null}
            </div>
          </div>
        </div>
        <div className="card">
          <div className="card-head"><h2>Evaluate</h2></div>
          <div className="stack">
            {!exam.validation.ready ? <Notice tone="error">Complete the questions and rubric before evaluating.</Notice> : null}
            {config?.demo_mode ? <Notice tone="warning">Use PDFs with selectable text for the offline demo. Handwritten scans need a vision provider or OCR.</Notice> : null}
            <p><span className="num"><b>{notStarted}</b></span> script{notStarted === 1 ? "" : "s"} not yet processed.</p>
            <p className="muted">Each script is checked (readability, rotation, blank pages), answers are matched to questions, then each question is marked against its rubric. Try a small calibration sample first and compare it with your own marks.</p>
            <div className="row wrap">
              <Btn variant="primary" disabled={busy || !exam.validation.ready || notStarted === 0} onClick={() => run(async () => {
                const r = await post<{ queued: number; skipped: number }>(`/exams/${exam.id}/evaluate`, {});
                setMsg(`Queued ${r.queued} script${r.queued === 1 ? "" : "s"} for evaluation.`);
                await refresh();
              })}>{`Evaluate ${notStarted} new script${notStarted === 1 ? "" : "s"}`}</Btn>
              <Btn disabled={busy} onClick={() => run(async () => {
                await patch(`/exams/${exam.id}/processing`, { paused: !exam.processing_paused });
                await refresh();
              })}>{exam.processing_paused ? "Resume processing" : "Pause processing"}</Btn>
            </div>
          </div>
        </div>
      </div>

      {uploadResults ? (
        <Modal title="Upload results" onClose={() => setUploadResults(null)}>
          <table className="data">
            <tbody>
              {uploadResults.map((r, i) => (
                <tr key={i}>
                  <td style={{ width: 28 }}>{r.ok ? <Icon icon={"success" as never} size="sm" color="success" label="Uploaded" /> : <Icon icon={"error" as never} size="sm" color="error" label="Failed" />}</td>
                  <td className="small">{r.filename}</td>
                  <td className="small">{r.ok ? (r.student_roll ? `Linked to ${r.student_roll}` : <span className="warn-text">No student match: link it in the list</span>) : <span className="error-text">{r.message}</span>}{r.flags?.filter(f => f.code === "scan_preview").map(f => <p className="warn-text" key={f.code}>{f.message}</p>)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Modal>
      ) : null}

      <div className="card flush">
        <div className="card-head">
          <h2>Scripts</h2>
          <Choice label="Show" hideLabel value={filter} onChange={setFilter} size="sm" width={220}
            options={FILTERS.map((f) => ({ ...f, label: f.value ? f.label : `${f.label} (${subs.length})` }))} />
          <TextField label="Search scripts" hideLabel type="search" size="sm" placeholder="Search" value={query} onChange={setQuery} width={220} />
          <div className="spacer" />
          {selected.size ? (
            <>
              <span className="meta">{selected.size} selected</span>
              <Btn size="sm" disabled={busy || !exam.validation.ready} onClick={() => run(async () => {
                const r = await post<{ queued: number; skipped: number }>(`/exams/${exam.id}/evaluate`, { submission_ids: [...selected], calibration: true });
                setMsg(`Queued ${r.queued} calibration script(s)${r.skipped ? `; ${r.skipped} skipped (already processed)` : ""}.`);
                setSelected(new Set());
                await refresh();
              })}>Evaluate as calibration sample</Btn>
              <Btn size="sm" disabled={busy || reviewable.length === 0} onClick={() => window.confirm(`Approve ${reviewable.length} script(s) with completed reviews? Scripts with outstanding flags will be skipped.`) && run(async () => {
                const r = await post<{ approved: number; errors: { anon_code: string; error: string }[] }>(`/exams/${exam.id}/approve`, { submission_ids: reviewable.map((s) => s.id) });
                setMsg(`Approved ${r.approved}.` + r.errors.map((e) => ` ${e.anon_code}: ${e.error}`).join(""));
                setSelected(new Set());
                await refresh();
              })}>{`Approve selected (${reviewable.length})`}</Btn>
            </>
          ) : null}
        </div>
        <table className="data">
          <thead>
            <tr>
              <th style={{ width: 40 }}><Check label="Select all shown" hideLabel checked={allShown} onChange={(v) => setSelected(v ? new Set(shown.map((s) => s.id)) : new Set())} /></th>
              <th>Script</th><th>Student</th><th className="right">Pages</th><th>Status</th><th>Checks</th><th className="right">Total</th><th />
            </tr>
          </thead>
          <tbody>
            {shown.map((s) => (
              <tr key={s.id} className={selected.has(s.id) ? "selected" : undefined}>
                <td><Check label={`Select ${s.anon_code}`} hideLabel checked={selected.has(s.id)} onChange={(v) => { const n = new Set(selected); if (v) n.add(s.id); else n.delete(s.id); setSelected(n); }} /></td>
                <td>
                  <span className="mono">{s.anon_code}</span>
                  <span className="cell-sub" style={{ maxWidth: 180, overflowWrap: "anywhere" }}>{s.original_filename}</span>
                  {s.is_calibration ? <span className="cell-sub">Calibration sample</span> : null}
                </td>
                <td><StudentLink sub={s} roster={roster.data ?? []} linked={linked} onChanged={refresh} /></td>
                <td className="right num">{s.page_count || "–"}</td>
                <td><div className="stack tight" style={{ alignItems: "flex-start" }}><StatusBadge status={s.status} />{s.stale ? <Tag label="Rubric changed" tone="error" /> : null}</div></td>
                <td style={{ maxWidth: 260 }}>
                  {s.error ? <div className="flag blocking">{s.error}</div> : null}
                  <FlagList flags={s.flags} limit={2} />
                </td>
                <td className="right num">{s.total_final ?? "–"}</td>
                <td className="right">
                  <span className="actions">
                    <Btn size="sm" variant="ghost" onClick={() => setDetail(s.id)}>Details</Btn>
                    {["evaluated", "needs_review", "approved", "published"].includes(s.status) ? <Btn size="sm" onClick={() => nav(`/review/${s.id}`)}>Review</Btn> : null}
                  </span>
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
  const taken = (id: string) => linked.has(id) && linked.get(id) !== sub.anon_code;
  return (
    <div className="stack tight">
      <Choice label={`Student for ${sub.anon_code}`} hideLabel size="sm" width={220} disabled={busy || locked} value={sub.student?.id ?? ""}
        placeholder="Not linked"
        options={[{ value: "", label: "Not linked" }, ...roster.map((r) => ({ value: r.id, label: `${r.roll_number}, ${r.name}${taken(r.id) ? " (has a script)" : ""}`, disabled: taken(r.id) }))]}
        onChange={(v) => run(async () => {
          await patch(`/submissions/${sub.id}`, v ? { student_id: v } : { unlink_student: true });
          await onChanged();
        })} />
      {error ? <div className="error-text">{String((error as Error).message)}</div> : null}
    </div>
  );
}

const TEXT_SOURCE: Record<string, string> = { text_layer: "PDF text", ocr_model: "Read by the AI model", ocr_tesseract: "Read by Tesseract", none: "Not read" };

function ScriptDetail({ sid, onClose, onChanged }: { sid: string; onClose: () => void; onChanged: () => Promise<void> }) {
  const { data, error, reload } = useLoad(() => get<SubmissionDetail>(`/submissions/${sid}`), [sid]);
  const { busy, error: actErr, run } = useAction();
  const nav = useNavigate();
  const act = (fn: () => Promise<unknown>) => run(async () => { await fn(); await Promise.all([reload(), onChanged()]); });
  return (
    <Modal title={data ? `Script ${data.anon_code}` : "Script"} onClose={onClose} width={680}>
      <ErrorBanner error={error || actErr} />
      {data ? (
        <>
          <div className="row wrap">
            <StatusBadge status={data.status} />
            <span className="meta">{data.original_filename}</span>
            <span className="meta">{data.page_count} page{data.page_count === 1 ? "" : "s"}</span>
            <div className="spacer" />
            <a className="btn small" href={`/api/submissions/${sid}/original.pdf`} target="_blank" rel="noreferrer">Original PDF</a>
          </div>
          {data.error ? <div className="flag blocking">{data.error}</div> : null}
          {data.flags.some((f) => f.severity !== "info") ? <div className="stack tight"><FlagList flags={data.flags} detailed /></div> : null}
          <div className="stack tight">
            <h3>Pages</h3>
            <table className="data">
              <thead><tr><th className="right">Page</th><th>Text from</th><th>Notes</th><th>Use</th></tr></thead>
              <tbody>
                {data.pages.map((p) => (
                  <tr key={p.index}>
                    <td className="right num">{p.index + 1}</td>
                    <td className="small">{TEXT_SOURCE[p.text_source] ?? p.text_source}</td>
                    <td className="small muted">{[p.is_blank ? "Blank" : "", p.rotation_correction ? `Rotated ${p.rotation_correction}°` : ""].filter(Boolean).join(", ") || "–"}</td>
                    <td><Check label="Include" checked={!p.excluded} onChange={(v) => act(() => patch(`/submissions/${sid}/pages/${p.index}`, { excluded: !v }))} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="meta">After excluding pages or fixing problems, run the script again so the change takes effect.</p>
          </div>
          <div className="row wrap">
            {data.status === "needs_attention" ? <Btn disabled={busy} onClick={() => act(() => post(`/submissions/${sid}/acknowledge`))}>Continue with readable content</Btn> : null}
            {!["approved", "published", "processing", "queued"].includes(data.status) ? (
              <>
                <Btn disabled={busy} onClick={() => act(() => post(`/submissions/${sid}/reprocess`, { stage: "preprocess" }))}>Re-run from the start</Btn>
                <Btn disabled={busy} onClick={() => act(() => post(`/submissions/${sid}/reprocess`, { stage: "evaluate" }))}>Re-evaluate</Btn>
                <Btn disabled={busy} onClick={() => window.confirm("Mark every question for manual grading? No AI suggestions will be used for this script.") && act(async () => { await post(`/submissions/${sid}/manual-grading`); nav(`/review/${sid}`); })}>Grade manually</Btn>
              </>
            ) : null}
          </div>
          <div className="row">
            <Check label="Calibration sample" checked={data.is_calibration} onChange={(v) => act(() => patch(`/submissions/${sid}`, { is_calibration: v }))} />
            <div className="spacer" />
            {data.status !== "published" ? <Btn variant="danger" disabled={busy} onClick={() => window.confirm("Delete this script and its evaluations?") && run(async () => { await del(`/submissions/${sid}`); await onChanged(); onClose(); })}>Delete script</Btn> : null}
          </div>
          <div className="stack tight">
            <h3>Recent jobs</h3>
            {data.jobs.length === 0 ? <p className="meta">No processing yet.</p> : (
              <table className="data">
                <tbody>
                  {data.jobs.map((j) => (
                    <tr key={j.id}>
                      <td className="small">{j.stage}</td>
                      <td><Tag label={j.status.charAt(0).toUpperCase() + j.status.slice(1)} tone={j.status === "failed" ? "error" : j.status === "succeeded" ? "success" : "neutral"} /></td>
                      <td className="small muted num">Attempt {j.attempts} of {j.max_attempts}</td>
                      <td className="error-text">{j.last_error}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </>
      ) : <div className="empty">Loading…</div>}
    </Modal>
  );
}
