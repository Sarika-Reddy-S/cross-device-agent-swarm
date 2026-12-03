export interface Agent {
  id: string;
  name: string;
  type: string;
  status: string;
  capabilities: string[];
  current_task: string | null;
  last_seen: string;
  device_mode?: string;
  device_info?: Record<string, any>;
}

export interface Subtask {
  id: string;
  agent: string;
  action: string;
  status: string;
  depends_on: string[];
  input: any;
  output: any;
  error: string | null;
  retry_count: string;
}

export interface Task {
  id: string;
  user_request: string;
  objective: string | null;
  status: string;
  result: any;
  error: string | null;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
  subtasks: Subtask[];
}

export interface TaskSummary {
  id: string;
  user_request: string;
  status: string;
  created_at: string;
}

export interface HardwareDevice {
  mode: string;
  status: string;
  device?: string;
  browser?: string;
  connection?: string;
  adb_available?: boolean;
  devices?: string[];
  device_info?: Record<string, any>;
  info?: Record<string, any>;
}

export interface HardwareStatus {
  camera: HardwareDevice;
  desktop: HardwareDevice;
  mobile: HardwareDevice;
  mqtt: HardwareDevice;
  master: HardwareDevice;
}

export interface SystemStatus {
  app_env: string;
  demo_mode: boolean;
  mqtt: { connected: boolean; mode: string };
  ai_provider: string;
  vision_provider: string;
  database: string;
  metrics: {
    total_actions: number;
    completed: number;
    failed: number;
    success_rate: number;
    avg_latency_ms: number;
  };
  hardware?: HardwareStatus;
}

export interface LogEntry {
  id: number;
  task_id: string | null;
  agent: string | null;
  level: string;
  event_type: string | null;
  message: string;
  timestamp: string;
}
