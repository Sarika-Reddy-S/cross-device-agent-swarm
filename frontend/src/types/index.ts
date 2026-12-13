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

export interface ExecutionModes {
  camera?: string | null;
  ocr?: string | null;
  mobile?: string | null;
}

export interface Task {
  id: string;
  user_request: string;
  objective: string | null;
  status: string;
  result: Record<string, unknown> | null;
  error: string | null;
  created_at: string | null;
  updated_at: string | null;
  completed_at: string | null;
  subtasks: Subtask[];
  extracted_fields?: Record<string, string>;
  mobile_payload?: Record<string, unknown> | null;
  mobile_form_state?: Record<string, string> | null;
  verification_result?: Record<string, unknown> | null;
  screenshots?: string[];
  execution_modes?: ExecutionModes;
}

export interface TaskSummary {
  id: string;
  user_request: string;
  status: string;
  created_at: string | null;
}

export interface HardwareDevice {
  mode: string;
  status: string;
  device?: string;
  browser?: string;
  connection?: string;
  adb_available?: boolean;
  devices?: string[];
  device_info?: Record<string, any> | null;
  info?: Record<string, any> | null;
}

export interface HardwareStatus {
  camera: HardwareDevice;
  desktop: HardwareDevice;
  mobile: HardwareDevice;
  mqtt: HardwareDevice;
  master: HardwareDevice;
}

export interface OcrMetrics {
  confidence: number | null;
  engine: string | null;
  ocr_mode: string | null;
}

export interface SystemStatus {
  app_env: string;
  deployment_mode?: string;
  demo_mode: boolean;
  mqtt: { connected: boolean; mode: string; host?: string; port?: number; strict?: boolean };
  ai_provider: string;
  ai_model?: string;
  ai_provider_reason?: string | null;
  vision_provider: string;
  vision_model?: string;
  vision_provider_reason?: string | null;
  ocr?: { tesseract_available: boolean; languages: string[] };
  database: string;
  metrics: {
    total_actions: number;
    completed: number;
    failed: number;
    success_rate: number;
    avg_latency_ms: number;
    last_ocr?: OcrMetrics | null;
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
