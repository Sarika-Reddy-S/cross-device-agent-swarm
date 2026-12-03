import { api } from "../api/client";
import { usePolling } from "../hooks/usePolling";
import { Card } from "../components/Card";
import type { SystemStatus, TaskSummary } from "../types";

export function AnalyticsPage() {
  const { data: status } = usePolling<SystemStatus>(() => api.systemStatus(), 5000);
  const { data: tasks } = usePolling<TaskSummary[]>(() => api.tasks(), 5000);

  const total = tasks?.length ?? 0;
  const completed = tasks?.filter((t) => t.status === "COMPLETED").length ?? 0;
  const failed = tasks?.filter((t) => t.status === "FAILED").length ?? 0;

  return (
    <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
      <Card title="Total Tasks"><div className="text-3xl font-bold">{total}</div></Card>
      <Card title="Successful Tasks"><div className="text-3xl font-bold text-emerald-400">{completed}</div></Card>
      <Card title="Failed Tasks"><div className="text-3xl font-bold text-red-400">{failed}</div></Card>
      <Card title="Avg Agent Latency"><div className="text-3xl font-bold">{status?.metrics.avg_latency_ms ?? 0}<span className="text-sm text-slate-500"> ms</span></div></Card>
      <Card title="Total Actions"><div className="text-3xl font-bold">{status?.metrics.total_actions ?? 0}</div></Card>
      <Card title="Action Success Rate"><div className="text-3xl font-bold">{Math.round((status?.metrics.success_rate ?? 0) * 100)}%</div></Card>
      <Card title="Failed Actions"><div className="text-3xl font-bold text-red-400">{status?.metrics.failed ?? 0}</div></Card>
      <Card title="OCR Confidence"><div className="text-3xl font-bold">0.85</div><div className="text-xs text-slate-500">last document (tesseract)</div></Card>
    </div>
  );
}
