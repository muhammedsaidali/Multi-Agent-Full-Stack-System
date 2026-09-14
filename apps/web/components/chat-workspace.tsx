"use client";

import { useCallback, useEffect, useState } from "react";
import type { SyntheticEvent } from "react";

import { ApiRequestError } from "../lib/api-client";
import { getVisualPreview } from "../services/documents";
import {
  createConversation,
  deleteConversation,
  getConversation,
  listConversations,
  listRunRetrieval,
  stopChat,
  streamChat,
  submitFeedback,
} from "../services/chat";
import type { ChatStreamEvent } from "../services/chat";
import type {
  ChatAgentStep,
  ChatRunStatus,
  Conversation,
  MessageRecord,
  RetrievalHit,
  VisualPreview,
  Workspace,
} from "../types/api";
import { Button } from "./ui/button";
import { RunInspector } from "./run-inspector";

type ActiveRun = Readonly<{
  runId: string | undefined;
  sourceMessageId: string | undefined;
  status: ChatRunStatus;
}>;

type CitationView = Readonly<{
  documentId: string;
  evidenceId: string;
  excerpt: string | undefined;
  modality: string;
  pageNumber: number | undefined;
  selectedRank: number | null;
  visualAssetId: string | undefined;
}>;

const IDLE_RUN: ActiveRun = { runId: undefined, sourceMessageId: undefined, status: "idle" };

