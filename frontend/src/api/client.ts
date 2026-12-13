const BASE_URL = import.meta.env.VITE_API_URL || "http://localhost:8000";

async function req<T>(path: string, options?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE_URL}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(`${res.status} ${res.statusText}: ${text}`);
  }
  return res.json();
}

export const api = {
  health: () => req<{ status: string }>("/health"),
  systemStatus: () => req<import("../types").SystemStatus>("/system/status"),
  hardwareStatus: () => req<import("../types").HardwareStatus>("/system/hardware"),
  agents: () => req<import("../types").Agent[]>("/agents"),
  agent: (id: string) => req<import("../types").Agent>(`/agents/${id}`),
  tasks: () => req<import("../types").TaskSummary[]>("/tasks"),
  task: (id: string) => req<import("../types").Task>(`/tasks/${id}`),
  createTask: (request: string) =>
    req<import("../types").Task>("/tasks", { method: "POST", body: JSON.stringify({ request }) }),
  cancelTask: (id: string) => req<import("../types").Task>(`/tasks/${id}/cancel`, { method: "POST" }),
  retryTask: (id: string) => req<import("../types").Task>(`/tasks/${id}/retry`, { method: "POST" }),
  taskEvents: (id: string) => req<any[]>(`/tasks/${id}/events`),
  logs: (limit = 100) => req<import("../types").LogEntry[]>(`/logs?limit=${limit}`),
  mobileDevices: () => req<{ devices: string[]; mode: string }>("/mobile/devices"),
  simulatorState: () => req<any>("/mobile/simulator/state"),
  cameraStatus: () => req<any>("/camera/status"),
  laptopStatus: () => req<any>("/laptop/status"),
  screenshotUrl: (filename: string) => `${BASE_URL}/screenshots/${encodeURIComponent(filename)}`,
};

export function wsUrl(taskId: string): string {
  const base = BASE_URL.replace(/^http/, "ws");
  return `${base}/ws/tasks/${taskId}`;
}
