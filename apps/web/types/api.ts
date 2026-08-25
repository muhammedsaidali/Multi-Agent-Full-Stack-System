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

export type MessageRole = "system" | "user" | "assistant" | "tool";

export type MessageRecord = Readonly<{
  content: string;
  created_at: string;
  id: string;
  model_name: string | null;
  role: MessageRole;
  sequence_number: number;
}>;

export type Conversation = Readonly<{
  created_at: string;
  created_by_user_id: string;
  id: string;
  title: string;
  updated_at: string;
  workspace_id: string;
}>;

export type ConversationDetail = Conversation &
  Readonly<{
    messages: readonly MessageRecord[];
  }>;

export type ConversationList = Readonly<{
  items: readonly Conversation[];
  total: number;
}>;

export type ChatRunStatus = "idle" | "running" | "completed" | "cancelled" | "failed";

export type ChatAgentStep = Readonly<{
  detail: string;
  node: string;
  ordinal: number;
  status: string;
}>;

export type Feedback = Readonly<{
  comment: string | null;
  created_at: string;
  id: string;
  message_id: string;
  rating: -1 | 1;
  updated_at: string;
  user_id: string;
  workspace_id: string;
}>;

export type RetrievalHit = Readonly<{
  dense_rank: number | null;
  dense_score: number | null;
  document_id: string;
  document_page_id: string | null;
  document_version_id: string;
  evidence_id: string;
  fused_rank: number;
  id: string;
  modality: string;
  parent_id: string;
  payload_snapshot: Readonly<Record<string, unknown>>;
  point_id: string;
  rerank_rank: number;
  rerank_score: number;
  rrf_score: number;
  selected: boolean;
  selected_rank: number | null;
  sparse_rank: number | null;
  sparse_score: number | null;
}>;

export type RetrievalEvent = Readonly<{
  consumed_tokens: number;
  created_at: string;
  decision: "accepted" | "empty" | "low_confidence" | "budget_exhausted";
  diagnostics: Readonly<Record<string, unknown>>;
  hits: readonly RetrievalHit[];
  id: string;
  modalities: readonly string[];
  selected_candidate_count: number;
  token_budget: number;
}>;

export type RetrievalEventList = Readonly<{
  items: readonly RetrievalEvent[];
  run_id: string;
  total: number;
}>;
