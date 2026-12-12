/**
 * Incidents list.
 *
 * Every number on this page comes from the API. When the organization has no
 * incidents the page says so and explains how incidents get created in this
 * phase, rather than showing a placeholder chart.
 */

import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError, api } from "../services/api";
import type { Incident, IncidentStatus, PageResponse, StatusCounts } from "../types";
import { EmptyState, SeverityBadge, Spinner, StatusBadge } from "../components/ui";

const STATUS_OPTIONS: IncidentStatus[] = [
  "detected",
  "triaging",
  "investigating",
  "root_cause_identified",
  "remediation_proposed",
  "awaiting_approval",
  "executing",
  "verifying",
  "resolved",
  "escalated",
  "failed",
  "reopened",
];

const SEVERITY_OPTIONS = ["sev1", "sev2", "sev3", "sev4"] as const;
const PAGE_SIZE = 25;

const SOURCE_LABELS: Record<Incident["source"], string> = {
  api: "API",
  manual: "Manual",
  cloudwatch: "CloudWatch",
  prometheus: "Prometheus",
  webhook: "Webhook",
};

function formatTimestamp(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
}

function relativeAge(iso: string): string {
  const date = new Date(iso).getTime();
  if (Number.isNaN(date)) return "";
  const minutes = Math.round((Date.now() - date) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.round(hours / 24)}d ago`;
}

export function IncidentsPage() {
  const [page, setPage] = useState(1);
  const [statusFilter, setStatusFilter] = useState("");
  const [severityFilter, setSeverityFilter] = useState("");
  const [search, setSearch] = useState("");
  const [data, setData] = useState<PageResponse<Incident> | null>(null);
  const [counts, setCounts] = useState<StatusCounts | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [list, statusCounts] = await Promise.all([
        api.listIncidents({
          page,
          pageSize: PAGE_SIZE,
          status: statusFilter || undefined,
          severity: severityFilter || undefined,
          search: search.trim() || undefined,
        }),
        api.incidentStatusCounts(),
      ]);
      setData(list);
      setCounts(statusCounts);
    } catch (caught) {
      setError(
        caught instanceof ApiError
          ? `${caught.message}${caught.requestId ? ` (request ${caught.requestId})` : ""}`
          : "Could not load incidents.",
      );
    } finally {
      setLoading(false);
    }
  }, [page, statusFilter, severityFilter, search]);

  useEffect(() => {
    void load();
  }, [load]);

  const filtersActive = Boolean(statusFilter || severityFilter || search.trim());

  return (
    <div className="px-4 py-6 sm:px-6 lg:px-10">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-ink-900">Incidents</h1>
          <p className="mt-1 text-sm text-ink-500">
            Open incidents for this organization, newest first.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-ink-500">
          <span>
            <span className="font-mono text-base font-semibold text-ink-900">{counts?.total ?? 0}</span>{" "}
            total
          </span>
          <span>
            <span className="font-mono text-base font-semibold text-ink-900">
              {counts?.counts.detected ?? 0}
            </span>{" "}
            detected
          </span>
          <span>
            <span className="font-mono text-base font-semibold text-ink-900">
              {counts?.counts.resolved ?? 0}
            </span>{" "}
            resolved
          </span>
        </div>
      </header>

      <div className="mt-5 flex flex-wrap items-center gap-2">
        <input
          type="search"
          value={search}
          onChange={(event) => {
            setPage(1);
            setSearch(event.target.value);
          }}
          placeholder="Search title or INC reference"
          aria-label="Search incidents"
          className="w-full rounded-md border border-ink-200 bg-white px-3 py-1.5 text-sm placeholder:text-ink-400 focus:border-signal-500 focus:ring-1 focus:ring-signal-500 sm:w-64"
        />
        <select
          value={statusFilter}
          onChange={(event) => {
            setPage(1);
            setStatusFilter(event.target.value);
          }}
          aria-label="Filter by status"
          className="rounded-md border border-ink-200 bg-white px-2.5 py-1.5 text-sm capitalize text-ink-800"
        >
          <option value="">All statuses</option>
          {STATUS_OPTIONS.map((status) => (
            <option key={status} value={status}>
              {status.replace(/_/g, " ")}
            </option>
          ))}
        </select>
        <select
          value={severityFilter}
          onChange={(event) => {
            setPage(1);
            setSeverityFilter(event.target.value);
          }}
          aria-label="Filter by severity"
          className="rounded-md border border-ink-200 bg-white px-2.5 py-1.5 text-sm uppercase text-ink-800"
        >
          <option value="">All severities</option>
          {SEVERITY_OPTIONS.map((severity) => (
            <option key={severity} value={severity}>
              {severity}
            </option>
          ))}
        </select>
        {filtersActive ? (
          <button
            type="button"
            className="text-xs font-medium text-signal-700 hover:underline"
            onClick={() => {
              setStatusFilter("");
              setSeverityFilter("");
              setSearch("");
              setPage(1);
            }}
          >
            Clear filters
          </button>
        ) : null}
      </div>

      <div className="mt-4">
        {error ? (
          <div role="alert" className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
            <p className="font-medium">The incidents list could not be loaded.</p>
            <p className="mt-1 text-red-700">{error}</p>
            <button type="button" onClick={() => void load()} className="mt-2 font-medium underline">
              Try again
            </button>
          </div>
        ) : loading ? (
          <Spinner label="Loading incidents" />
        ) : data && data.items.length === 0 ? (
          <EmptyState
            title={filtersActive ? "No incidents match these filters" : "No incidents yet"}
            body={
              filtersActive ? (
                "Adjust or clear the filters to see the rest of this organization's incidents."
              ) : (
                <>
                  This organization has no incidents recorded. In this phase an incident is opened
                  through the API (<code className="font-mono text-xs">POST /api/v1/incidents</code>);
                  automatic alert ingestion from CloudWatch and Prometheus lands in Phase 3.
                </>
              )
            }
          />
        ) : data ? (
          <div className="overflow-x-auto rounded-lg border border-ink-200 bg-white">
            <table className="min-w-full divide-y divide-ink-100 text-sm">
              <thead className="bg-ink-50/70 text-left text-xs uppercase tracking-wide text-ink-500">
                <tr>
                  <th scope="col" className="hidden px-4 py-2 font-medium sm:table-cell">Reference</th>
                  <th scope="col" className="px-4 py-2 font-medium">Title</th>
                  <th scope="col" className="px-4 py-2 font-medium">Severity</th>
                  <th scope="col" className="px-4 py-2 font-medium">Status</th>
                  <th scope="col" className="hidden px-4 py-2 font-medium sm:table-cell">Source</th>
                  <th scope="col" className="hidden px-4 py-2 font-medium sm:table-cell">Detected</th>
                  <th scope="col" className="hidden px-4 py-2 font-medium md:table-cell">Age</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ink-100">
                {data.items.map((incident) => (
                  <tr key={incident.id} className="hover:bg-ink-50/60">
                    <td className="hidden whitespace-nowrap px-4 py-2.5 font-mono text-xs text-ink-600 sm:table-cell">
                      {incident.reference}
                    </td>
                    <td className="max-w-[7.5rem] px-3 py-2.5 sm:max-w-md sm:px-4">
                      <span className="mb-0.5 block font-mono text-[11px] text-ink-400 sm:hidden">
                        {incident.reference}
                      </span>
                      <Link to={`/incidents/${incident.id}`} className="block truncate font-medium text-ink-900 hover:text-signal-700 hover:underline">{incident.title}</Link>
                      {incident.description ? (
                        <span className="mt-0.5 block truncate text-xs text-ink-500">
                          {incident.description}
                        </span>
                      ) : null}
                    </td>
                    <td className="px-4 py-2.5">
                      <SeverityBadge severity={incident.severity} />
                    </td>
                    <td className="px-4 py-2.5">
                      <StatusBadge status={incident.status} />
                    </td>
                    <td className="hidden whitespace-nowrap px-4 py-2.5 text-xs text-ink-600 sm:table-cell">
                      {SOURCE_LABELS[incident.source] ?? incident.source}
                    </td>
                    <td className="hidden whitespace-nowrap px-4 py-2.5 text-xs text-ink-600 sm:table-cell">
                      {formatTimestamp(incident.detected_at)}
                    </td>
                    <td className="hidden whitespace-nowrap px-4 py-2.5 text-xs text-ink-400 md:table-cell">
                      {relativeAge(incident.detected_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="flex items-center justify-between border-t border-ink-100 px-4 py-2.5 text-xs text-ink-500">
              <span>
                Showing {(data.page - 1) * data.page_size + 1}–
                {(data.page - 1) * data.page_size + data.items.length} of {data.total}
              </span>
              <span className="flex items-center gap-2">
                <button
                  type="button"
                  className="rounded border border-ink-200 px-2 py-1 disabled:opacity-40"
                  disabled={data.page <= 1}
                  onClick={() => setPage((current) => Math.max(1, current - 1))}
                >
                  Previous
                </button>
                <span className="font-mono">
                  {data.page}/{Math.max(1, data.pages)}
                </span>
                <button
                  type="button"
                  className="rounded border border-ink-200 px-2 py-1 disabled:opacity-40"
                  disabled={data.page >= data.pages}
                  onClick={() => setPage((current) => current + 1)}
                >
                  Next
                </button>
              </span>
            </div>
          </div>
        ) : null}
      </div>
    </div>
  );
}
