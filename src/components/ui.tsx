import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode, SelectHTMLAttributes } from "react";
import { useId } from "react";
import { Link } from "react-router-dom";
import { Icon } from "./Icon";
import type { Freshness } from "@/api/types";
import "./ui.css";

/** Shared building blocks. Every screen is assembled from these, so a change here changes the whole app. */

type Variant = "primary" | "secondary" | "warn" | "dark";
type ButtonLook = { variant?: Variant; block?: boolean; large?: boolean };
const btnClass = ({ variant = "primary", block, large }: ButtonLook) => ["btn", `btn--${variant}`, block && "btn--block", large && "btn--large"].filter(Boolean).join(" ");

export function Button({ variant, block, large, ...rest }: ButtonLook & ButtonHTMLAttributes<HTMLButtonElement>) {
  return <button type="button" className={btnClass({ variant, block, large })} {...rest} />;
}
export function LinkButton({ to, variant, block, large, children }: ButtonLook & { to: string; children: ReactNode }) {
  return to.startsWith("http") || to.startsWith("tel:")
    ? <a href={to} className={btnClass({ variant, block, large })}>{children}</a>
    : <Link to={to} className={btnClass({ variant, block, large })}>{children}</Link>;
}

export function Card({ children, tone, flush, label }: { children: ReactNode; tone?: "warn"; flush?: boolean; label?: string }) {
  return <section aria-label={label} className={["card", tone && `card--${tone}`, flush && "card--flush"].filter(Boolean).join(" ")}>{children}</section>;
}

export type Tone = "ok" | "warn" | "neutral" | "primary";
export function Badge({ tone = "neutral", children }: { tone?: Tone; children: ReactNode }) {
  return <span className={`badge badge--${tone}`}>{children}</span>;
}
const freshnessTone: Record<Freshness, Tone> = { Good: "ok", OK: "neutral", Watch: "warn" };
export function FreshnessBadge({ value }: { value: Freshness }) {
  return <Badge tone={freshnessTone[value]}>Freshness: {value}</Badge>;
}

export function Stat({ label, value, note, tone }: { label: string; value: ReactNode; note?: string; tone?: "ok" | "warn" }) {
  return (
    <div className="stat">
      <div className="muted">{label}</div>
      <div className={`stat__value${tone ? ` stat__value--${tone}` : ""}`}>{value}</div>
      {note && <div className="muted small">{note}</div>}
    </div>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: string; actions?: ReactNode }) {
  return (
    <div className="page-header">
      <div className="page-header__text"><h1>{title}</h1>{subtitle && <p className="page-header__sub">{subtitle}</p>}</div>
      {actions}
    </div>
  );
}

/** A labelled form control. Pass the control as children via render function to receive the id. */
export function Field({ label, hint, children }: { label: string; hint?: string; children: (id: string) => ReactNode }) {
  const id = useId();
  return <div className="field"><label className="field__label" htmlFor={id}>{label}</label>{children(id)}{hint && <span className="field__hint">{hint}</span>}</div>;
}
export const TextInput = (props: InputHTMLAttributes<HTMLInputElement>) => <input className="input" {...props} />;
export const Select = (props: SelectHTMLAttributes<HTMLSelectElement>) => <select className="input" {...props} />;

export function Notice({ children, error }: { children: ReactNode; error?: boolean }) {
  return <div role={error ? "alert" : undefined} className={`notice${error ? " notice--error" : ""}`}>{children}</div>;
}

export function Segmented<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: { value: T; label: string }[]; onChange: (v: T) => void }) {
  return (
    <div role="group" aria-label={label} className="segmented">
      {options.map((o) => <button key={o.value} type="button" aria-pressed={o.value === value} onClick={() => onChange(o.value)}>{o.label}</button>)}
    </div>
  );
}

export function CheckLine({ children }: { children: ReactNode }) {
  return <div className="check-line"><Icon name="check" /><span>{children}</span></div>;
}

/** Counter with − and +, and a button to mark the whole quantity done. */
export function QuantityStepper({ value, max, allLabel, onChange }: { value: number; max: number; allLabel: string; onChange: (v: number) => void }) {
  const clamp = (v: number) => Math.max(0, Math.min(max, v));
  return (
    <div className="stepper">
      <button type="button" className="stepper__btn" aria-label="One less" onClick={() => onChange(clamp(value - 1))}>−</button>
      <div className="stepper__value"><b key={value} className="pop">{value}</b> <span className="muted small">of {max}</span></div>
      <button type="button" className="stepper__btn" aria-label="One more" onClick={() => onChange(clamp(value + 1))}>+</button>
      <button type="button" className="stepper__all" aria-pressed={value === max} onClick={() => onChange(value === max ? 0 : max)}>{allLabel}</button>
    </div>
  );
}

/** Shows "Loading…" or the error until data is there, then renders the screen. */
export function AsyncView<T>({ state, children }: { state: { data: T | null; loading: boolean; error: string | null }; children: (data: T) => ReactNode }) {
  if (state.error) return <Notice error>Could not load this screen: {state.error}</Notice>;
  if (!state.data) return <p className="muted" style={{ padding: 16 }}>{state.loading ? "Loading…" : "Nothing to show."}</p>;
  return <>{children(state.data)}</>;
}
