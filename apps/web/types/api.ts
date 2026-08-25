export type User = Readonly<{
  created_at: string;
  display_name: string;
  email: string;
  id: string;
  is_active: boolean;
}>;

export type Session = Readonly<{
  expires_at: string;
  user: User;
}>;

export type Workspace = Readonly<{
  created_at: string;
  id: string;
  name: string;
  owner_user_id: string;
  updated_at: string;
}>;

export type WorkspaceList = Readonly<{
  items: readonly Workspace[];
  total: number;
}>;

export type DocumentStatus = "pending" | "processing" | "ready" | "failed";
export type UploadStatus =
  | "pending"
  | "uploaded"
  | "processing"
  | "ready"
  | "failed"
  | "deleted";

export type DocumentRecord = Readonly<{
  created_at: string;
  created_by_user_id: string;
  current_version_id: string | null;
  current_version_number: number;
  id: string;
  media_type: string | null;
  size_bytes: number | null;
  source_filename: string | null;
  status: DocumentStatus;
  title: string;
  updated_at: string;
  upload_status: UploadStatus | null;
  workspace_id: string;
}>;

export type DocumentList = Readonly<{
  items: readonly DocumentRecord[];
  total: number;
}>;

export type DocumentSubmission = Readonly<{
  document_created: boolean;
  document_id: string;
  document_version_id: string;
  enqueued: boolean;
  job_created: boolean;
  job_id: string;
}>;

export type IngestionJobStatus = "queued" | "running" | "completed" | "failed" | "cancelled";
export type IngestionStage =
  | "queued"
  | "validating"
  | "parsing"
  | "extracting"
  | "chunking"
  | "embedding"
  | "indexing"
  | "completed"
  | "failed"
  | "cancelled";

export type IngestionJob = Readonly<{
  attempt_count: number;
  cancel_requested_at: string | null;
  completed_at: string | null;
  created_at: string;
  document_id: string;
  document_version_id: string;
  failure_code: string | null;
  heartbeat_at: string | null;
  id: string;
  max_attempts: number;
  progress_percent: number;
  requested_by_user_id: string;
  stage: IngestionStage;
  started_at: string | null;
  status: IngestionJobStatus;
  updated_at: string;
  workspace_id: string;
}>;