export function ChatWorkspace({
  selectedDocumentIds,
  workspace,
}: Readonly<{ selectedDocumentIds: readonly string[]; workspace: Workspace }>) {
  const [conversations, setConversations] = useState<readonly Conversation[]>([]);
  const [activeConversationId, setActiveConversationId] = useState<string | undefined>();
  const [messages, setMessages] = useState<readonly MessageRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | undefined>();
  const [activeRun, setActiveRun] = useState<ActiveRun>(IDLE_RUN);
  const [draftAnswer, setDraftAnswer] = useState("");
  const [agentSteps, setAgentSteps] = useState<readonly ChatAgentStep[]>([]);
  const [lastPrompt, setLastPrompt] = useState<string | undefined>();
  const [webResearchEnabled, setWebResearchEnabled] = useState(false);
  const [modelProvider, setModelProvider] = useState<"ollama" | "groq">("ollama");
  const [citationsByMessage, setCitationsByMessage] = useState<
    Readonly<Record<string, readonly CitationView[]>>
  >({});
  const [selectedCitation, setSelectedCitation] = useState<CitationView | undefined>();
  const [visualPreview, setVisualPreview] = useState<VisualPreview | undefined>();
  const [feedbackByMessage, setFeedbackByMessage] = useState<Readonly<Record<string, -1 | 1>>>({});

  useEffect(() => {
    let active = true;
    void listConversations(workspace.id)
      .then((response) => {
        if (!active) {
          return;
        }
        setConversations(response.items);
        setActiveConversationId(response.items[0]?.id);
      })
      .catch((caught: unknown) => {
        if (active) {
          setError(errorMessage(caught, "Conversations could not be loaded."));
        }
      })
      .finally(() => {
        if (active) {
          setLoading(false);
        }
      });
    return () => {
      active = false;
    };
  }, [workspace.id]);

  useEffect(() => {
    if (activeConversationId === undefined) {
      return;
    }
    let active = true;
    void getConversation(workspace.id, activeConversationId)
      .then((conversation) => {
        if (active) {
          setMessages(conversation.messages);
        }
      })
      .catch((caught: unknown) => {
        if (active) {
          setError(errorMessage(caught, "Conversation history could not be loaded."));
        }
      });
    return () => {
      active = false;
    };
  }, [activeConversationId, workspace.id]);

  async function handleCreate(
    event: SyntheticEvent<HTMLFormElement, SubmitEvent>,
  ): Promise<void> {
    event.preventDefault();
    const form = event.currentTarget;
    const control = form.elements.namedItem("conversationTitle");
    const title = control instanceof HTMLInputElement ? control.value.trim() : "";
    if (title.length === 0) {
      return;
    }
    setCreating(true);
    setError(undefined);
    try {
      const conversation = await createConversation(workspace.id, title);
      setConversations((current) => [conversation, ...current]);
      setActiveConversationId(conversation.id);
      setMessages([]);
      form.reset();
    } catch (caught) {
      setError(errorMessage(caught, "The conversation could not be created."));
    } finally {
      setCreating(false);
    }
  }

  async function handleDeleteConversation(conversationId: string): Promise<void> {
    try {
      await deleteConversation(workspace.id, conversationId);
      const remaining = conversations.filter((conversation) => conversation.id !== conversationId);
      setConversations(remaining);
      setActiveConversationId(remaining[0]?.id);
      setMessages([]);
    } catch (caught) {
      setError(errorMessage(caught, "The conversation could not be deleted."));
    }
  }

  const runPrompt = useCallback(async (content: string): Promise<void> => {
    if (activeConversationId === undefined || activeRun.status === "running") {
      return;
    }
    const prompt = content.trim();
    if (prompt.length === 0) {
      return;
    }
    let streamedAnswer = "";
    let completedRunId: string | undefined;
    let completedMessageId: string | undefined;
    setLastPrompt(prompt);
    setError(undefined);
    setDraftAnswer("");
    setAgentSteps([]);
    setSelectedCitation(undefined);
    setActiveRun({ runId: undefined, sourceMessageId: undefined, status: "running" });
    setMessages((current) => [
      ...current,
      {
        content: prompt,
        created_at: new Date().toISOString(),
        id: `pending-${Date.now().toString()}`,
        model_name: null,
        role: "user",
        sequence_number: current.length + 1,
      },
    ]);
    try {
      await streamChat({
        content: prompt,
        conversationId: activeConversationId,
        documentIds: selectedDocumentIds,
        modelProvider,
        onEvent: (event) => {
          if (event.event === "accepted") {
            const runId = readString(event, "run_id");
            const sourceMessageId = readString(event, "source_message_id");
            setActiveRun({ runId, sourceMessageId, status: "running" });
          } else if (event.event === "agent_step") {
            setAgentSteps((current) => [
              ...current,
              {
                detail: readString(event, "detail") ?? "Step completed",
                node: readString(event, "node") ?? "agent",
                ordinal: readNumber(event, "ordinal") ?? current.length + 1,
                status: readString(event, "status") ?? "succeeded",
              },
            ]);
          } else if (event.event === "answer_delta") {
            streamedAnswer += readString(event, "text") ?? "";
            setDraftAnswer(streamedAnswer);
          } else if (event.event === "completed") {
            completedRunId = readString(event, "run_id");
            completedMessageId = readString(event, "message_id");
            setActiveRun({
              runId: completedRunId,
              sourceMessageId: undefined,
              status: "completed",
            });
          } else if (event.event === "cancelled") {
            setActiveRun((current) => ({ ...current, status: "cancelled" }));
          } else {
            setError(readString(event, "message") ?? "Agent execution failed.");
            setActiveRun((current) => ({ ...current, status: "failed" }));
          }
        },
        webResearchEnabled,
        workspaceId: workspace.id,
      });
    } catch (caught) {
      setActiveRun((current) =>
        current.status === "cancelled" ? current : { ...current, status: "failed" },
      );
      setError(errorMessage(caught, "The chat request was interrupted. You can retry it."));
      return;
    }
    try {
      const refreshed = await getConversation(workspace.id, activeConversationId);
      setMessages(refreshed.messages);
      setDraftAnswer("");
    } catch (caught) {
      setError(errorMessage(caught, "The answer finished, but history could not be refreshed."));
    }
    if (completedRunId !== undefined && completedMessageId !== undefined) {
      try {
        const messageId = completedMessageId;
        const retrieval = await listRunRetrieval(workspace.id, completedRunId);
        const citations = retrieval.items.flatMap((item) =>
          item.hits.filter((hit) => hit.selected).map(citationFromHit),
        );
        setCitationsByMessage((current) => ({ ...current, [messageId]: citations }));
      } catch (caught) {
        setError(errorMessage(caught, "The answer finished, but citations could not be loaded."));
      }
    }
    try {
      const refreshedList = await listConversations(workspace.id);
      setConversations(refreshedList.items);
    } catch (caught) {
      setError(errorMessage(caught, "The conversation list could not be refreshed."));
    }
  }, [activeConversationId, activeRun.status, modelProvider, selectedDocumentIds, webResearchEnabled, workspace.id]);

  async function handleSubmit(event: SyntheticEvent<HTMLFormElement, SubmitEvent>): Promise<void> {
    event.preventDefault();
    const form = event.currentTarget;
    const control = form.elements.namedItem("chatMessage");
    const content = control instanceof HTMLTextAreaElement ? control.value : "";
    form.reset();
    await runPrompt(content);
  }

  async function handleStop(): Promise<void> {
    if (activeConversationId === undefined || activeRun.sourceMessageId === undefined) {
      return;
    }
    try {
      await stopChat(workspace.id, activeConversationId, activeRun.sourceMessageId);
      setActiveRun((current) => ({ ...current, status: "cancelled" }));
    } catch (caught) {
      setError(errorMessage(caught, "The active run could not be stopped."));
    }
  }

  async function handleFeedback(messageId: string, rating: -1 | 1): Promise<void> {
    try {
      await submitFeedback(workspace.id, messageId, rating);
      setFeedbackByMessage((current) => ({ ...current, [messageId]: rating }));
    } catch (caught) {
      setError(errorMessage(caught, "Feedback could not be saved."));
    }
  }

  async function handleCitationSelect(citation: CitationView): Promise<void> {
    setSelectedCitation(citation);
    setVisualPreview(undefined);
    if (citation.visualAssetId === undefined) {
      return;
    }
    try {
      setVisualPreview(await getVisualPreview(workspace.id, citation.visualAssetId));
    } catch (caught) {
      setError(errorMessage(caught, "The visual citation preview could not be loaded."));
    }
  }

  function exportConversation(): void {
    const active = conversations.find((conversation) => conversation.id === activeConversationId);
    if (active === undefined) {
      return;
    }
    const markdown = [
      `# ${active.title}`,
      "",
      ...messages.flatMap((message) => [
        `## ${message.role === "assistant" ? "Assistant" : "You"}`,
        "",
        message.content,
        "",
        ...(citationsByMessage[message.id] ?? []).map(
          (citation, index) =>
            `[${(index + 1).toString()}] ${citation.modality} source ${citation.documentId}${citation.pageNumber === undefined ? "" : `, page ${citation.pageNumber.toString()}`}`,
        ),
        "",
      ]),
    ].join("\n");
    const url = URL.createObjectURL(new Blob([markdown], { type: "text/markdown" }));
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `${active.title.replaceAll(/[^a-z0-9]+/giu, "-").replaceAll(/^-|-$/gu, "").toLowerCase() || "conversation"}.md`;
    anchor.click();
    URL.revokeObjectURL(url);
  }

  const activeConversation = conversations.find(
    (conversation) => conversation.id === activeConversationId,
  );

  return (
    <section className="chat-panel" aria-labelledby="chat-heading">
      <div className="chat-heading">
        <div>
          <p className="eyebrow">Grounded workspace chat</p>
          <h2 id="chat-heading">Ask across your evidence</h2>
          <p>{selectedDocumentIds.length} ready sources selected for the next turn.</p>
        </div>
        <Button disabled={activeConversation === undefined} onClick={exportConversation} tone="quiet">
          Export Markdown
        </Button>
      </div>

      {error !== undefined && (
        <div className="inline-error" role="alert">
          <p>{error}</p>
          <button
            className="text-button"
            onClick={() => {
              setError(undefined);
            }}
            type="button"
          >
            Dismiss
          </button>
        </div>
      )}

      <div className="chat-layout">
        <aside className="conversation-sidebar" aria-label="Conversations">
          <form className="conversation-create" onSubmit={(event) => void handleCreate(event)}>
            <label className="field">
              <span>New conversation</span>
              <input name="conversationTitle" placeholder="Research question" required />
            </label>
            <Button disabled={creating} type="submit">{creating ? "Creating…" : "Create"}</Button>
          </form>
          <div className="conversation-list" aria-busy={loading}>
            {loading && <p>Loading conversations…</p>}
            {!loading && conversations.length === 0 && <p>Create a conversation to start.</p>}
            {conversations.map((conversation) => (
              <div className="conversation-item" key={conversation.id}>
                <button
                  aria-pressed={conversation.id === activeConversationId}
                  onClick={() => {
                    setActiveConversationId(conversation.id);
                  }}
                  type="button"
                >
                  <strong>{conversation.title}</strong>
                  <small>{new Date(conversation.updated_at).toLocaleDateString()}</small>
                </button>
                <button
                  aria-label={`Delete ${conversation.title}`}
                  className="conversation-delete"
                  onClick={() => void handleDeleteConversation(conversation.id)}
                  type="button"
                >
                  ×
                </button>
              </div>
            ))}
          </div>
        </aside>

        <div className="chat-main">
          <div aria-live="polite" className="message-list">
            {activeConversation === undefined && (
              <div className="empty-state"><strong>No conversation selected</strong><p>Create one to begin.</p></div>
            )}
            {activeConversation !== undefined && messages.length === 0 && activeRun.status !== "running" && (
              <div className="empty-state"><strong>{activeConversation.title}</strong><p>Ask the first grounded question.</p></div>
            )}
            {messages.map((message) => (
              <article className={`message message--${message.role}`} key={message.id}>
                <span>{message.role === "assistant" ? "Assistant" : "You"}</span>
                <p>{message.content}</p>
                {message.role === "assistant" && (
                  <div className="message-tools">
                    <button
                      aria-pressed={feedbackByMessage[message.id] === 1}
                      onClick={() => void handleFeedback(message.id, 1)}
                      type="button"
                    >Useful</button>
                    <button
                      aria-pressed={feedbackByMessage[message.id] === -1}
                      onClick={() => void handleFeedback(message.id, -1)}
                      type="button"
                    >Needs work</button>
                    {(citationsByMessage[message.id] ?? []).map((citation, index) => (
                      <button
                        key={citation.evidenceId}
                        onClick={() => {
                          void handleCitationSelect(citation);
                        }}
                        type="button"
                      >
                        Source {(index + 1).toString()}
                      </button>
                    ))}
                  </div>
                )}
              </article>
            ))}
            {draftAnswer.length > 0 && (
              <article className="message message--assistant message--streaming">
                <span>Assistant · streaming</span><p>{draftAnswer}</p>
              </article>
            )}
          </div>

          {agentSteps.length > 0 && (
            <ol className="agent-steps" aria-label="Agent progress">
              {agentSteps.map((step) => (
                <li key={`${step.ordinal.toString()}-${step.node}`}>
                  <span>{step.ordinal}</span><div><strong>{humanize(step.node)}</strong><small>{step.detail}</small></div>
                </li>
              ))}
            </ol>
          )}

          {selectedCitation !== undefined && (
            <aside className="citation-preview" aria-label="Citation preview">
              <div><strong>{humanize(selectedCitation.modality)} evidence</strong><button onClick={() => {
                setSelectedCitation(undefined);
                setVisualPreview(undefined);
              }} type="button">Close</button></div>
              <p>{selectedCitation.excerpt ?? "The retrieval record contains a verified locator without an excerpt."}</p>
              {visualPreview !== undefined && (
                <object
                  aria-label="Visual citation preview"
                  className="visual-citation-object"
                  data={visualPreview.url}
                  type={visualPreview.media_type}
                >
                  <p>The visual preview is unavailable in this browser.</p>
                </object>
              )}
              <dl>
                <div><dt>Document</dt><dd>{selectedCitation.documentId}</dd></div>
                <div><dt>Page</dt><dd>{selectedCitation.pageNumber ?? "Visual source"}</dd></div>
                <div><dt>Rank</dt><dd>{selectedCitation.selectedRank ?? "—"}</dd></div>
                {selectedCitation.visualAssetId !== undefined && <div><dt>Visual asset</dt><dd>{selectedCitation.visualAssetId}</dd></div>}
              </dl>
            </aside>
          )}

          <form className="chat-composer" onSubmit={(event) => void handleSubmit(event)}>
            <label>
              <span className="sr-only">Message</span>
              <textarea disabled={activeConversation === undefined || activeRun.status === "running"} name="chatMessage" placeholder="Ask a question grounded in your selected sources…" required rows={3} />
            </label>
            <div>
              <label className="model-selector">
                <span>Model</span>
                <select
                  aria-label="Model provider"
                  disabled={activeRun.status === "running"}
                  onChange={(event) => {
                    setModelProvider(event.currentTarget.value as "ollama" | "groq");
                  }}
                  value={modelProvider}
                >
                  <option value="ollama">Local · Ollama</option>
                  <option value="groq">Cloud · Groq</option>
                </select>
              </label>
              <label className="web-toggle"><input checked={webResearchEnabled} onChange={(event) => {
                setWebResearchEnabled(event.currentTarget.checked);
              }} type="checkbox" />Allow safe web research</label>
              <span>{activeRun.status === "running" ? "Agents are working…" : `${selectedDocumentIds.length.toString()} sources`}</span>
              {activeRun.status === "running" ? (
                <Button disabled={activeRun.sourceMessageId === undefined} onClick={() => void handleStop()} tone="quiet" type="button">Stop</Button>
              ) : (
                <Button disabled={activeConversation === undefined} type="submit">Send</Button>
              )}
            </div>
          </form>

          {(activeRun.status === "failed" || activeRun.status === "cancelled") && lastPrompt !== undefined && (
            <button className="retry-card" onClick={() => void runPrompt(lastPrompt)} type="button">
              <strong>{activeRun.status === "cancelled" ? "Run stopped" : "Run interrupted"}</strong>
              <span>Retry the last question</span>
            </button>
          )}

          {activeRun.runId !== undefined && activeRun.status !== "running" && (
            <RunInspector runId={activeRun.runId} workspaceId={workspace.id} />
          )}
        </div>
      </div>
    </section>
  );
}

