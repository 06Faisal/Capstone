import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode, SelectHTMLAttributes } from "react";
import { useEffect, useId, useState } from "react";
import { Link } from "react-router-dom";
import { Icon } from "./Icon";
import type { Freshness } from "@/api/types";
import "./ui.css";

/** Shared building blocks. Every screen is assembled from these, so a change here changes the whole app. */

type Variant = "primary" | "secondary" | "danger" | "ghost" | "accent";
type ButtonLook = { variant?: Variant; block?: boolean; large?: boolean; small?: boolean };
const btnClass = ({ variant = "primary", block, large, small }: ButtonLook) => ["btn", `btn--${variant}`, block && "btn--block", large && "btn--large", small && "btn--small"].filter(Boolean).join(" ");

export function Button({ variant, block, large, small, ...rest }: ButtonLook & ButtonHTMLAttributes<HTMLButtonElement>) {
  return <button type="button" className={btnClass({ variant, block, large, small })} {...rest} />;
}
/** A link that looks like a button. Addresses outside the app must be https or a phone number. */
export function LinkButton({ to, variant, block, large, small, children }: ButtonLook & { to: string; children: ReactNode }) {
  const cls = btnClass({ variant, block, large, small });
  return to.startsWith("https://") || to.startsWith("tel:")
    ? <a href={to} className={cls} rel="noopener noreferrer" target={to.startsWith("https://") ? "_blank" : undefined}>{children}</a>
    : <Link to={to} className={cls}>{children}</Link>;
}

/** A bordered block. With `title` it gets a header row; `flush` drops the padding so tables and lists reach the edges. */
export function Panel({ title, actions, children, flush, tone }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; flush?: boolean; tone?: "warn" }) {
  return (
    <section className={`panel${tone ? ` panel--${tone}` : ""}`}>
      {title && <div className="panel__head"><h2>{title}</h2>{actions}</div>}
      {flush ? children : <div className="panel__body">{children}</div>}
    </section>
  );
}

export type Tone = "ok" | "warn" | "danger" | "neutral";
export function Tag({ tone = "neutral", children }: { tone?: Tone; children: ReactNode }) {
  return <span className={`tag${tone === "neutral" ? "" : ` tag--${tone}`}`}>{children}</span>;
}
const freshnessTone: Record<Freshness, Tone> = { Good: "ok", OK: "neutral", Watch: "warn" };
/** A delivery whose planned time on the road is long for how fast its goods spoil (exposure score). */
export function RiskTag({ risky }: { risky: boolean }) {
  return risky ? <Tag tone="warn">Risky trip</Tag> : null;
}
export function FreshnessTag({ value }: { value: Freshness }) {
  return <Tag tone={freshnessTone[value]}>{value}</Tag>;
}

/** A strip of key figures. Put <Figure> elements inside. */
export function Figures({ children }: { children: ReactNode }) {
  return <div className="figures">{children}</div>;
}
export function Figure({ label, value, note, tone }: { label: string; value: ReactNode; note?: string; tone?: "ok" | "warn" | "danger" }) {
  return (
    <div className="figure">
      <div className="figure__label">{label}</div>
      <div className={`figure__value${tone ? ` text-${tone}` : ""}`}>{value}</div>
      {note && <div className="figure__note">{note}</div>}
    </div>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: string; actions?: ReactNode }) {
  return (
    <div className="page-header">
      <div><h1>{title}</h1>{subtitle && <p className="page-header__sub">{subtitle}</p>}</div>
      {actions && <div className="row no-print">{actions}</div>}
    </div>
  );
}

/** A labelled form control. Pass the control as children via render function to receive the id. */
export function Field({ label, hint, children }: { label: string; hint?: string; children: (id: string) => ReactNode }) {
  const id = useId();
  return <div className="field"><label className="field__label" htmlFor={id}>{label}</label>{children(id)}{hint && <span className="field__hint">{hint}</span>}</div>;
}
export const TextInput = ({ className, ...props }: InputHTMLAttributes<HTMLInputElement>) => <input className={`input${className ? ` ${className}` : ""}`} {...props} />;
export const Select = ({ className, ...props }: SelectHTMLAttributes<HTMLSelectElement>) => <select className={`input${className ? ` ${className}` : ""}`} {...props} />;

export function Checkbox({ checked, onChange, children }: { checked: boolean; onChange: (v: boolean) => void; children: ReactNode }) {
  return <label className="check"><input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} /><span>{children}</span></label>;
}

export function Switch({ checked, onChange, label }: { checked: boolean; onChange: (v: boolean) => void; label: string }) {
  return <button type="button" role="switch" aria-checked={checked} className="switch" onClick={() => onChange(!checked)}><span className="switch__track" /><span>{label}</span></button>;
}

export function Notice({ children, tone }: { children: ReactNode; tone?: "error" | "warn" | "ok" }) {
  return <div role={tone === "error" ? "alert" : undefined} className={`notice${tone ? ` notice--${tone}` : ""}`}>{children}</div>;
}

export function Tabs<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: { value: T; label: string }[]; onChange: (v: T) => void }) {
  return (
    <div role="group" aria-label={label} className="tabs">
      {options.map((o) => <button key={o.value} type="button" aria-pressed={o.value === value} onClick={() => onChange(o.value)}>{o.label}</button>)}
    </div>
  );
}

