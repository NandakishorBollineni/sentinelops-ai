import { useState } from "react";
import { Navigate, useNavigate } from "react-router-dom";
import { Button, EmptyState } from "../components/ui";
import { useAuth } from "../hooks/useAuth";

export function OrganizationSelectPage() {
  const { me, status, chooseOrganization } = useAuth();
  const navigate = useNavigate();
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  if (status === "anonymous") return <Navigate to="/login" replace />;
  if (status === "ready") return <Navigate to="/incidents" replace />;

  const memberships = me?.memberships ?? [];

  async function choose(id: string) {
    setBusyId(id);
    setError(null);
    try {
      await chooseOrganization(id);
      navigate("/incidents");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Could not open that organization.");
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="mx-auto max-w-2xl px-4 py-16">
      <h1 className="text-xl font-semibold text-ink-900">Choose an organization</h1>
      <p className="mt-1 text-sm text-ink-500">
        Your token is scoped to one organization at a time. Everything you see afterwards is
        limited to it.
      </p>

      {error ? (
        <p role="alert" className="mt-4 rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">
          {error}
        </p>
      ) : null}

      <div className="mt-6 space-y-2">
        {memberships.length === 0 ? (
          <EmptyState
            title="No organizations yet"
            body="This account is not a member of any organization. Register an organization through the API, then reload."
          />
        ) : (
          memberships.map((membership) => (
            <button
              key={membership.organization_id}
              type="button"
              onClick={() => void choose(membership.organization_id)}
              disabled={busyId !== null}
              className="flex w-full items-center justify-between rounded-lg border border-ink-200 bg-white px-4 py-3 text-left transition-colors hover:border-signal-300 hover:bg-signal-50 disabled:opacity-60"
            >
              <span>
                <span className="block text-sm font-medium text-ink-900">
                  {membership.organization_name}
                </span>
                <span className="block font-mono text-xs text-ink-400">{membership.organization_slug}</span>
              </span>
              <span className="text-xs uppercase tracking-wide text-ink-500">{membership.role}</span>
            </button>
          ))
        )}
      </div>

      {busyId ? (
        <p className="mt-4 text-sm text-ink-500" role="status">
          <Button variant="ghost" disabled>
            Opening…
          </Button>
        </p>
      ) : null}
    </div>
  );
}
