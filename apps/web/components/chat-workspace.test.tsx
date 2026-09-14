import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ChatStreamEvent } from "../services/chat";
import type { Conversation, ConversationDetail, Workspace } from "../types/api";
import { ChatWorkspace } from "./chat-workspace";

const mocks = vi.hoisted(() => ({
  createConversation: vi.fn(),
  deleteConversation: vi.fn(),
  getConversation: vi.fn(),
  listConversations: vi.fn(),
  listRunRetrieval: vi.fn(),
  stopChat: vi.fn(),
  streamChat: vi.fn(),
  submitFeedback: vi.fn(),
}));

vi.mock("../services/chat", () => mocks);
vi.mock("./run-inspector", () => ({
  RunInspector: () => <section>Run inspector</section>,
}));

const workspace: Workspace = {
  created_at: "2026-01-01T00:00:00Z",
  id: "workspace-1",
  name: "Research",
  owner_user_id: "user-1",
  updated_at: "2026-01-01T00:00:00Z",
};

const conversation: Conversation = {
  created_at: "2026-01-01T00:00:00Z",
  created_by_user_id: "user-1",
  id: "conversation-1",
  title: "Evidence review",
  updated_at: "2026-01-01T00:00:00Z",
  workspace_id: "workspace-1",
};

const emptyDetail: ConversationDetail = { ...conversation, messages: [] };
const completedDetail: ConversationDetail = {
  ...conversation,
  messages: [
    {
      content: "What changed?",
      created_at: "2026-01-01T00:01:00Z",
      id: "message-user",
      model_name: null,
      role: "user",
      sequence_number: 1,
    },
    {
      content: "The policy changed in 2026.",
      created_at: "2026-01-01T00:02:00Z",
      id: "message-assistant",
      model_name: null,
      role: "assistant",
      sequence_number: 2,
    },
  ],
};

beforeEach(() => {
  for (const mock of Object.values(mocks)) {
    mock.mockReset();
  }
  mocks.listConversations.mockResolvedValue({ items: [conversation], total: 1 });
  mocks.getConversation.mockResolvedValueOnce(emptyDetail).mockResolvedValue(completedDetail);
  mocks.listRunRetrieval.mockResolvedValue({
    items: [
      {
        consumed_tokens: 20,
        created_at: "2026-01-01T00:02:00Z",
        decision: "accepted",
        diagnostics: {},
        hits: [
          {
            dense_rank: 1,
            dense_score: 0.9,
            document_id: "document-1",
            document_page_id: "page-1",
            document_version_id: "version-1",
            evidence_id: "evidence-1",
            fused_rank: 1,
            id: "hit-1",
            modality: "text",
            parent_id: "parent-1",
            payload_snapshot: { page_number: 4, text: "The policy changed in 2026." },
            point_id: "point-1",
            rerank_rank: 1,
            rerank_score: 0.95,
            rrf_score: 0.8,
            selected: true,
            selected_rank: 1,
            sparse_rank: 1,
            sparse_score: 0.8,
          },
        ],
        id: "retrieval-1",
        modalities: ["text"],
        selected_candidate_count: 1,
        token_budget: 500,
      },
    ],
    run_id: "run-1",
    total: 1,
  });
  mocks.submitFeedback.mockResolvedValue({
    comment: null,
    created_at: "2026-01-01T00:03:00Z",
    id: "feedback-1",
    message_id: "message-assistant",
    rating: 1,
    updated_at: "2026-01-01T00:03:00Z",
    user_id: "user-1",
    workspace_id: "workspace-1",
  });
  mocks.streamChat.mockImplementation(
    (details: Readonly<{ onEvent: (event: ChatStreamEvent) => void }>) => {
      details.onEvent({
        data: { run_id: "run-1", source_message_id: "message-user" },
        event: "accepted",
        id: "1",
      });
      details.onEvent({
        data: { detail: "planned", node: "supervisor_plan", ordinal: 1, status: "succeeded" },
        event: "agent_step",
        id: "2",
      });
      details.onEvent({ data: { text: "The policy changed " }, event: "answer_delta", id: "3" });
      details.onEvent({ data: { text: "in 2026." }, event: "answer_delta", id: "4" });
      details.onEvent({
        data: { message_id: "message-assistant", outcome: "answered", run_id: "run-1" },
        event: "completed",
        id: "5",
      });
      return Promise.resolve();
    },
  );
});

describe("ChatWorkspace", () => {
  it("streams selected sources, renders progress and citations, and submits feedback", async () => {
    const user = userEvent.setup();
    render(<ChatWorkspace selectedDocumentIds={["document-1"]} workspace={workspace} />);

    expect(await screen.findByText("Ask the first grounded question.")).toBeVisible();
    await user.type(screen.getByLabelText("Message"), "What changed?");
    await user.selectOptions(screen.getByLabelText("Model provider"), "groq");
    await user.click(screen.getByRole("button", { name: "Send" }));

    await waitFor(() => {
      expect(mocks.streamChat).toHaveBeenCalledWith(
        expect.objectContaining({
          content: "What changed?",
          conversationId: "conversation-1",
          documentIds: ["document-1"],
          modelProvider: "groq",
          workspaceId: "workspace-1",
        }),
      );
    });
    expect(await screen.findByText("Supervisor plan")).toBeVisible();
    expect(await screen.findByText("The policy changed in 2026.")).toBeVisible();
    await user.click(await screen.findByRole("button", { name: "Source 1" }));
    expect(screen.getByText("The policy changed in 2026.", { selector: ".citation-preview p" })).toBeVisible();
    expect(screen.getByText("4", { selector: ".citation-preview dd" })).toBeVisible();

    await user.click(screen.getByRole("button", { name: "Useful" }));
    await waitFor(() => {
      expect(mocks.submitFeedback).toHaveBeenCalledWith(
        "workspace-1",
        "message-assistant",
        1,
      );
    });
  });

  it("stops the accepted source message through the durable stop endpoint", async () => {
    let releaseStream: (() => void) | undefined;
    mocks.stopChat.mockResolvedValue({
      run_id: "run-1",
      source_message_id: "message-user",
      status: "cancelled",
    });
    mocks.streamChat.mockImplementation(
      (details: Readonly<{ onEvent: (event: ChatStreamEvent) => void }>) => {
        details.onEvent({
          data: { run_id: "run-1", source_message_id: "message-user" },
          event: "accepted",
          id: "1",
        });
        return new Promise<void>((resolve) => {
          releaseStream = resolve;
        });
      },
    );
    const user = userEvent.setup();
    render(<ChatWorkspace selectedDocumentIds={[]} workspace={workspace} />);

    expect(await screen.findByText("Ask the first grounded question.")).toBeVisible();
    await user.type(screen.getByLabelText("Message"), "Stop this run");
    await user.click(screen.getByRole("button", { name: "Send" }));
    await user.click(await screen.findByRole("button", { name: "Stop" }));

    await waitFor(() => {
      expect(mocks.stopChat).toHaveBeenCalledWith(
        "workspace-1",
        "conversation-1",
        "message-user",
      );
    });
    expect(screen.getByRole("button", { name: /Retry the last question/u })).toBeVisible();
    releaseStream?.();
  });
});
