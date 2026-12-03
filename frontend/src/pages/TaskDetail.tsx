import { useEffect, useMemo, useRef, useState } from "react";
import { api, wsUrl } from "../api/client";
import { Card } from "../components/Card";
import { StatusBadge } from "../components/StatusBadge";
import type { Task, Subtask } from "../types";

type LiveEvent = {
  agent?: string;
  message?: string;
  event_type?: string;
  timestamp?: string;
  level?: string;
};

function modeLabel(mode?: string | null) {
  if (!mode) return "UNKNOWN";
  const m = mode.toLowerCase();
  if (m === "real" || m === "tesseract") return "REAL";
  if (m === "simulator" || m === "simulated") return "SIMULATOR";
  if (m === "demo" || m === "mock" || m === "sample") return "DEMO";
  if (m === "error") return "ERROR";
  return mode.toUpperCase();
}

export function TaskDetail({ taskId, initial }: { taskId: string; initial?: Task }) {
  const [task, setTask] = useState<Task | null>(initial ?? null);
  const [selectedSub, setSelectedSub] = useState<Subtask | null>(null);
  const [liveEvents, setLiveEvents] = useState<LiveEvent[]>([]);
  const [wsState, setWsState] = useState<"CONNECTING" | "LIVE" | "RECONNECTING">("CONNECTING");
  const taskIdRef = useRef(taskId);
  taskIdRef.current = taskId;

  useEffect(() => {
    let cancelled = false;
    let ws: WebSocket | null = null;
    let reconnectTimer: number | null = null;
    let attempt = 0;

    async function refreshFromApi() {
      try {
        const t = await api.task(taskId);
        if (!cancelled) setTask(t as Task);
        const events = await api.taskEvents(taskId);
        if (!cancelled && Array.isArray(events)) {
          setLiveEvents(events);
        }
      } catch {
        /* ignore — WS snapshot is the other source of truth */
      }
    }

    function applyPayload(payload: any) {
      if (payload?.task) setTask(payload.task as Task);
      if (Array.isArray(payload?.events)) {
        setLiveEvents(payload.events);
        return;
      }
      if (payload?.type === "event" || payload?.message) {
        setLiveEvents((prev) => {
          const next = [...prev, payload];
          return next.slice(-200);
        });
      }
    }

    function connect() {
      if (cancelled) return;
      setWsState(attempt === 0 ? "CONNECTING" : "RECONNECTING");
      ws = new WebSocket(wsUrl(taskId));
      ws.onopen = () => {
        attempt = 0;
        if (!cancelled) setWsState("LIVE");
      };
      ws.onmessage = (ev) => {
        try {
          applyPayload(JSON.parse(ev.data));
        } catch {
          /* ignore malformed frames */
        }
      };
      ws.onclose = () => {
        if (cancelled) return;
        setWsState("RECONNECTING");
        refreshFromApi();
        const delay = Math.min(8000, 500 * 2 ** Math.min(attempt, 4));
        attempt += 1;
        reconnectTimer = window.setTimeout(connect, delay);
      };
      ws.onerror = () => {
        ws?.close();
      };
    }

    refreshFromApi();
    connect();
    const interval = window.setInterval(refreshFromApi, 2500);

    return () => {
      cancelled = true;
      window.clearInterval(interval);
      if (reconnectTimer != null) window.clearTimeout(reconnectTimer);
      if (ws) {
        ws.onclose = null;
        ws.close();
      }
    };
  }, [taskId]);

  const camera = task?.subtasks?.find((s) => s.agent === "camera");
  const fill = task?.subtasks?.find((s) => s.action === "fill_student_form");
  const verify = task?.subtasks?.find((s) => s.action === "verify_submission");
  const extracted = task?.extracted_fields || camera?.output?.fields || {};
  const modes = task?.execution_modes || {};

  const pipeline = useMemo(() => {
    if (!task) return [];
    return ["master", ...task.subtasks.map((s) => s.agent), "verifying", task.status];
  }, [task]);

  if (!task) return <Card title="Live Execution">Loading task {taskId}…</Card>;

  return (
    <div className="space-y-4">
      <Card>
        <div className="mb-2 flex items-center justify-between gap-2">
          <div className="text-sm text-slate-400">
            Task ID: <span className="font-mono text-slate-200">{task.id}</span>
          </div>
          <div className="flex items-center gap-2">
            <StatusBadge status={wsState} />
            <StatusBadge status={task.status} />
          </div>
        </div>
        <div className="text-sm">{task.user_request}</div>
        {task.error && <div className="mt-2 text-sm text-red-400">{task.error}</div>}
        <div className="mt-3 flex flex-wrap gap-2 text-xs">
          <span className="rounded border border-white/10 px-2 py-1">Camera: {modeLabel(modes.camera || camera?.output?.mode)}</span>
          <span className="rounded border border-white/10 px-2 py-1">OCR: {modeLabel(modes.ocr || camera?.output?.ocr_mode)}</span>
          <span className="rounded border border-white/10 px-2 py-1">Mobile: {modeLabel(modes.mobile || fill?.output?.mode)}</span>
        </div>
      </Card>

      <Card title="Extracted student fields">
        {Object.keys(extracted).length === 0 ? (
          <div className="text-sm text-slate-500">No extracted fields yet (or extraction failed).</div>
        ) : (
          <dl className="grid grid-cols-1 gap-2 text-sm sm:grid-cols-2">
            {["name", "roll_number", "college", "branch"].map((k) => (
              <div key={k}>
                <dt className="text-xs uppercase text-slate-500">{k}</dt>
                <dd className="font-medium text-slate-100">{extracted[k] || "—"}</dd>
              </div>
            ))}
          </dl>
        )}
      </Card>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <Card title="Payload sent to Mobile Agent">
          <pre className="overflow-x-auto rounded bg-black/40 p-2 text-xs">{JSON.stringify(task.mobile_payload || fill?.input || null, null, 2)}</pre>
        </Card>
        <Card title="Mobile form state">
          <pre className="overflow-x-auto rounded bg-black/40 p-2 text-xs">{JSON.stringify(task.mobile_form_state || fill?.output?.form_fields || null, null, 2)}</pre>
        </Card>
      </div>

      <Card title="Verification result">
        <pre className="overflow-x-auto rounded bg-black/40 p-2 text-xs">{JSON.stringify(task.verification_result || verify?.output || null, null, 2)}</pre>
      </Card>

      <Card title="Master Agent result">
        <pre className="overflow-x-auto rounded bg-black/40 p-2 text-xs">{JSON.stringify(task.result, null, 2)}</pre>
      </Card>

      <Card title="Live Agent Monitor">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          {pipeline.map((step, i) => (
            <span key={i} className="flex items-center gap-2">
              <span className="rounded-full border border-white/10 px-2 py-1 capitalize text-slate-300">{step}</span>
              {i < pipeline.length - 1 && <span className="text-slate-600">→</span>}
            </span>
          ))}
        </div>
      </Card>

      <Card title="Subtasks">
        <div className="space-y-2">
          {task.subtasks.map((s) => (
            <button
              key={s.id}
              onClick={() => setSelectedSub(s)}
              className="flex w-full items-center justify-between rounded-lg border border-white/10 px-3 py-2 text-left hover:border-indigo-500/50"
            >
              <div className="text-sm">
                <span className="capitalize text-slate-400">{s.agent}</span> · {s.action}
                {Number(s.retry_count) > 0 && (
                  <span className="ml-2 text-xs text-orange-400">retries: {s.retry_count}</span>
                )}
              </div>
              <StatusBadge status={s.status} />
            </button>
          ))}
          {task.subtasks.length === 0 && <div className="text-sm text-slate-500">Waiting for plan…</div>}
        </div>
      </Card>

      {selectedSub && (
        <Card title={`${selectedSub.agent}: ${selectedSub.action}`}>
          <div className="space-y-2 text-xs">
            <div>
              <div className="text-slate-500">Input</div>
              <pre className="overflow-x-auto rounded bg-black/40 p-2">{JSON.stringify(selectedSub.input, null, 2)}</pre>
            </div>
            <div>
              <div className="text-slate-500">Output</div>
              <pre className="overflow-x-auto rounded bg-black/40 p-2">{JSON.stringify(selectedSub.output, null, 2)}</pre>
            </div>
            {selectedSub.error && (
              <div>
                <div className="text-slate-500">Error</div>
                <pre className="overflow-x-auto rounded bg-red-500/10 p-2 text-red-300">{selectedSub.error}</pre>
              </div>
            )}
          </div>
        </Card>
      )}

      <Card title="Execution timeline">
        <div className="max-h-56 space-y-1 overflow-y-auto font-mono text-xs text-slate-400">
          {liveEvents.length === 0 && <div>No events yet.</div>}
          {liveEvents.map((e, i) => (
            <div key={i}>
              [{e.timestamp || ""}] {e.agent || "system"}: {e.message || e.event_type}
            </div>
          ))}
        </div>
      </Card>
    </div>
  );
}
