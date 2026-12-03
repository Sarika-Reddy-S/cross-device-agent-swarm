import { useState } from "react";
import { Overview } from "./pages/Overview";
import { AgentsPage } from "./pages/Agents";
import { TasksPage } from "./pages/Tasks";
import { LogsPage } from "./pages/Logs";
import { AnalyticsPage } from "./pages/Analytics";

type Tab = "overview" | "tasks" | "agents" | "analytics" | "logs";

const TABS: { id: Tab; label: string }[] = [
  { id: "overview", label: "Overview" },
  { id: "tasks", label: "Tasks" },
  { id: "agents", label: "Agents" },
  { id: "analytics", label: "Analytics" },
  { id: "logs", label: "Logs" },
];

export default function App() {
  const [tab, setTab] = useState<Tab>("overview");

  return (
    <div className="min-h-screen bg-[#0b0f17] text-slate-100">
      <header className="border-b border-white/10 px-6 py-4">
        <h1 className="text-lg font-bold">Cross-Device Autonomous Agent Swarm</h1>
        <p className="text-xs text-slate-500">Local multi-agent control center — Master · Camera · Laptop · Mobile</p>
      </header>

      <nav className="flex gap-1 border-b border-white/10 px-6">
        {TABS.map((t) => (
          <button
            key={t.id}
            onClick={() => setTab(t.id)}
            className={`px-3 py-2.5 text-sm font-medium transition ${
              tab === t.id
                ? "border-b-2 border-indigo-500 text-white"
                : "text-slate-500 hover:text-slate-300"
            }`}
          >
            {t.label}
          </button>
        ))}
      </nav>

      <main className="mx-auto max-w-6xl px-6 py-6">
        {tab === "overview" && <Overview />}
        {tab === "tasks" && <TasksPage />}
        {tab === "agents" && <AgentsPage />}
        {tab === "analytics" && <AnalyticsPage />}
        {tab === "logs" && <LogsPage />}
      </main>
    </div>
  );
}
