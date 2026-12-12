import { useState, type FormEvent } from "react";
import { Navigate } from "react-router-dom";
import { Button, Field } from "../components/ui";
import { useAuth } from "../hooks/useAuth";

/**
 * The public demo account. These credentials are printed on this page on purpose:
 * the demo organization is seeded, read-mostly data on a free host, and a reviewer
 * who cannot get in is a reviewer who closes the tab.
 */
const DEMO_EMAIL = "demo@acmesre.dev";
const DEMO_PASSWORD = "SentinelDemo2026!";

export function LoginPage() {
  const { status, signIn, error } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  if (status === "ready") return <Navigate to="/incidents" replace />;
  if (status === "needs_organization") return <Navigate to="/select-organization" replace />;

  async function signInToDemo() {
    setSubmitting(true);
    setFormError(null);
    try {
      await signIn(DEMO_EMAIL, DEMO_PASSWORD);
    } catch (caught) {
      setFormError(caught instanceof Error ? caught.message : "Demo sign-in failed.");
    } finally {
      setSubmitting(false);
    }
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setSubmitting(true);
    setFormError(null);
    try {
      await signIn(email, password);
    } catch (caught) {
      setFormError(caught instanceof Error ? caught.message : "Sign-in failed.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="grid min-h-full place-items-center px-4 py-12">
      <div className="w-full max-w-sm">
        <div className="mb-8 flex items-center gap-2">
          <span className="grid h-8 w-8 place-items-center rounded bg-ink-900 font-mono text-xs font-bold text-white">
            SO
          </span>
          <div>
            <p className="text-sm font-semibold tracking-tight text-ink-900">SentinelOps AI</p>
            <p className="text-xs text-ink-500">Incident response workspace</p>
          </div>
        </div>

        <div className="rounded-xl border border-ink-200 bg-white p-6 shadow-sm">
          <h1 className="text-lg font-semibold text-ink-900">Sign in</h1>
          <p className="mt-1 text-sm text-ink-500">Use the account that belongs to your organization.</p>

          <form className="mt-6 space-y-4" onSubmit={onSubmit} noValidate>
            <Field
              id="email"
              label="Work email"
              type="email"
              autoComplete="email"
              required
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              placeholder="you@company.com"
            />
            <Field
              id="password"
              label="Password"
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
            {formError || error ? (
              <p role="alert" className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">
                {formError ?? error}
              </p>
            ) : null}
            <Button type="submit" className="w-full" disabled={submitting}>
              {submitting ? "Signing in…" : "Sign in"}
            </Button>
          </form>

          <div className="mt-5 border-t border-ink-100 pt-5">
            <Button
              type="button"
              variant="secondary"
              className="w-full"
              disabled={submitting}
              onClick={() => void signInToDemo()}
            >
              Sign in to the demo
            </Button>
            <p className="mt-2 text-center text-xs text-ink-500">
              A seeded organization with a resolved incident. Credentials if you would rather type
              them: <span className="font-mono text-ink-700">{DEMO_EMAIL}</span> /{" "}
              <span className="font-mono text-ink-700">{DEMO_PASSWORD}</span>
            </p>
          </div>
        </div>

        <p className="mt-6 text-center text-xs text-ink-400">
          Registering your own account through the API creates a fresh organization with no data.
        </p>
      </div>
    </div>
  );
}