export function CheckLine({ children }: { children: ReactNode }) {
  return <div className="check-line"><Icon name="check" size={16} /><span>{children}</span></div>;
}

export function Meter({ value, max, label }: { value: number; max: number; label: string }) {
  return <div className="meter" role="img" aria-label={label}><div style={{ width: `${max ? Math.min(100, (value / max) * 100) : 0}%` }} /></div>;
}

/** The numbered circle in front of a stop. */
export function StopNo({ n, done }: { n: number; done?: boolean }) {
  return <span className={`stop-no${done ? " stop-no--done" : ""}`}>{n}</span>;
}

/** Counter with minus and plus, and a button to mark the whole quantity done. */
export function QuantityStepper({ value, max, allLabel, onChange, disabled }: { value: number; max: number; allLabel: string; onChange: (v: number) => void; disabled?: boolean }) {
  const clamp = (v: number) => Math.max(0, Math.min(max, v));
  return (
    <div className="stepper">
      <button type="button" className="stepper__btn" aria-label="One less" disabled={disabled || value === 0} onClick={() => onChange(clamp(value - 1))}>−</button>
      <div className="stepper__value"><b>{value}</b> <span className="muted small">of {max}</span></div>
      <button type="button" className="stepper__btn" aria-label="One more" disabled={disabled || value === max} onClick={() => onChange(clamp(value + 1))}>+</button>
      <button type="button" className="toggle" aria-pressed={value === max} disabled={disabled || value === max} onClick={() => onChange(max)}>{value === max ? `✓ ${allLabel}` : allLabel}</button>
    </div>
  );
}

/** Page numbers to show: all of them when few, otherwise the first, the last and those around the current one. */
function pageList(page: number, pages: number): (number | "gap")[] {
  if (pages <= 7) return Array.from({ length: pages }, (_, i) => i + 1);
  const near = [1, page - 1, page, page + 1, pages].filter((p) => p >= 1 && p <= pages);
  const out: (number | "gap")[] = [];
  for (const p of [...new Set(near)].sort((a, b) => a - b)) {
    const last = out[out.length - 1];
    if (typeof last === "number" && p - last > 1) out.push(p - last === 2 ? last + 1 : "gap");
    out.push(p);
  }
  return out;
}

/** "11–20 of 38" with Previous, page numbers and Next, under a table. Not shown when everything fits on one page. */
export function Pager({ page, pages, total, size, onPage, noun = "rows" }: { page: number; pages: number; total: number; size: number; onPage: (p: number) => void; noun?: string }) {
  if (pages <= 1) return null;
  const from = (page - 1) * size + 1, to = Math.min(total, page * size);
  // A new page starts at the top of its table, even when the button pressed was at the bottom of a long one.
  const go = (p: number, from: HTMLElement) => {
    onPage(p);
    const table = from.closest(".panel, details") as HTMLElement | null;
    if (table && table.getBoundingClientRect().top < 0) table.scrollIntoView({ block: "start", behavior: "smooth" });
  };
  return (
    <nav className="pager" aria-label={`Pages of ${noun}`}>
      <span className="muted small num">{from}–{to} of {total} {noun}</span>
      <div className="pager__pages">
        <Button variant="secondary" small disabled={page === 1} onClick={(e) => go(page - 1, e.currentTarget)}>Previous</Button>
        {pageList(page, pages).map((p, i) => p === "gap"
          ? <span key={`gap-${i}`} className="pager__gap" aria-hidden="true">…</span>
          : <button key={p} type="button" className="pager__page" aria-current={p === page ? "page" : undefined} aria-label={`Page ${p}`} onClick={(e) => go(p, e.currentTarget)}>{p}</button>)}
        <Button variant="secondary" small disabled={page === pages} onClick={(e) => go(page + 1, e.currentTarget)}>Next</Button>
      </div>
    </nav>
  );
}

/** Shows a loading line or the error until data is there, then renders the screen. */
export function AsyncView<T>({ state, children }: { state: { data: T | null; loading: boolean; error: string | null; reload: () => unknown }; children: (data: T) => ReactNode }) {
  if (state.error && !state.data) {
    return <Notice tone="error"><div className="row-action"><span>This screen could not be loaded. {state.error}</span><Button variant="secondary" small onClick={() => void state.reload()}>Try again</Button></div></Notice>;
  }
  if (!state.data) return state.loading ? <Loading /> : <p className="muted" style={{ padding: 16 }}>Nothing to show.</p>;
  return <>{state.error && <Notice tone="error">{state.error}</Notice>}{children(state.data)}</>;
}

/** "Loading…", and after a moment why it can take a few seconds (the routes are worked out again after a change). */
export function Loading() {
  const [slow, setSlow] = useState(false);
  useEffect(() => { const t = window.setTimeout(() => setSlow(true), 2000); return () => window.clearTimeout(t); }, []);
  return (
    <div className="loading" role="status" aria-live="polite">
      <span className="loading__dot" aria-hidden="true" />
      <span className="muted">{slow ? "Working out the routes. After orders or trucks change, this takes a few seconds…" : "Loading…"}</span>
    </div>
  );
}
