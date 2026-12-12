import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { useAuth } from "../hooks/useAuth";

const NAV = [
  { to: "/incidents", label: "Incidents", enabled: true },
  { to: "/services", label: "Services", enabled: false },
  { to: "/investigations", label: "Investigations", enabled: false },
  { to: "/approvals", label: "Approvals", enabled: false },
  { to: "/audit", label: "Audit log", enabled: false },
];

export function AppShell() {
  const { me, signOut } = useAuth();
  const navigate = useNavigate();
  const orgName = me?.memberships.find((m) => m.organization_id === me.active_organization_id);

  return (
    <div className="flex min-h-full">
      <aside className="hidden w-60 shrink-0 flex-col border-r border-ink-200 bg-white px-3 py-4 md:flex">
        <div className="px-2">
          <div className="flex items-center gap-2">
            <span className="grid h-7 w-7 place-items-center rounded bg-ink-900 font-mono text-xs font-bold text-white">
              SO
            </span>
            <span className="text-sm font-semibold tracking-tight text-ink-900">SentinelOps</span>
          </div>
          <p className="mt-3 truncate text-xs font-medium text-ink-700">{orgName?.organization_name}</p>
          <p className="text-xs text-ink-400">
            {me?.active_role ? `${me.active_role} · ` : ""}
            {orgName?.organization_slug}
          </p>
        </div>

        <nav className="mt-6 space-y-0.5" aria-label="Main">
          {NAV.map((item) =>
            item.enabled ? (
              <NavLink
                key={item.to}
                to={item.to}
                className={({ isActive }) =>
                  `block rounded-md px-2.5 py-1.5 text-sm ${
                    isActive ? "bg-ink-100 font-medium text-ink-900" : "text-ink-600 hover:bg-ink-50"
                  }`
                }
              >
                {item.label}
              </NavLink>
            ) : (
              <span
                key={item.to}
                className="flex items-center justify-between rounded-md px-2.5 py-1.5 text-sm text-ink-300"
                title="Not built yet - later phase"
              >
                {item.label}
                <span className="rounded bg-ink-50 px-1 text-[10px] uppercase tracking-wide text-ink-400">
                  soon
                </span>
              </span>
            ),
          )}
        </nav>

        <div className="mt-auto border-t border-ink-100 pt-3">
          <p className="truncate px-2 text-xs text-ink-500">{me?.user.email}</p>
          <button
            type="button"
            className="mt-1 w-full rounded-md px-2 py-1.5 text-left text-sm text-ink-600 hover:bg-ink-100 hover:text-ink-900"
            onClick={() => {
              signOut();
              navigate("/login");
            }}
          >
            Sign out
          </button>
        </div>
      </aside>

      <main className="min-w-0 flex-1">
        <Outlet />
      </main>
    </div>
  );
}
