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
  dense_candidate_count: number;
  dense_model_version: string;
  diagnostics: Readonly<Record<string, unknown>>;
  fused_candidate_count: number;
  hits: readonly RetrievalHit[];
  id: string;
  min_relevance_score: number;
  modalities: readonly string[];
  requested_by_user_id: string;
  reranked_candidate_count: number;
  reranker_model_version: string;
  selected_candidate_count: number;
  selected_document_ids: readonly string[];
  selected_version_ids: readonly string[];
  sparse_candidate_count: number;
  sparse_model_version: string;
  token_budget: number;
}>;

export type RetrievalEventList = Readonly<{
  items: readonly RetrievalEvent[];
  run_id: string;
  total: number;
}>;

export type AgentRun = Readonly<{
  completed_at: string | null;
  conversation_id: string;
  created_at: string;
  graph_version: string;
  id: string;
  started_at: string | null;
  status: "pending" | "running" | "succeeded" | "failed" | "cancelled";
  triggered_by_message_id: string | null;
  updated_at: string;
  workspace_id: string;
}>;

export type AgentStep = Readonly<{
  completed_at: string | null;
  id: string;
  input_payload: Readonly<Record<string, unknown>>;
  name: string;
  output_payload: Readonly<Record<string, unknown>> | null;
  sequence_number: number;
  started_at: string | null;
  status: "pending" | "running" | "succeeded" | "failed" | "skipped";
}>;

export type AgentStepList = Readonly<{
  items: readonly AgentStep[];
  run_id: string;
  total: number;
}>;

export type VisualPreview = Readonly<{
  asset_id: string;
  expires_at: string;
  media_type: string;
  url: string;
  visual_asset_id: string;
}>;
