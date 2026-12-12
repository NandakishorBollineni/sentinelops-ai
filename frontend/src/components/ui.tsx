/** Small shared primitives. Kept together because they are three lines each. */

import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode } from "react";
import type { IncidentSeverity, IncidentStatus } from "../types";

type ButtonVariant = "primary" | "secondary" | "ghost";

const BUTTON_STYLES: Record<ButtonVariant, string> = {
  primary:
    "bg-signal-600 text-white hover:bg-signal-700 disabled:bg-signal-300 disabled:cursor-not-allowed",
  secondary:
    "bg-white text-ink-800 border border-ink-200 hover:bg-ink-50 disabled:text-ink-400 disabled:cursor-not-allowed",
  ghost: "text-ink-600 hover:text-ink-900 hover:bg-ink-100",
};

export function Button({
  variant = "primary",
  className = "",
  children,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: ButtonVariant }) {
  return (
    <button
      className={`inline-flex items-center justify-center gap-2 rounded-md px-3.5 py-2 text-sm font-medium transition-colors ${BUTTON_STYLES[variant]} ${className}`}
      {...rest}
    >
      {children}
    </button>
  );
}

export function Field({
  label,
  hint,
  error,
  id,
  ...rest
}: InputHTMLAttributes<HTMLInputElement> & { label: string; hint?: string; error?: string }) {
  const describedBy = error ? `${id}-error` : hint ? `${id}-hint` : undefined;
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className="block text-sm font-medium text-ink-800">
        {label}
      </label>
      <input
        id={id}
        aria-describedby={describedBy}
        aria-invalid={error ? true : undefined}
        className={`block w-full rounded-md border bg-white px-3 py-2 text-sm text-ink-900 placeholder:text-ink-400 focus:border-signal-500 focus:ring-1 focus:ring-signal-500 ${
          error ? "border-red-400" : "border-ink-200"
        }`}
        {...rest}
      />
      {error ? (
        <p id={`${id}-error`} className="text-xs text-red-600">
          {error}
        </p>
      ) : hint ? (
        <p id={`${id}-hint`} className="text-xs text-ink-500">
          {hint}
        </p>
      ) : null}
    </div>
  );
}

const SEVERITY_STYLES: Record<IncidentSeverity, string> = {
  sev1: "bg-red-50 text-red-700 ring-red-200",
  sev2: "bg-orange-50 text-orange-700 ring-orange-200",
  sev3: "bg-amber-50 text-amber-700 ring-amber-200",
  sev4: "bg-ink-100 text-ink-600 ring-ink-200",
};

export function SeverityBadge({ severity }: { severity: IncidentSeverity }) {
  return (
    <span
      className={`inline-flex items-center rounded px-1.5 py-0.5 font-mono text-[11px] font-semibold uppercase ring-1 ring-inset ${SEVERITY_STYLES[severity]}`}
    >
      {severity}
    </span>
  );
}

const STATUS_STYLES: Record<IncidentStatus, string> = {
  detected: "bg-ink-100 text-ink-700",
  triaging: "bg-sky-50 text-sky-700",
  investigating: "bg-signal-50 text-signal-700",
  root_cause_identified: "bg-violet-50 text-violet-700",
  remediation_proposed: "bg-indigo-50 text-indigo-700",
  awaiting_approval: "bg-amber-50 text-amber-800",
  executing: "bg-cyan-50 text-cyan-800",
  verifying: "bg-teal-50 text-teal-800",
  resolved: "bg-emerald-50 text-emerald-700",
  escalated: "bg-fuchsia-50 text-fuchsia-700",
  failed: "bg-red-50 text-red-700",
  reopened: "bg-orange-50 text-orange-700",
};

export function StatusBadge({ status }: { status: IncidentStatus }) {
  const label = status.replace(/_/g, " ");
  return (
    <span
      className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium capitalize ${STATUS_STYLES[status]}`}
    >
      {label}
    </span>
  );
}

export function EmptyState({ title, body }: { title: string; body: ReactNode }) {
  return (
    <div className="rounded-lg border border-dashed border-ink-200 bg-white px-6 py-14 text-center">
      <h3 className="text-sm font-semibold text-ink-800">{title}</h3>
      <div className="mx-auto mt-2 max-w-md text-sm text-ink-500">{body}</div>
    </div>
  );
}

export function Spinner({ label = "Loading" }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 text-sm text-ink-500" role="status">
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-ink-200 border-t-signal-600" />
      {label}
    </div>
  );
}
