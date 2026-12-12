import { Link } from "react-router-dom";

export function NotFoundPage() {
  return (
    <div className="grid min-h-full place-items-center px-4">
      <div className="text-center">
        <p className="font-mono text-sm text-ink-400">404</p>
        <h1 className="mt-2 text-lg font-semibold text-ink-900">That page does not exist</h1>
        <Link to="/incidents" className="mt-4 inline-block text-sm font-medium text-signal-700 hover:underline">
          Back to incidents
        </Link>
      </div>
    </div>
  );
}
