import { ApiRequestError, apiRequest } from "../lib/api-client";
import type {
  AgentRun,
  AgentStepList,
  Conversation,
  ConversationDetail,
  ConversationList,
  Feedback,
  RetrievalEventList,
} from "../types/api";

export type ChatStreamEvent = Readonly<{
  data: Readonly<Record<string, unknown>>;
  event: "accepted" | "agent_step" | "answer_delta" | "completed" | "cancelled" | "error";
  id: string | undefined;
}>;

export function listConversations(workspaceId: string): Promise<ConversationList> {
  return apiRequest(`conversations?workspace_id=${encodeURIComponent(workspaceId)}`);
}

export function createConversation(workspaceId: string, title: string): Promise<Conversation> {
  return apiRequest("conversations", {
    body: JSON.stringify({ title, workspace_id: workspaceId }),
    method: "POST",
  });
}

export function getConversation(
  workspaceId: string,
  conversationId: string,
): Promise<ConversationDetail> {
  return apiRequest(
    `conversations/${encodeURIComponent(conversationId)}?workspace_id=${encodeURIComponent(workspaceId)}`,
  );
}

export function deleteConversation(workspaceId: string, conversationId: string): Promise<undefined> {
  return apiRequest(
    `conversations/${encodeURIComponent(conversationId)}?workspace_id=${encodeURIComponent(workspaceId)}`,
    { method: "DELETE" },
  );
}

export function stopChat(
  workspaceId: string,
  conversationId: string,
  sourceMessageId: string,
): Promise<Readonly<{ run_id: string; source_message_id: string; status: "cancelled" }>> {
  return apiRequest(`chat/${encodeURIComponent(sourceMessageId)}/stop`, {
    body: JSON.stringify({ conversation_id: conversationId, workspace_id: workspaceId }),
    method: "POST",
  });
}

export function submitFeedback(
  workspaceId: string,
  messageId: string,
  rating: -1 | 1,
): Promise<Feedback> {
  return apiRequest(`chat/${encodeURIComponent(messageId)}/feedback`, {
    body: JSON.stringify({ rating, workspace_id: workspaceId }),
    method: "POST",
  });
}

export function listRunRetrieval(workspaceId: string, runId: string): Promise<RetrievalEventList> {
  return apiRequest(
    `runs/${encodeURIComponent(runId)}/retrieval?workspace_id=${encodeURIComponent(workspaceId)}`,
  );
}

export function getRun(workspaceId: string, runId: string): Promise<AgentRun> {
  return apiRequest(
    `runs/${encodeURIComponent(runId)}?workspace_id=${encodeURIComponent(workspaceId)}`,
  );
}

export function listRunSteps(workspaceId: string, runId: string): Promise<AgentStepList> {
  return apiRequest(
    `runs/${encodeURIComponent(runId)}/steps?workspace_id=${encodeURIComponent(workspaceId)}`,
  );
}

export async function streamChat(
  details: Readonly<{
    content: string;
    conversationId: string;
    documentIds: readonly string[];
    onEvent: (event: ChatStreamEvent) => void;
    modelProvider: "ollama" | "groq";
    signal?: AbortSignal;
    webResearchEnabled: boolean;
    workspaceId: string;
  }>,
): Promise<void> {
  const response = await fetch("/api/proxy/chat/stream", {
    body: JSON.stringify({
      content: details.content,
      conversation_id: details.conversationId,
      document_ids: details.documentIds,
      model_provider: details.modelProvider,
      web_research_enabled: details.webResearchEnabled,
      workspace_id: details.workspaceId,
    }),
    credentials: "include",
    headers: { Accept: "text/event-stream", "Content-Type": "application/json" },
    method: "POST",
    signal: details.signal ?? null,
  });
  if (!response.ok) {
    throw new ApiRequestError("The chat stream could not be started", {
      code: "http_error",
      status: response.status,
    });
  }
  if (response.body === null) {
    throw new ApiRequestError("The chat stream returned no response body", {
      code: "http_error",
      status: response.status,
    });
  }
  await consumeSseStream(response.body, details.onEvent);
}

export async function consumeSseStream(
  stream: ReadableStream<Uint8Array>,
  onEvent: (event: ChatStreamEvent) => void,
): Promise<void> {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    for (;;) {
      const { done, value } = await reader.read();
      buffer = `${buffer}${decoder.decode(value, { stream: !done })}`.replaceAll("\r\n", "\n");
      let boundary = buffer.indexOf("\n\n");
      while (boundary >= 0) {
        emitBlock(buffer.slice(0, boundary), onEvent);
        buffer = buffer.slice(boundary + 2);
        boundary = buffer.indexOf("\n\n");
      }
      if (done) {
        if (buffer.trim().length > 0) {
          emitBlock(buffer, onEvent);
        }
        break;
      }
    }
  } finally {
    reader.releaseLock();
  }
}

function emitBlock(block: string, onEvent: (event: ChatStreamEvent) => void): void {
  let eventName: string | undefined;
  let id: string | undefined;
  const dataLines: string[] = [];
  for (const line of block.split("\n")) {
    if (line.startsWith("event:")) {
      eventName = line.slice(6).trim();
    } else if (line.startsWith("id:")) {
      id = line.slice(3).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice(5).trimStart());
    }
  }
  if (!isChatEventName(eventName) || dataLines.length === 0) {
    return;
  }
  const parsed: unknown = JSON.parse(dataLines.join("\n"));
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
    throw new Error("Chat stream event data must be a JSON object.");
  }
  onEvent({ data: parsed as Readonly<Record<string, unknown>>, event: eventName, id });
}

function isChatEventName(value: string | undefined): value is ChatStreamEvent["event"] {
  return (
    value === "accepted" ||
    value === "agent_step" ||
    value === "answer_delta" ||
    value === "completed" ||
    value === "cancelled" ||
    value === "error"
  );
}
