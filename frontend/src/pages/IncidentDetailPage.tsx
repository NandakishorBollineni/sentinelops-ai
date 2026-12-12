/**
 * The incident workspace: what happened, what the agents found, what is proposed,
 * who approved it and whether recovery was verified.
 *
 * Every panel reads the API. The investigation report is the payload of the last
 * agent event on the incident timeline, which is where the graph stores it.
 */

import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../services/api";
import type { Approval, IncidentDetail, InvestigationReport } from "../types";
import { Button, SeverityBadge, Spinner, StatusBadge } from "../components/ui";

function when(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime())
    ? iso
    : new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "medium" }).format(date);
}

function Panel({ title, meta, children }: { title: string; meta?: string; children: React.ReactNode }) {
  return (
    <section className="rounded-lg border border-ink-200 bg-white">
      <header className="flex items-baseline justify-between border-b border-ink-100 px-4 py-2.5">
        <h2 className="text-sm font-semibold text-ink-900">{title}</h2>
        {meta ? <span className="text-xs text-ink-400">{meta}</span> : null}
      </header>
      <div className="px-4 py-3">{children}</div>
    </section>
  );
}

export function IncidentDetailPage() {
  const { incidentId = "" } = useParams();
  const [incident, setIncident] = useState<IncidentDetail | null>(null);
  const [approvals, setApprovals] = useState<Approval[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [detail, queue] = await Promise.all([api.getIncident(incidentId), api.listApprovals()]);
      setIncident(detail);
      setApprovals(queue.filter((item) => item.incident_id === incidentId));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Could not load this incident.");
    } finally {
      setLoading(false);
    }
  }, [incidentId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function act(fn: () => Promise<unknown>, message: string) {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await fn();
      setNotice(message);
      await load();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "That action failed.");
    } finally {
      setBusy(false);
    }
  }

  if (loading) return <div className="px-6 py-8"><Spinner label="Loading incident" /></div>;
  if (error && !incident) {
    return (
      <div className="px-6 py-8">
        <p role="alert" className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>
        <Link to="/incidents" className="mt-3 inline-block text-sm text-signal-700 hover:underline">
          Back to incidents
        </Link>
      </div>
    );
  }
  if (!incident) return null;

  const agentEvent = [...incident.events]
    .reverse()
    .find((event) => (event.payload as { remediation?: unknown }).remediation);
  const report = agentEvent ? (agentEvent.payload as unknown as InvestigationReport) : null;
  const pending = approvals.find((item) => item.status === "pending" || item.status === "approved");

  return (
    <div className="px-4 py-6 sm:px-6 lg:px-8">
      <div className="space-y-3">
        <div className="min-w-0">
          <Link to="/incidents" className="text-xs text-ink-500 hover:underline">
            ← Incidents
          </Link>
          <div className="mt-1 flex items-center gap-2">
            <span className="font-mono text-xs text-ink-500">{incident.reference}</span>
            <SeverityBadge severity={incident.severity} />
            <StatusBadge status={incident.status} />
          </div>
          <h1 className="mt-1 text-xl font-semibold tracking-tight text-ink-900">{incident.title}</h1>
          <p className="mt-1 max-w-2xl text-sm text-ink-500">
            {incident.description ?? "No description was provided with the alert."}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button
            variant="secondary"
            disabled={busy || incident.status === "resolved" || incident.status === "failed"}
            onClick={() => void act(() => api.investigate(incident.id), "Investigation completed.")}
          >
            Run investigation
          </Button>
          <Button
            variant="secondary"
            disabled={busy || !report || incident.status !== "remediation_proposed"}
            onClick={() => void act(() => api.requestApprovals(incident.id), "Approval requested.")}
          >
            Request approval
          </Button>
        </div>
      </div>

      {error ? (
        <p role="alert" className="mt-3 rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>
      ) : null}
      {notice ? (
        <p className="mt-3 rounded-md bg-emerald-50 px-3 py-2 text-sm text-emerald-800">{notice}</p>
      ) : null}

      <div className="mt-5 grid gap-4 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          {report ? (
            <>
              <Panel title="Root-cause hypotheses" meta={`${report.hypotheses.length} ranked · ${report.model_calls} model calls`}>
                {report.hypotheses.length === 0 ? (
                  <p className="text-sm text-ink-500">
                    No hypothesis cleared the confidence bar. Missing evidence: {report.missing_evidence.join("; ") || "none recorded"}.
                  </p>
                ) : (
                  <ul className="space-y-3">
                    {report.hypotheses.map((hypothesis, index) => (
                      <li key={hypothesis.statement + index} className="rounded-md border border-ink-100 p-3">
                        <div className="flex items-start justify-between gap-3">
                          <p className="text-sm font-medium text-ink-900">{hypothesis.statement}</p>
                          <span className="shrink-0 font-mono text-xs text-ink-600">
                            {(hypothesis.confidence * 100).toFixed(0)}%
                          </span>
                        </div>
                        <div className="mt-2 h-1.5 w-full rounded bg-ink-100">
                          <div className="h-1.5 rounded bg-signal-500" style={{ width: `${hypothesis.confidence * 100}%` }} />
                        </div>
                        <p className="mt-2 text-xs text-ink-500">
                          {hypothesis.supporting_evidence_ids.length} supporting evidence item(s) ·{" "}
                          <span className="font-mono">{hypothesis.scoring_note}</span>
                        </p>
                        {hypothesis.missing_evidence.length ? (
                          <p className="mt-1 text-xs text-amber-700">
                            Missing: {hypothesis.missing_evidence.join("; ")}
                          </p>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                )}
              </Panel>

              <Panel title="Evidence" meta={`${report.evidence.length} items · ${report.synthetic_data ? "synthetic telemetry" : "live telemetry"}`}>
                <ul className="divide-y divide-ink-100">
                  {report.evidence.map((item) => (
                    <li key={item.id} className="py-2 first:pt-0 last:pb-0">
                      <div className="flex flex-wrap items-center gap-2 text-xs">
                        <span className="rounded bg-ink-100 px-1.5 py-0.5 font-mono uppercase text-ink-600">
                          {item.kind}
                        </span>
                        <span className="font-mono text-ink-400">{item.source}</span>
                        <span className="text-ink-400">{item.window}</span>
                        {item.synthetic ? (
                          <span className="rounded bg-amber-50 px-1.5 py-0.5 text-amber-700">synthetic</span>
                        ) : null}
                      </div>
                      <p className="mt-1 text-sm text-ink-800">{item.excerpt}</p>
                      <p className="text-xs text-ink-500">{item.interpretation}</p>
                    </li>
                  ))}
                </ul>
              </Panel>

              {report.remediation ? (
                <Panel title="Remediation plan" meta={`highest risk ${report.remediation.highest_risk}`}>
                  <ol className="space-y-2">
                    {report.remediation.steps.map((step) => (
                      <li key={step.action} className="rounded-md border border-ink-100 p-3">
                        <div className="flex items-center justify-between">
                          <span className="font-mono text-sm text-ink-900">{step.action}</span>
                          <span className="text-xs uppercase text-ink-500">{step.risk_class}</span>
                        </div>
                        <p className="text-sm text-ink-700">{step.target}</p>
                        <p className="text-xs text-ink-500">
                          {step.rationale} {step.reversible ? "Reversible." : "Not reversible."}
                        </p>
                      </li>
                    ))}
                  </ol>
                  <p className="mt-2 text-xs text-ink-500">
                    {report.remediation.requires_approval
                      ? "Requires human approval before execution."
                      : "Low risk: no approval required."}
                  </p>
                </Panel>
              ) : null}
            </>
          ) : (
            <Panel title="Investigation">
              <p className="text-sm text-ink-500">
                No investigation has run on this incident yet. Use “Run investigation” to execute the agent
                graph over this service's telemetry.
              </p>
            </Panel>
          )}

          <Panel title="Timeline" meta={`${incident.events.length} events`}>
            <ol className="space-y-2">
              {incident.events.map((event) => (
                <li key={event.id} className="flex gap-3 text-sm">
                  <span className="w-36 shrink-0 font-mono text-xs text-ink-400">{when(event.created_at)}</span>
                  <span className="flex-1">
                    <span className="font-medium text-ink-800">
                      {event.to_status ? event.to_status.replace(/_/g, " ") : event.event_type.replace("incident.", "")}
                    </span>
                    <span className="ml-2 text-xs uppercase text-ink-400">{event.actor_type}</span>
                    {event.message ? <span className="block text-xs text-ink-500">{event.message}</span> : null}
                  </span>
                </li>
              ))}
            </ol>
          </Panel>
        </div>

        <div className="space-y-4">
          <Panel title="Approval">
            {pending ? (
              <div>
                <p className="text-sm font-medium text-ink-900">{pending.action}</p>
                <p className="text-xs text-ink-600">{pending.target}</p>
                <p className="mt-1 text-xs uppercase text-ink-500">
                  {pending.risk_class} risk · {pending.status} · expires {when(pending.expires_at)}
                </p>
                {pending.rollback_plan ? (
                  <p className="mt-2 text-xs text-ink-500">Rollback: {pending.rollback_plan}</p>
                ) : null}
                <div className="mt-3 flex flex-wrap gap-2">
                  {pending.status === "pending" ? (
                    <>
                      <Button disabled={busy} onClick={() => void act(() => api.approve(pending.id, "reviewed in workspace"), "Approved.")}>
                        Approve
                      </Button>
                      <Button variant="secondary" disabled={busy} onClick={() => void act(() => api.reject(pending.id, "rejected in workspace"), "Rejected.")}>
                        Reject
                      </Button>
                    </>
                  ) : (
                    <Button disabled={busy} onClick={() => void act(() => api.execute(pending.id), "Executed and verified.")}>
                      Execute approved action
                    </Button>
                  )}
                </div>
              </div>
            ) : (
              <p className="text-sm text-ink-500">No open approval request for this incident.</p>
            )}
          </Panel>

          <Panel
            title="Verification"
            meta={
              incident.verification?.executed
                ? `${incident.verification.criteria.length} criteria checked`
                : undefined
            }
          >
            {incident.verification ? (
              <>
                <p
                  className={`text-sm font-medium ${
                    !incident.verification.executed
                      ? "text-ink-600"
                      : incident.verification.recovered
                        ? "text-emerald-700"
                        : "text-amber-700"
                  }`}
                >
                  {!incident.verification.executed
                    ? "Nothing executed yet"
                    : incident.verification.recovered
                      ? "Recovery confirmed"
                      : "Recovery NOT confirmed"}
                </p>
                <p className="mt-1 text-xs text-ink-500">{incident.verification.note}</p>

                {incident.verification.executed ? (
                  <dl className="mt-3 space-y-1.5 text-xs">
                    <div className="flex justify-between gap-4">
                      <dt className="text-ink-500">Action</dt>
                      <dd className="text-right text-ink-800">
                        {incident.verification.action} on {incident.verification.target}
                      </dd>
                    </div>
                    <div className="flex justify-between gap-4">
                      <dt className="text-ink-500">Executed</dt>
                      <dd className="text-ink-800">
                        {incident.verification.executed_at ? when(incident.verification.executed_at) : "—"}
                      </dd>
                    </div>
                    <div className="flex justify-between gap-4">
                      <dt className="text-ink-500">Verified</dt>
                      <dd className="text-ink-800">
                        {incident.verification.verified_at ? when(incident.verification.verified_at) : "—"}
                      </dd>
                    </div>
                    <div className="flex justify-between gap-4">
                      <dt className="text-ink-500">Provider</dt>
                      <dd className="text-ink-800">{incident.verification.provider ?? "—"}</dd>
                    </div>
                  </dl>
                ) : null}

                {incident.verification.criteria.length ? (
                  <ul className="mt-3 space-y-1.5">
                    {incident.verification.criteria.map((item, index) => (
                      <li key={index} className="rounded border border-ink-100 px-2.5 py-2">
                        <p className="flex items-start justify-between gap-2 text-xs font-medium text-ink-800">
                          <span>{item.criterion}</span>
                          <span className={item.passed ? "text-emerald-700" : "text-red-700"}>
                            {item.passed ? "passed" : "failed"}
                          </span>
                        </p>
                        <p className="mt-0.5 font-mono text-[11px] text-ink-500">{item.observed}</p>
                      </li>
                    ))}
                  </ul>
                ) : null}
              </>
            ) : (
              <p className="text-sm text-ink-500">No verification data for this incident.</p>
            )}
          </Panel>

          <Panel title="Incident facts">
            <dl className="space-y-1.5 text-sm">
              <div className="flex justify-between"><dt className="text-ink-500">Source</dt><dd className="text-ink-800">{incident.source}</dd></div>
              <div className="flex justify-between"><dt className="text-ink-500">Detected</dt><dd className="text-ink-800">{when(incident.detected_at)}</dd></div>
              <div className="flex justify-between"><dt className="text-ink-500">Acknowledged</dt><dd className="text-ink-800">{incident.acknowledged_at ? when(incident.acknowledged_at) : "—"}</dd></div>
              <div className="flex justify-between"><dt className="text-ink-500">Resolved</dt><dd className="text-ink-800">{incident.resolved_at ? when(incident.resolved_at) : "—"}</dd></div>
              <div className="flex justify-between"><dt className="text-ink-500">Allowed next</dt><dd className="font-mono text-xs text-ink-700">{incident.allowed_transitions.join(", ")}</dd></div>
            </dl>
          </Panel>
        </div>
      </div>
    </div>
  );
}
