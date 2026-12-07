import { useState } from "react";
import { api } from "../api/client";
import { usePolling } from "../hooks/usePolling";
import { Card } from "../components/Card";
import { StatusBadge } from "../components/StatusBadge";
import type { Task, TaskSummary } from "../types";
import { TaskDetail } from "./TaskDetail";

const EXAMPLES = [
  "Capture the document and extract the student information.",
  "Read the student document and search the website for the college.",
  "Capture the student document, extract the student's name, roll number, college and branch, then enter the information into the mobile student registration form and verify the submission.",
];

export function TasksPage() {
  const [request, setRequest] = useState("");
  const [running, setRunning] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [selected, setSelected] = useState<Task | null>(null);
  const { data: tasks, error } = usePolling<TaskSummary[]>(() => api.tasks(), 3000);

  async function execute() {
    if (!request.trim()) return;
    setRunning(true);
    setSubmitError(null);
    try {
      const result = await api.createTask(request.trim());
      setSelected(result);
      setRequest("");
    } catch (e: any) {
      setSubmitError(e?.message || "Failed to submit task");
    } finally {
      setRunning(false);
    }
  }

  async function selectTask(id: string) {
    setSubmitError(null);
    try {
      setSelected(await api.task(id));
    } catch (e: any) {
      setSubmitError(e?.message || "Failed to load task details");
    }
  }

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
      <div className="space-y-6">
        <Card title="Task Console">
          <textarea
            className="w-full resize-none rounded-lg border border-white/10 bg-black/30 p-3 text-sm outline-none focus:border-indigo-500"
            rows={3}
            placeholder="Enter task..."
            value={request}
            onChange={(e) => setRequest(e.target.value)}
          />
          <div className="mt-2 flex flex-wrap gap-2">
            {EXAMPLES.map((ex) => (
              <button
                key={ex}
                onClick={() => setRequest(ex)}
                className="rounded-full border border-white/10 px-2.5 py-1 text-xs text-slate-400 hover:border-indigo-500 hover:text-indigo-300"
              >
                {ex.length > 40 ? ex.slice(0, 40) + "…" : ex}
              </button>
            ))}
          </div>
          {submitError && <div className="mt-2 text-xs text-red-400">{submitError}</div>}
          <button
            onClick={execute}
            disabled={running || !request.trim()}
            className="mt-3 w-full rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            {running ? "Submitting…" : "Execute Task"}
          </button>
        </Card>

        <Card title="Recent Tasks">
          <div className="space-y-2">
            {(tasks ?? []).map((t) => (
              <button
                key={t.id}
                onClick={() => selectTask(t.id)}
                className="flex w-full items-center justify-between rounded-lg border border-white/10 px-3 py-2 text-left hover:border-indigo-500/50"
              >
                <div className="truncate pr-2 text-sm">{t.user_request}</div>
                <StatusBadge status={t.status} />
              </button>
            ))}
            {error && <div className="text-sm text-red-400">Failed to load tasks: {error}</div>}
            {!tasks && !error && (
              <div className="text-sm text-slate-500">Loading tasks…</div>
            )}
            {tasks && tasks.length === 0 && !error && (
              <div className="text-sm text-slate-500">No tasks yet — run one above.</div>
            )}
          </div>
        </Card>
      </div>

      <div>
        {selected ? (
          <TaskDetail key={selected.id} taskId={selected.id} initial={selected} onSelectTask={(t) => setSelected(t)} />
        ) : (
          <Card title="Live Execution">
            <div className="text-sm text-slate-500">Run or select a task to see its live execution monitor.</div>
          </Card>
        )}
      </div>
    </div>
  );
}
