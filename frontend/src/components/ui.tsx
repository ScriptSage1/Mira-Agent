import { Children, forwardRef, isValidElement, useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { Link as RouterLink } from "react-router-dom";
import { Button } from "@astryxdesign/core/Button";
import { Badge } from "@astryxdesign/core/Badge";
import { Banner } from "@astryxdesign/core/Banner";
import { Dialog, DialogHeader } from "@astryxdesign/core/Dialog";
import { Layout, LayoutContent } from "@astryxdesign/core/Layout";
import { TextInput } from "@astryxdesign/core/TextInput";
import { TextArea } from "@astryxdesign/core/TextArea";
import { Selector } from "@astryxdesign/core/Selector";
import { CheckboxInput } from "@astryxdesign/core/CheckboxInput";
import { Icon } from "@astryxdesign/core/Icon";
import { errorText } from "../api";
import type { Flag, SubmissionStatus } from "../types";

export function fmt(n: number | null | undefined, digits = 2): string {
  if (n === null || n === undefined || Number.isNaN(n)) return "–";
  return Number(n.toFixed(digits)).toString();
}

export function fmtDate(s: string | null | undefined): string {
  if (!s) return "–";
  const d = new Date(/^\d{4}-\d{2}-\d{2}T[\d:.]+$/.test(s) ? s + "Z" : s);
  return d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

/** Plain text of a React child tree, for accessible labels built from JSX text. */
export function textOf(node: ReactNode): string {
  if (node === null || node === undefined || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  if (isValidElement<{ children?: ReactNode }>(node)) return textOf(node.props.children);
  return Children.toArray(node).map(textOf).join("");
}

/** Routes Astryx links (Button href, Tab href) through the app router; files and other sites stay plain links. */
export const RouterAnchor = forwardRef<HTMLAnchorElement, { href: string } & React.AnchorHTMLAttributes<HTMLAnchorElement>>(
  function RouterAnchor({ href, ...rest }, ref) {
    if (/^(https?:|mailto:)|^\/api\//.test(href)) return <a ref={ref} href={href} {...rest} />;
    return <RouterLink ref={ref} to={href} {...rest} />;
  },
);

/* ---------- Controls (Astryx) ---------- */

type Variant = "primary" | "secondary" | "ghost" | "danger";

export function Btn({ children, label, variant = "secondary", size = "md", disabled, onClick, type = "button", title, icon, iconOnly, href, newTab }: {
  children?: ReactNode; label?: string; variant?: Variant; size?: "sm" | "md" | "lg"; disabled?: boolean;
  onClick?: (e: React.MouseEvent) => void; type?: "button" | "submit"; title?: string; icon?: string; iconOnly?: boolean; href?: string; newTab?: boolean;
}) {
  return (
    <Button
      label={label ?? textOf(children)}
      variant={variant === "danger" ? "destructive" : variant}
      size={size}
      isDisabled={disabled}
      onClick={onClick as never}
      type={type}
      tooltip={title}
      href={href}
      target={newTab ? "_blank" : undefined}
      rel={newTab ? "noopener" : undefined}
      isIconOnly={iconOnly}
      icon={icon ? <Icon icon={icon as never} /> : undefined}
    />
  );
}

/** A file picker that looks like a secondary button (native input, so every browser's file dialog works). */
export function FileButton({ label, accept, multiple, onFiles, primary, size = "md" }: {
  label: string; accept: string; multiple?: boolean; onFiles: (files: File[]) => void; primary?: boolean; size?: "sm" | "md";
}) {
  return (
    <label className={`btn ${primary ? "primary" : ""} ${size === "sm" ? "small" : ""}`}>
      <Icon icon={"upload" as never} size="sm" />
      {label}
      <input type="file" accept={accept} multiple={multiple} hidden onChange={(e) => {
        const files = Array.from(e.target.files ?? []).sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }));
        e.target.value = "";
        if (files.length) onFiles(files);
      }} />
    </label>
  );
}

export function TextField({ label, value, onChange, hideLabel, placeholder, type, required, description, width, size, disabled, autoComplete, numeric, autoFocus, onEnter, hint }: {
  label: string; value: string; onChange: (v: string) => void; hideLabel?: boolean; placeholder?: string;
  type?: "text" | "password" | "email" | "search"; required?: boolean; description?: string; width?: number | string; size?: "sm" | "md" | "lg";
  disabled?: boolean; autoComplete?: string; numeric?: boolean; autoFocus?: boolean; onEnter?: () => void;
  /** Hover note behind an info icon at the end of the label. */
  hint?: string;
}) {
  return (
    <TextInput label={label} value={value} onChange={(v) => onChange(v)} isLabelHidden={hideLabel} placeholder={placeholder}
      type={type} isRequired={required} description={description} labelTooltip={hint} width={width} size={size} isDisabled={disabled}
      autoComplete={autoComplete} hasAutoFocus={autoFocus} inputMode={numeric ? "decimal" : undefined} onEnter={onEnter} />
  );
}

export function AreaField({ label, value, onChange, hideLabel, placeholder, rows = 2, disabled, onBlur, description }: {
  label: string; value: string; onChange: (v: string) => void; hideLabel?: boolean; placeholder?: string; rows?: number;
  disabled?: boolean; onBlur?: () => void; description?: string;
}) {
  return (
    <TextArea label={label} value={value} onChange={(v) => onChange(v)} isLabelHidden={hideLabel} placeholder={placeholder}
      rows={rows} isDisabled={disabled} onBlur={onBlur ? () => onBlur() : undefined} description={description} width="100%" />
  );
}

const EMPTY = "__empty__";

export interface Option { value: string; label: string; disabled?: boolean }

export function Choice({ label, value, options, onChange, hideLabel, disabled, size = "md", width, placeholder }: {
  label: string; value: string; options: Option[]; onChange: (v: string) => void; hideLabel?: boolean; disabled?: boolean;
  size?: "sm" | "md" | "lg"; width?: number | string; placeholder?: string;
}) {
  return (
    <span className="choice" style={width ? { width } : undefined}>
      {/* Selector cannot hold an empty value, so "" (for example "All scripts" or "Not linked") travels as a sentinel. */}
      <Selector label={label} isLabelHidden={hideLabel} value={value === "" && options.some((o) => o.value === "") ? EMPTY : value || undefined}
        isDisabled={disabled} size={size} placeholder={placeholder}
        options={options.map((o) => ({ value: o.value === "" ? EMPTY : o.value, label: o.label, disabled: o.disabled }))}
        onChange={(v) => onChange(!v || v === EMPTY ? "" : v)} />
    </span>
  );
}

export function Check({ label, checked, onChange, disabled, hideLabel, description }: {
  label: string; checked: boolean; onChange: (v: boolean) => void; disabled?: boolean; hideLabel?: boolean; description?: string;
}) {
  return <CheckboxInput label={label} value={checked} onChange={(v) => onChange(v)} isDisabled={disabled} isLabelHidden={hideLabel} description={description} size="sm" />;
}

export { Icon };

/* ---------- Status ---------- */

type Tone = "neutral" | "info" | "success" | "warning" | "error";

const STATUS: Record<SubmissionStatus, [string, Tone]> = {
  uploaded: ["Not started", "neutral"],
  queued: ["Queued", "neutral"],
  processing: ["Processing", "neutral"],
  needs_attention: ["Needs attention", "error"],
  evaluated: ["Ready to review", "success"],
  needs_review: ["Needs review", "warning"],
  approved: ["Approved", "info"],
  published: ["Published", "success"],
  failed: ["Failed", "error"],
};

export function StatusBadge({ status }: { status: SubmissionStatus }) {
  const [label, tone] = STATUS[status] ?? [status, "neutral"];
  return <Badge label={label} variant={tone} />;
}

export function Tag({ label, tone = "neutral" }: { label: string; tone?: Tone }) {
  return <Badge label={label} variant={tone} />;
}

const CRIT: Record<string, [string, Tone]> = {
  satisfied: ["Satisfied", "success"],
  partial: ["Partial", "warning"],
  not_satisfied: ["Not satisfied", "neutral"],
  cannot_determine: ["Cannot determine", "info"],
};

export function CriterionBadge({ status }: { status: string }) {
  const [label, tone] = CRIT[status] ?? [status, "neutral"];
  return <Badge label={label} variant={tone} />;
}

/** Plain names for the checks run on a script; anything else shows its own message. */
export const FLAG_LABELS: Record<string, string> = {
  poor_legibility: "Hard to read", rotation_uncertain: "Check page rotation", ocr_unavailable: "Pages not read",
  low_resolution: "Low-quality scan", blank_page: "Blank page", low_contrast: "Faint scan", blurry: "Blurry scan",
  unassigned_content: "Writing not matched to a question", identification_fallback: "Check the answer mapping",
  identification_repaired: "Check the answer mapping", no_question_labels: "Answers not matched to questions",
};

export function pagesText(pages: number[]): string {
  const p = [...pages].sort((a, b) => a - b);
  if (!p.length) return "";
  return p.length === 1 ? `page ${p[0]}` : `pages ${p.slice(0, -1).join(", ")} and ${p[p.length - 1]}`;
}

/** Checks grouped into one line per kind ("Hard to read, pages 7 and 14"); routine information is left out.
 *  `detailed` adds each kind's explanation underneath, for the script's own details panel. */
export function FlagList({ flags, limit, detailed }: { flags: Flag[]; limit?: number; detailed?: boolean }) {
  const groups = new Map<string, { label: string; severity: string; pages: number[]; message: string }>();
  for (const f of flags) {
    if (f.severity === "info") continue;
    const label = FLAG_LABELS[f.code] ?? f.message;
    const g = groups.get(label) ?? { label, severity: f.severity, pages: [], message: f.message };
    if (f.severity === "blocking") g.severity = "blocking";
    const m = typeof f.page === "number" ? f.page : NaN;
    if (!Number.isNaN(m) && !g.pages.includes(m)) g.pages.push(m);
    groups.set(label, g);
  }
  const all = [...groups.values()].sort((a, b) => Number(b.severity === "blocking") - Number(a.severity === "blocking"));
  const shown = limit ? all.slice(0, limit) : all;
  return (
    <>
      {shown.map((g) => (
        <div key={g.label} className={`flag ${g.severity}`}>
          <span>{g.label}{g.pages.length ? <span className="flag-pages">, {pagesText(g.pages)}</span> : null}</span>
          {detailed && g.message !== g.label ? <span className="flag-detail">{g.message}</span> : null}
        </div>
      ))}
      {limit && all.length > limit ? <div className="meta">{all.length - limit} more</div> : null}
    </>
  );
}

/* ---------- Messages and dialogs ---------- */

export function Notice({ tone = "info", children, action }: { tone?: "info" | "success" | "warning" | "error"; children: ReactNode; action?: ReactNode }) {
  return <Banner status={tone} title={children} endContent={action} />;
}

export function ErrorBanner({ error }: { error: unknown }) {
  if (!error) return null;
  return <Notice tone="error">{errorText(error)}</Notice>;
}

export function Modal({ title, onClose, children, width = 600 }: { title: string; onClose: () => void; children: ReactNode; width?: number }) {
  return (
    <Dialog isOpen onOpenChange={(open) => { if (!open) onClose(); }} width={`min(${width}px, calc(100vw - 32px))`} maxHeight="88dvh">
      {/* Layout pins the header and scrolls the content when a long form or list overflows the dialog. */}
      <Layout
        header={<DialogHeader title={title} onOpenChange={(open) => { if (!open) onClose(); }} hasDivider />}
        content={<LayoutContent><div className="modal-body">{children}</div></LayoutContent>}
      />
    </Dialog>
  );
}

/* ---------- Data hooks ---------- */

/** Load data with a reload function; keeps the previous data while reloading. */
export function useLoad<T>(loader: () => Promise<T>, deps: unknown[]) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(true);
  const generation = useRef(0);
  const loaderRef = useRef(loader);
  loaderRef.current = loader;
  const reload = useCallback(async () => {
    const request = ++generation.current;
    setLoading(true);
    try {
      const value = await loaderRef.current();
      if (generation.current !== request) return;
      setData(value);
      setError(null);
    } catch (e) {
      if (generation.current === request) setError(e);
    } finally {
      if (generation.current === request) setLoading(false);
    }
  }, []);
  useEffect(() => {
    setData(null);
    setError(null);
    reload();
    return () => { generation.current++; };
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

/** Hover note for the "Mark step" field on the exam forms. */
export const MARK_STEP_HINT =
  "The smallest amount a mark can change by. With 0.5, a criterion can get 0, 0.5, 1, 1.5 and so on; with 1, only whole marks. Rubric marks, AI suggestions and your own changes must all be multiples of it.";
