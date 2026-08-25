import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { RunInspector } from "./run-inspector";

const mocks = vi.hoisted(() => ({
  getRun: vi.fn(),
  listRunRetrieval: vi.fn(),
  listRunSteps: vi.fn(),
}));

vi.mock("../services/chat", () => mocks);

beforeEach(() => {
  for (const mock of Object.values(mocks)) {
    mock.mockReset();
  }
  mocks.getRun.mockResolvedValue({
    completed_at: "2026-01-01T00:00:02Z",
    conversation_id: "conversation-1",
    created_at: "2026-01-01T00:00:00Z",
    graph_version: "agent-graph-v1",
    id: "run-1",
    started_at: "2026-01-01T00:00:00Z",
    status: "succeeded",
    triggered_by_message_id: "message-1",
    updated_at: "2026-01-01T00:00:02Z",
    workspace_id: "workspace-1",
  });
  mocks.listRunSteps.mockResolvedValue({
    items: [
      {
        completed_at: "2026-01-01T00:00:01Z",
        id: "step-1",
        input_payload: {},
        name: "supervisor_plan",
        output_payload: {},
        sequence_number: 1,
        started_at: "2026-01-01T00:00:00Z",
        status: "succeeded",
      },
    ],
    run_id: "run-1",
    total: 1,
  });
  mocks.listRunRetrieval.mockResolvedValue({
    items: [
      {
        consumed_tokens: 80,
        created_at: "2026-01-01T00:00:01Z",
        decision: "accepted",
        dense_candidate_count: 10,
        dense_model_version: "dense-v1",
        diagnostics: {},
        fused_candidate_count: 12,
        hits: [
          {
            dense_rank: 1,
            dense_score: 0.91,
            document_id: "document-1",
            document_page_id: "page-1",
            document_version_id: "version-1",
            evidence_id: "evidence-123456789",
            fused_rank: 1,
            id: "hit-1",
            modality: "text",
            parent_id: "parent-1",
            payload_snapshot: { page_number: 7 },
            point_id: "point-1",
            rerank_rank: 1,
            rerank_score: 0.94,
            rrf_score: 0.8,
            selected: true,
            selected_rank: 1,
            sparse_rank: 2,
            sparse_score: 0.75,
          },
        ],
        id: "retrieval-1",
        min_relevance_score: 0.6,
        modalities: ["text"],
        requested_by_user_id: "user-1",
        reranked_candidate_count: 5,
        reranker_model_version: "rerank-v1",
        selected_candidate_count: 1,
        selected_document_ids: ["document-1"],
        selected_version_ids: ["version-1"],
        sparse_candidate_count: 8,
        sparse_model_version: "sparse-v1",
        token_budget: 500,
      },
    ],
    run_id: "run-1",
    total: 1,
  });
});

describe("RunInspector", () => {
  it("renders ordered trajectory, measured retrieval, and selected evidence", async () => {
    render(<RunInspector runId="run-1" workspaceId="workspace-1" />);

    expect(await screen.findByText("succeeded")).toBeVisible();
    expect(screen.getByText("2.00s")).toBeVisible();
    expect(screen.getByText("80 / 500")).toBeVisible();
    expect(screen.getByText("Supervisor plan")).toBeVisible();
    expect(screen.getByText("Accepted")).toBeVisible();
    expect(screen.getByRole("table", { name: "Selected retrieval evidence" })).toBeVisible();
    expect(screen.getByText("0.940")).toBeVisible();
  });
});
