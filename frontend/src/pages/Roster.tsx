import { useState } from "react";
import { del, get, post } from "../api";
import { Btn, ErrorBanner, FileButton, Notice, Tag, TextField, useAction, useLoad } from "../components/ui";
import type { StudentRef } from "../types";
import type { ExamTabProps } from "./ExamPage";

export default function Roster({ exam, reload }: ExamTabProps) {
  const { data, error, reload: reloadList } = useLoad(() => get<StudentRef[]>(`/exams/${exam.id}/students`), [exam.id]);
  const { busy, error: actErr, run } = useAction();
  const [importMsg, setImportMsg] = useState<{ enrolled: number; accounts_created: number; errors: string[] } | null>(null);
  const [f, setF] = useState({ roll_number: "", name: "", email: "", password: "" });
  const refresh = async () => { await Promise.all([reloadList(), reload()]); };
  if (!data) return error ? <ErrorBanner error={error} /> : <p className="loading-line" role="status">Loading students…</p>;
  return (
    <div className="stack">
      <ErrorBanner error={error || actErr} />
      <div className="split">
        <div className="card flush">
          <div className="card-head"><h2>Enrolled students</h2><span className="aside">{data?.length ?? 0}</span></div>
          <table className="data">
            <thead><tr><th>Roll number</th><th>Name</th><th>Email</th><th>Portal account</th><th /></tr></thead>
            <tbody>
              {data?.map((s) => (
                <tr key={s.id}>
                  <td className="mono">{s.roll_number}</td>
                  <td>{s.name}</td>
                  <td className="muted">{s.email ?? "–"}</td>
                  <td>{s.has_account ? <Tag label="Has account" tone="success" /> : <span className="meta">None</span>}</td>
                  <td className="right"><Btn size="sm" variant="ghost" disabled={busy} onClick={() => window.confirm(`Remove ${s.name} from this examination?`) && run(async () => { await del(`/exams/${exam.id}/students/${s.id}`); await refresh(); })}>Remove</Btn></td>
                </tr>
              ))}
            </tbody>
          </table>
          {data && data.length === 0 ? <div className="empty">No students yet. Import a roster or add them one at a time.</div> : null}
        </div>
        <div className="stack">
          <div className="card">
            <div className="card-head"><h2>Import a roster</h2></div>
            <div className="stack">
              <p className="muted">A CSV with a header row of <code>roll_number,name</code>, and optionally <code>email,program,password</code>. A student account is created when an email and an initial password are given. Scripts are matched to students by the roll number in the file name.</p>
              <div><FileButton label="Choose CSV file" accept=".csv,text/csv" onFiles={([file]) => run(async () => {
                const fd = new FormData();
                fd.append("file", file);
                setImportMsg(await post(`/exams/${exam.id}/students/import`, fd));
                await refresh();
              })} /></div>
              {importMsg ? (
                <Notice tone={importMsg.errors.length ? "warning" : "success"}>
                  Enrolled {importMsg.enrolled} student(s), created {importMsg.accounts_created} account(s).
                  {importMsg.errors.map((e) => <div key={e}>{e}</div>)}
                </Notice>
              ) : null}
            </div>
          </div>
          <div className="card">
            <div className="card-head"><h2>Add one student</h2></div>
            <form className="stack" onSubmit={(e) => {
              e.preventDefault();
              run(async () => {
                await post(`/exams/${exam.id}/students`, { ...f, email: f.email || null, password: f.password || null });
                setF({ roll_number: "", name: "", email: "", password: "" });
                await refresh();
              });
            }}>
              <div className="grid cols-2">
                <TextField label="Roll number" value={f.roll_number} onChange={(v) => setF({ ...f, roll_number: v })} required />
                <TextField label="Name" value={f.name} onChange={(v) => setF({ ...f, name: v })} required />
                <TextField label="Email" description="Optional" type="email" value={f.email} onChange={(v) => setF({ ...f, email: v })} />
                <TextField label="Initial password" description="Optional, 8 characters or more" type="password" autoComplete="new-password" value={f.password} onChange={(v) => setF({ ...f, password: v })} />
              </div>
              <div className="row"><div className="spacer" /><Btn variant="primary" type="submit" disabled={busy || !f.roll_number.trim() || !f.name.trim()}>Add student</Btn></div>
            </form>
          </div>
        </div>
      </div>
    </div>
  );
}
