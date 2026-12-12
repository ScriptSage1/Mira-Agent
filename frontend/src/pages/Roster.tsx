import { useState } from "react";
import { del, get, post } from "../api";
import { ErrorBanner, useAction, useLoad } from "../components/ui";
import type { StudentRef } from "../types";
import type { ExamTabProps } from "./ExamPage";

export default function Roster({ exam, reload }: ExamTabProps) {
  const { data, error, reload: reloadList } = useLoad(() => get<StudentRef[]>(`/exams/${exam.id}/students`), [exam.id]);
  const { busy, error: actErr, run } = useAction();
  const [importMsg, setImportMsg] = useState<{ enrolled: number; accounts_created: number; errors: string[] } | null>(null);
  const [f, setF] = useState({ roll_number: "", name: "", email: "", password: "" });
  const refresh = async () => { await Promise.all([reloadList(), reload()]); };
  return (
    <div className="stack">
      <ErrorBanner error={error || actErr} />
      <div className="grid cols-2">
        <div className="card">
          <h2>Import a CSV roster</h2>
          <p className="small muted">Header row with <code>roll_number,name</code> and optionally <code>email,program,password</code>. A student account is created when an email and an initial password are given. Scripts are matched to students by the roll number in the file name.</p>
          <label className="btn">
            Choose CSV file…
            <input type="file" accept=".csv,text/csv" hidden onChange={(e) => {
              const file = e.target.files?.[0];
              e.target.value = "";
              if (!file) return;
              run(async () => {
                const fd = new FormData();
                fd.append("file", file);
                setImportMsg(await post(`/exams/${exam.id}/students/import`, fd));
                await refresh();
              });
            }} />
          </label>
          {importMsg ? (
            <div className="banner ok small" style={{ marginTop: 10 }}>
              Enrolled {importMsg.enrolled} student(s), created {importMsg.accounts_created} account(s).
              {importMsg.errors.map((e) => <div key={e} className="error-text">{e}</div>)}
            </div>
          ) : null}
        </div>
        <div className="card">
          <h2>Add one student</h2>
          <form className="stack" onSubmit={(e) => {
            e.preventDefault();
            run(async () => {
              await post(`/exams/${exam.id}/students`, { ...f, email: f.email || null, password: f.password || null });
              setF({ roll_number: "", name: "", email: "", password: "" });
              await refresh();
            });
          }}>
            <div className="grid cols-2">
              <label className="field">Roll number<input value={f.roll_number} onChange={(e) => setF({ ...f, roll_number: e.target.value })} required /></label>
              <label className="field">Name<input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} required /></label>
              <label className="field">Email (optional)<input type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></label>
              <label className="field">Initial password (optional)<input type="password" autoComplete="new-password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} minLength={8} /></label>
            </div>
            <div className="row"><div className="spacer" /><button className="primary" disabled={busy}>Add</button></div>
          </form>
        </div>
      </div>
      <div className="card">
        <h2>Enrolled students ({data?.length ?? 0})</h2>
        <table className="data">
          <thead><tr><th>Roll number</th><th>Name</th><th>Email</th><th>Portal account</th><th /></tr></thead>
          <tbody>
            {data?.map((s) => (
              <tr key={s.id}>
                <td className="mono">{s.roll_number}</td>
                <td>{s.name}</td>
                <td className="muted">{s.email ?? "–"}</td>
                <td>{s.has_account ? <span className="badge green">Yes</span> : <span className="badge gray">No</span>}</td>
                <td className="right"><button className="small ghost" disabled={busy} onClick={() => window.confirm(`Remove ${s.name} from this examination?`) && run(async () => { await del(`/exams/${exam.id}/students/${s.id}`); await refresh(); })}>Remove</button></td>
              </tr>
            ))}
          </tbody>
        </table>
        {data && data.length === 0 ? <div className="empty">No students yet.</div> : null}
      </div>
    </div>
  );
}
