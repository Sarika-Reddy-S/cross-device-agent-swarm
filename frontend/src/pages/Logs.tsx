import { api } from "../api/client";
import { usePolling } from "../hooks/usePolling";
import { Card } from "../components/Card";
import type { LogEntry } from "../types";

const LEVEL_COLOR: Record<string, string> = {
  INFO: "text-slate-400",
  WARN: "text-amber-400",
  ERROR: "text-red-400",
};

export function LogsPage() {
  const { data: logs } = usePolling<LogEntry[]>(() => api.logs(200), 3000);

  return (
    <Card title="System Logs">
      <div className="max-h-[70vh] space-y-1 overflow-y-auto font-mono text-xs">
        {(logs ?? []).map((l) => (
          <div key={l.id}>
            <span className="text-slate-600">{new Date(l.timestamp).toLocaleTimeString()}</span>{" "}
            <span className={LEVEL_COLOR[l.level] ?? "text-slate-400"}>{l.level}</span>{" "}
            <span className="text-indigo-300">{(l.agent ?? "system").toUpperCase()}</span>{" "}
            <span className="text-slate-300">{l.message}</span>
          </div>
        ))}
        {(!logs || logs.length === 0) && <div className="text-slate-500">No log entries yet.</div>}
      </div>
    </Card>
  );
}