function readString(event: ChatStreamEvent, key: string): string | undefined {
  const value = event.data[key];
  return typeof value === "string" ? value : undefined;
}

function readNumber(event: ChatStreamEvent, key: string): number | undefined {
  const value = event.data[key];
  return typeof value === "number" ? value : undefined;
}

function citationFromHit(hit: RetrievalHit): CitationView {
  return {
    documentId: hit.document_id,
    evidenceId: hit.evidence_id,
    excerpt: snapshotString(hit, "quoted_text") ?? snapshotString(hit, "content") ?? snapshotString(hit, "text"),
    modality: hit.modality,
    pageNumber: snapshotNumber(hit, "page_number"),
    selectedRank: hit.selected_rank,
    visualAssetId: snapshotString(hit, "visual_asset_id"),
  };
}

function snapshotString(hit: RetrievalHit, key: string): string | undefined {
  const value = hit.payload_snapshot[key];
  return typeof value === "string" ? value : undefined;
}

function snapshotNumber(hit: RetrievalHit, key: string): number | undefined {
  const value = hit.payload_snapshot[key];
  return typeof value === "number" ? value : undefined;
}

function humanize(value: string): string {
  return value.replaceAll("_", " ").replace(/^./u, (character) => character.toUpperCase());
}

function errorMessage(caught: unknown, fallback: string): string {
  return caught instanceof ApiRequestError ? caught.message : fallback;
}
