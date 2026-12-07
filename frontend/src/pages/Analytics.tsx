import { api } from "../api/client";
import { usePolling } from "../hooks/usePolling";
import { Card } from "../components/Card";
import type { SystemStatus, TaskSummary } from "../types";

export function AnalyticsPage() {
  const { data: status, error: statusError } = usePolling<SystemStatus>(() => api.systemStatus(), 5000);
  const { data: tasks, error: tasksError } = usePolling<TaskSummary[]>(() => api.tasks(), 5000);

  const total = tasks?.length ?? 0;
  const completed = tasks?.filter((t) => t.status === "COMPLETED").length ?? 0;
  const failed = tasks?.filter((t) => t.status === "FAILED").length ?? 0;
  const lastOcr = status?.metrics.last_ocr;
  const ocrConfidence =
    lastOcr && typeof lastOcr.confidence === "number" ? lastOcr.confidence.toFixed(2) : "N/A";
  const ocrDetail = lastOcr
    ? `${lastOcr.engine || "unknown"}${lastOcr.ocr_mode ? ` (${lastOcr.ocr_mode})` : ""}`
    : "no document processed yet";
  const pollError = statusError || tasksError;

  return (
    <div className="space-y-4">
      {pollError && (
        <div className="rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-2 text-sm text-red-300">
          Failed to load analytics: {pollError}
        </div>
      )}
      {!status && !tasks && !pollError && (
        <div className="text-sm text-slate-400">Loading analytics…</div>
      )}
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <Card title="Total Tasks"><div className="text-3xl font-bold">{total}</div></Card>
        <Card title="Successful Tasks"><div className="text-3xl font-bold text-emerald-400">{completed}</div></Card>
        <Card title="Failed Tasks"><div className="text-3xl font-bold text-red-400">{failed}</div></Card>
        <Card title="Avg Agent Latency">
          <div className="text-3xl font-bold">
            {status ? status.metrics.avg_latency_ms : "—"}
            {status && <span className="text-sm text-slate-500"> ms</span>}
          </div>
        </Card>
        <Card title="Total Actions"><div className="text-3xl font-bold">{status ? status.metrics.total_actions : "—"}</div></Card>
        <Card title="Action Success Rate">
          <div className="text-3xl font-bold">
            {status ? `${Math.round(status.metrics.success_rate * 100)}%` : "—"}
          </div>
        </Card>
        <Card title="Failed Actions"><div className="text-3xl font-bold text-red-400">{status ? status.metrics.failed : "—"}</div></Card>
        <Card title="OCR Confidence">
          <div className="text-3xl font-bold">{ocrConfidence}</div>
          <div className="text-xs text-slate-500">{ocrDetail}</div>
        </Card>
      </div>
    </div>
  );
}
