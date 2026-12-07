import { api } from "../api/client";
import { usePolling } from "../hooks/usePolling";
import { Card } from "../components/Card";
import { StatusBadge } from "../components/StatusBadge";
import type { Agent } from "../types";

export function AgentsPage() {
  const { data: agents, error: agentsError } = usePolling<Agent[]>(() => api.agents(), 3000);
  const { data: devices } = usePolling<{ devices: string[]; mode: string }>(() => api.mobileDevices(), 5000);

  return (
    <div className="space-y-6">
      {agentsError && (
        <div className="rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-2 text-sm text-red-300">
          Failed to load agents: {agentsError}
        </div>
      )}
      {!agents && !agentsError && (
        <div className="text-sm text-slate-400">Loading agents…</div>
      )}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
        {(agents ?? []).map((a) => (
          <Card key={a.id}>
            <div className="mb-2 flex items-center justify-between">
              <div className="font-semibold capitalize">{a.type} Agent</div>
              <StatusBadge status={a.status} />
            </div>
            <div className="space-y-1 text-sm text-slate-400">
              <div>Name: <span className="text-slate-200">{a.name}</span></div>
              <div>Capabilities: <span className="text-slate-200">{a.capabilities.join(", ") || "—"}</span></div>
              <div>Current task: <span className="text-slate-200">{a.current_task ?? "idle"}</span></div>
              <div>Last seen: <span className="text-slate-200">{new Date(a.last_seen).toLocaleTimeString()}</span></div>
              {a.device_mode && (
                <div>
                  Mode:{" "}
                  <span className={a.device_mode === "real" ? "text-emerald-400 font-semibold" : "text-amber-400 font-semibold"}>
                    {a.device_mode === "real" ? "REAL" : a.device_mode === "simulator" ? "SIMULATOR" : "DEMO"}
                  </span>
                </div>
              )}
              {a.device_info && Object.keys(a.device_info).length > 0 && (
                <div className="mt-1 rounded border border-white/5 bg-white/[0.02] px-2 py-1 text-xs">
                  {Object.entries(a.device_info).map(([k, v]) => (
                    <div key={k}>{k}: <span className="text-slate-200">{String(v)}</span></div>
                  ))}
                </div>
              )}
              {a.type === "mobile" && (
                <div>Connection: <span className="text-slate-200">{devices?.mode === "real" ? "ADB (real device)" : "Simulator"}</span></div>
              )}
            </div>
          </Card>
        ))}
        {!agentsError && agents && agents.length === 0 && (
          <div className="text-sm text-slate-500">No agents reporting yet — is the backend running?</div>
        )}
      </div>
    </div>
  );
}
