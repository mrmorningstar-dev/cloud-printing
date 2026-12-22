"use client";

import { ChevronDown, Minus, Plus } from "lucide-react";
import Link from "next/link";
import {
  type ButtonHTMLAttributes, type ComponentProps, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, useId,
} from "react";
import type { Label } from "@/lib/format";

type Kind = "primary" | "outline" | "quiet" | "danger";

export function Button({
  kind = "primary", busy = false, wide = false, children, className = "", ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { kind?: Kind; busy?: boolean; wide?: boolean }) {
  return (
    <button
      type="button"
      {...rest}
      className={`button ${kind} ${wide ? "wide" : ""} ${className}`}
      aria-busy={busy}
      // Stays focusable while it works, but does nothing a second time.
      onClick={busy ? (e) => e.preventDefault() : rest.onClick}
    >
      <span>{children}</span>
      {busy && <i className="spinner" aria-hidden />}
    </button>
  );
}

export function ButtonLink({
  kind = "primary", wide = false, ...rest
}: ComponentProps<typeof Link> & { kind?: Kind; wide?: boolean }) {
  return <Link {...rest} className={`button ${kind} ${wide ? "wide" : ""}`} />;
}

export function Field({
  label, hint, error, ...rest
}: InputHTMLAttributes<HTMLInputElement> & { label: string; hint?: string; error?: string }) {
  const id = useId();
  const note = error || hint;
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input {...rest} id={id} aria-invalid={Boolean(error)} aria-describedby={note ? `${id}-note` : undefined} />
      {note && <p key={note} id={`${id}-note`} className={error ? "error-text" : "hint"}>{note}</p>}
    </div>
  );
}

export function Select({
  label, options, ...rest
}: SelectHTMLAttributes<HTMLSelectElement> & { label: string; options: [value: string, text: string][] }) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <div className="select">
        <select {...rest} id={id}>
          {options.map(([value, text]) => <option key={value} value={value}>{text}</option>)}
        </select>
        <ChevronDown aria-hidden />
      </div>
    </div>
  );
}

/** A few choices next to each other. The white tab slides to the chosen one. */
export function Choice<T extends string | number>({
  label, hideLabel = false, value, options, onChange,
}: {
  label: string;
  hideLabel?: boolean;
  value: T;
  options: [value: T, text: ReactNode][];
  onChange: (value: T) => void;
}) {
  const name = useId();
  const index = options.findIndex(([v]) => v === value);
  return (
    <fieldset className="choice">
      <legend className={hideLabel ? "sr-only" : ""}>{label}</legend>
      <div className="choice-options" style={{ "--count": options.length, "--index": index } as React.CSSProperties}>
        <i className="choice-tab" aria-hidden />
        {options.map(([v, text]) => (
          <label key={v}>
            <input type="radio" name={name} checked={v === value} onChange={() => onChange(v)} />
            <span>{text}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

export function Switch({
  label, checked, onChange, busy = false,
}: { label: string; checked: boolean; onChange: (on: boolean) => void; busy?: boolean }) {
  return (
    <button
      type="button"
      role="switch"
      className="switch"
      aria-label={label}
      aria-checked={checked}
      aria-busy={busy}
      onClick={() => busy || onChange(!checked)}
    />
  );
}

export function Stepper({
  label, value, min, max, step = 1, suffix = "", onChange, children,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  step?: number;
  suffix?: string;
  onChange: (value: number) => void;
  children?: ReactNode;
}) {
  const set = (n: number) => onChange(Math.min(max, Math.max(min, n)));
  return (
    <div className="stepper" role="group" aria-label={label}>
      <button type="button" className="round" aria-label="Less" disabled={value <= min} onClick={() => set(value - step)}><Minus aria-hidden /></button>
      <span className="stepper-value">
        <input
          inputMode="numeric"
          aria-label={label}
          value={value}
          size={String(value).length}
          onFocus={(e) => e.target.select()}
          onChange={(e) => {
            const n = Number(e.target.value.replace(/\D/g, ""));
            onChange(Math.min(max, n));
          }}
          onBlur={() => set(value)}
        />
        {suffix}
      </span>
      <button type="button" className="round" aria-label="More" disabled={value >= max} onClick={() => set(value + step)}><Plus aria-hidden /></button>
      {children}
    </div>
  );
}

/** A coloured label. A new text fades in where the old one was. */
export function Status({ tone, text }: Label) {
  return (
    <span className="status" data-tone={tone}>
      <span key={text}>{text}</span>
    </span>
  );
}

export function Problem({ children }: { children: ReactNode }) {
  return <p role="alert" className="problem">{children}</p>;
}

/** Grey shapes while a list loads. They appear only when loading takes a moment. */
export function Loading({ rows = 3 }: { rows?: number }) {
  return (
    <div className="loading" role="status" aria-label="Loading">
      {Array.from({ length: rows }, (_, i) => <i key={i} />)}
    </div>
  );
}
