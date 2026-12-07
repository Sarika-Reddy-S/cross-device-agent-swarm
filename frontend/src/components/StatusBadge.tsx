const COLORS: Record<string, string> = {
  online: "bg-emerald-500/15 text-emerald-400 border-emerald-500/30",
  READY: "bg-emerald-500/15 text-emerald-400 border-emerald-500/30",
  LIVE: "bg-emerald-500/15 text-emerald-400 border-emerald-500/30",
  completed: "bg-emerald-500/15 text-emerald-400 border-emerald-500/30",
  COMPLETED: "bg-emerald-500/15 text-emerald-400 border-emerald-500/30",
  busy: "bg-amber-500/15 text-amber-400 border-amber-500/30",
  BUSY: "bg-amber-500/15 text-amber-400 border-amber-500/30",
  RUNNING: "bg-amber-500/15 text-amber-400 border-amber-500/30",
  PLANNING: "bg-amber-500/15 text-amber-400 border-amber-500/30",
  VERIFYING: "bg-amber-500/15 text-amber-400 border-amber-500/30",
  CONNECTING: "bg-amber-500/15 text-amber-400 border-amber-500/30",
  DEMO: "bg-amber-500/15 text-amber-400 border-amber-500/30",
  SIMULATOR: "bg-amber-500/15 text-amber-400 border-amber-500/30",
  RETRYING: "bg-orange-500/15 text-orange-400 border-orange-500/30",
  RECONNECTING: "bg-orange-500/15 text-orange-400 border-orange-500/30",
  offline: "bg-slate-500/15 text-slate-400 border-slate-500/30",
  OFFLINE: "bg-slate-500/15 text-slate-400 border-slate-500/30",
  CREATED: "bg-slate-500/15 text-slate-400 border-slate-500/30",
  PENDING: "bg-slate-500/15 text-slate-400 border-slate-500/30",
  failed: "bg-red-500/15 text-red-400 border-red-500/30",
  FAILED: "bg-red-500/15 text-red-400 border-red-500/30",
  ERROR: "bg-red-500/15 text-red-400 border-red-500/30",
  BLOCKED: "bg-red-500/15 text-red-400 border-red-500/30",
  CANCELLED: "bg-slate-500/15 text-slate-400 border-slate-500/30",
};

export function StatusBadge({ status }: { status: string }) {
  const cls = COLORS[status] || "bg-slate-500/15 text-slate-400 border-slate-500/30";
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium ${cls}`}>
      <span className="h-1.5 w-1.5 rounded-full bg-current" />
      {status}
    </span>
  );
}
