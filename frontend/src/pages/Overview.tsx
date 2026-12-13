import { api } from "../api/client";
import { usePolling } from "../hooks/usePolling";
import { Card } from "../components/Card";
import { StatusBadge } from "../components/StatusBadge";
import type { Agent, SystemStatus, HardwareStatus } from "../types";

const MODE_ICON: Record<string, string> = {
  real: "🟢",
  demo: "🟡",
  simulator: "🟡",
  connected: "🟢",
  mosquitto: "🟢",
  "fallback-inprocess": "🟡",
  disconnected: "🔴",
};

function HardwareCard({ title, hw }: { title: string; hw?: { mode: string; status: string; device?: string; browser?: string; connection?: string; device_info?: Record<string, any> | null } }) {
  if (!hw) return null;
  const icon = MODE_ICON[hw.mode] || "⚪";
  return (
    <Card>
      <div className="mb-1 text-xs font-bold uppercase tracking-wide text-slate-500">{title}</div>
      <div className="flex items-center gap-2">
        <span className="text-lg">{icon}</span>
        <span className="font-semibold uppercase">
          {hw.mode === "real" ? "REAL" : hw.mode === "simulator" ? "SIMULATOR" : hw.mode === "connected" || hw.mode === "mosquitto" ? "CONNECTED" : hw.mode === "fallback-inprocess" ? "IN-PROCESS" : "DEMO"}
        </span>
      </div>
      <div className="mt-1 space-y-0.5 text-xs text-slate-400">
        {hw.device && <div>Device: <span className="text-slate-200">{hw.device}</span></div>}
        {hw.browser && <div>Browser: <span className="text-slate-200">{hw.browser}</span></div>}
        {hw.connection && hw.connection !== "N/A" && <div>Connection: <span className="text-slate-200">{hw.connection}</span></div>}
        <div>Status: <span className="text-slate-200">{hw.status}</span></div>
        {hw.device_info && Object.keys(hw.device_info).length > 0 && (
          <div className="mt-1">
            {Object.entries(hw.device_info).map(([k, v]) => (
              <div key={k}>{k}: <span className="text-slate-200">{String(v)}</span></div>
            ))}
          </div>
        )}
      </div>
    </Card>
  );
}

export function Overview() {
  const { data: status, error: statusError } = usePolling<SystemStatus>(() => api.systemStatus(), 4000);
  const { data: agents, error: agentsError } = usePolling<Agent[]>(() => api.agents(), 4000);
  const { data: hardware, error: hardwareError } = usePolling<HardwareStatus>(() => api.hardwareStatus(), 5000);

  const pollError = statusError || agentsError || hardwareError;

  return (
    <div className="space-y-6">
      {pollError && (
        <div className="rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-2 text-sm text-red-300">
          Backend unreachable or returning errors: {pollError}
        </div>
      )}

      {!status && !statusError && (
        <div className="rounded-lg border border-white/10 bg-white/[0.02] px-4 py-2 text-sm text-slate-400">
          Loading system status…
        </div>
      )}

      {status?.demo_mode && (
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-2 text-sm font-semibold text-amber-300">
          DEMO MODE — camera, vision, and mobile actions are simulated where real hardware/models are unavailable.
        </div>
      )}

      {status && !status.demo_mode && (
        <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-4 py-2 text-sm font-semibold text-emerald-300">
          REAL DEVICE MODE — hardware auto-detection is active. Real devices are used when available, demo fallback when not.
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <HardwareCard title="CAMERA" hw={hardware?.camera} />
        <HardwareCard title="DESKTOP" hw={hardware?.desktop} />
        <HardwareCard title="MOBILE" hw={hardware?.mobile} />
        <HardwareCard title="MQTT" hw={hardware?.mqtt} />
        <HardwareCard title="MASTER" hw={hardware?.master} />
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card title="MQTT">
          <div className="text-lg font-semibold">
            {status ? (status.mqtt.connected ? "Connected" : "Disconnected") : "—"}
          </div>
          <div className="text-xs text-slate-500">mode: {status?.mqtt.mode ?? "—"}</div>
        </Card>
        <Card title="AI Provider">
          <div className="text-lg font-semibold capitalize">{status?.ai_provider ?? "—"}</div>
          <div className="text-xs text-slate-500">
            {status?.ai_provider === "mock"
              ? `Reason: ${status.ai_provider_reason || "local model unavailable"}`
              : status?.ai_provider
              ? `Model: ${status.ai_model || "ollama"}`
              : "Loading…"}
          </div>
        </Card>
        <Card title="Vision Provider">
          <div className="text-lg font-semibold capitalize">{status?.vision_provider ?? "—"}</div>
          <div className="text-xs text-slate-500">
            {status?.vision_provider === "mock"
              ? `Reason: ${status.vision_provider_reason || "vision model unavailable"}`
              : status?.vision_provider
              ? `Model: ${status.vision_model || "llava"}`
              : "Loading…"}
          </div>
        </Card>
        <Card title="Database">
          <div className="text-lg font-semibold capitalize">{status?.database ?? "—"}</div>
        </Card>
      </div>

      <Card title="Agents">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          {(agents ?? []).map((a) => (
            <div key={a.id} className="rounded-lg border border-white/10 px-3 py-2">
              <div className="flex items-center justify-between">
                <div>
                  <div className="font-medium capitalize">{a.type} Agent</div>
                  <div className="text-xs text-slate-500">{a.id}</div>
                </div>
                <StatusBadge status={a.status} />
              </div>
              {a.device_mode && (
                <div className="mt-1 text-xs">
                  <span className={a.device_mode === "real" ? "text-emerald-400" : "text-amber-400"}>
                    {a.device_mode === "real" ? "🟢 REAL" : `🟡 ${a.device_mode === "simulator" ? "SIMULATOR" : "DEMO"}`}
                  </span>
                  {a.device_info?.browser && <span className="ml-2 text-slate-400">({a.device_info.browser})</span>}
                  {a.device_info?.device && <span className="ml-2 text-slate-400">({a.device_info.device})</span>}
                </div>
              )}
            </div>
          ))}
          {agentsError && (
            <div className="text-sm text-red-400">Failed to load agents: {agentsError}</div>
          )}
          {!agentsError && (!agents || agents.length === 0) && (
            <div className="text-sm text-slate-500">No agents reporting yet.</div>
          )}
        </div>
      </Card>

      <Card title="Performance">
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
          <Metric label="Total Actions" value={status?.metrics.total_actions ?? 0} />
          <Metric label="Success Rate" value={`${Math.round((status?.metrics.success_rate ?? 0) * 100)}%`} />
          <Metric label="Avg Latency" value={`${status?.metrics.avg_latency_ms ?? 0} ms`} />
          <Metric label="Failed" value={status?.metrics.failed ?? 0} />
        </div>
      </Card>
    </div>
  );
}

function Metric({ label, value }: { label: string; value: string | number }) {
  return (
    <div>
      <div className="text-2xl font-bold">{value}</div>
      <div className="text-xs text-slate-500">{label}</div>
    </div>
  );
}
