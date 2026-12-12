import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { errorText } from "../api";
import type { Flag, SubmissionStatus } from "../types";

export function fmt(n: number | null | undefined, digits = 2): string {
  if (n === null || n === undefined || Number.isNaN(n)) return "–";
  return Number(n.toFixed(digits)).toString();
}

export function fmtDate(s: string | null | undefined): string {
  if (!s) return "–";
  const d = new Date(s);
  return d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

const STATUS: Record<SubmissionStatus, [string, string]> = {
  uploaded: ["Uploaded", "gray"],
  queued: ["Queued", "blue"],
  processing: ["Processing", "blue"],
  needs_attention: ["Needs attention", "red"],
  evaluated: ["Evaluated", "green"],
  needs_review: ["Needs review", "amber"],
  approved: ["Approved", "slate"],
  published: ["Published", "green"],
  failed: ["Failed", "red"],
};

export function StatusBadge({ status }: { status: SubmissionStatus }) {
  const [label, color] = STATUS[status] ?? [status, "gray"];
  return <span className={`badge ${color}`}>{label}</span>;
}

const CRIT: Record<string, [string, string]> = {
  satisfied: ["Satisfied", "green"],
  partial: ["Partial", "amber"],
  not_satisfied: ["Not satisfied", "gray"],
  cannot_determine: ["Cannot determine", "slate"],
};

export function CriterionBadge({ status }: { status: string }) {
  const [label, color] = CRIT[status] ?? [status, "gray"];
  return <span className={`badge ${color}`}>{label}</span>;
}

export function FlagList({ flags, limit }: { flags: Flag[]; limit?: number }) {
  const shown = limit ? flags.slice(0, limit) : flags;
  return (
    <>
      {shown.map((f, i) => (
        <div key={i} className={`flag ${f.severity}`}>
          {f.message}
        </div>
      ))}
      {limit && flags.length > limit ? <div className="faint small">+{flags.length - limit} more</div> : null}
    </>
  );
}

export function ErrorBanner({ error }: { error: unknown }) {
  if (!error) return null;
  return <div className="banner error">{errorText(error)}</div>;
}

export function Modal({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  return (
    <div className="modal-back" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal" role="dialog" aria-label={title}>
        <div className="row" style={{ marginBottom: 12 }}>
          <h2 style={{ margin: 0 }}>{title}</h2>
          <div className="spacer" />
          <button className="ghost" onClick={onClose} aria-label="Close">
            ✕
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}

/** Load data with a reload function; keeps the previous data while reloading. */
export function useLoad<T>(loader: () => Promise<T>, deps: unknown[]) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(true);
  const loaderRef = useRef(loader);
  loaderRef.current = loader;
  const reload = useCallback(async () => {
    setLoading(true);
    try {
      setData(await loaderRef.current());
      setError(null);
    } catch (e) {
      setError(e);
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => {
    reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  return { data, setData, error, loading, reload };
}

/** Poll a callback while `active` is true. */
export function usePoll(fn: () => void, active: boolean, ms = 2500) {
  const ref = useRef(fn);
  ref.current = fn;
  useEffect(() => {
    if (!active) return;
    const t = window.setInterval(() => ref.current(), ms);
    return () => window.clearInterval(t);
  }, [active, ms]);
}

/** Run an async action with busy/error state. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const run = useCallback(async <T,>(fn: () => Promise<T>): Promise<T | undefined> => {
    setBusy(true);
    setError(null);
    try {
      return await fn();
    } catch (e) {
      setError(e);
      return undefined;
    } finally {
      setBusy(false);
    }
  }, []);
  return { busy, error, setError, run };
}
