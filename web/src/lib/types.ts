// The answers of the API. The source is backend/app/routers and backend/app/jobs.py.

export type User = { id: string; email: string; name: string };

export type Capabilities = {
  color: boolean;
  duplex: boolean;
  paper_sizes: string[];
  trays: string[];
};

export type Printer = {
  id: string;
  name: string;
  role: "owner" | "manage" | "print";
  online: boolean;
  enabled: boolean;
  installed: boolean;
  status: "ready" | "offline" | "error";
  status_message: string;
  capabilities: Capabilities;
  max_pages_per_job: number | null;
  daily_page_limit: number | null;
  owner_name: string;
  // Only for the owner:
  agent_id?: string;
  agent_name?: string;
  local_name?: string;
};

export type Agent = {
  id: string;
  name: string;
  online: boolean;
  last_seen_at: string | null;
};

export type Share = { id: string; email: string; role: "print" | "manage" };

export type Session = {
  id: string;
  current: boolean;
  user_agent: string;
  last_used_at: string;
};

export type PrintSettings = {
  copies: number;
  color: boolean;
  duplex: "none" | "long_edge" | "short_edge";
  paper_size: string | null;
  orientation: "auto" | "portrait" | "landscape";
  page_range: string | null;
  scale: "shrink" | "fit" | "actual" | "custom";
  scale_percent: number;
  pages_per_sheet: 1 | 2 | 4 | 6 | 9 | 16;
  collate: boolean;
  quality: "draft" | "normal" | "high";
  tray: string | null;
};

export type JobState =
  | "awaiting_upload"
  | "processing"
  | "queued"
  | "claimed"
  | "printing"
  | "completed"
  | "rejected"
  | "cancelled"
  | "expired"
  | "failed"
  | "needs_attention";

export type Job = {
  id: string;
  state: JobState;
  message: string;
  printer_id: string;
  printer_name: string;
  filename: string;
  page_count: number | null;
  printed_pages: number | null;
  settings: PrintSettings;
  can_cancel: boolean;
  cancel_requested: boolean;
  can_retry: boolean;
  finished_at: string | null;
  created_at: string;
  expires_at: string;
};
