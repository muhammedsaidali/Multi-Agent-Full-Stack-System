import { expect, test } from "@playwright/test";
import type { Page, Route } from "@playwright/test";

const USER_ID = "10000000-0000-0000-0000-000000000001";
const WORKSPACE_ID = "20000000-0000-0000-0000-000000000001";
const DOCUMENT_ID = "30000000-0000-0000-0000-000000000001";
const VERSION_ID = "40000000-0000-0000-0000-000000000001";
const JOB_ID = "50000000-0000-0000-0000-000000000001";
const CONVERSATION_ID = "60000000-0000-0000-0000-000000000001";
const USER_MESSAGE_ID = "70000000-0000-0000-0000-000000000001";
const ASSISTANT_MESSAGE_ID = "80000000-0000-0000-0000-000000000001";
const RUN_ID = "90000000-0000-0000-0000-000000000001";
const VISUAL_ASSET_ID = "a0000000-0000-0000-0000-000000000001";

test("completes the recoverable register-to-feedback journey", async ({ page }) => {
  const state = await installApiContract(page);
  await page.goto("/");

  await page.getByRole("tab", { name: "Create account" }).click();
  await page.getByLabel("Display name").fill("Ada Lovelace");
  await page.getByLabel("Email address").fill("ada@example.com");
  await page.getByLabel("Password").fill("correct horse battery staple");
  await page.getByRole("button", { name: "Create account" }).click();

  await expect(page.locator(".inline-error")).toContainText("Temporary workspace outage");
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("heading", { name: "Workspaces" })).toBeVisible();

  await page.getByLabel("Workspace name").fill("Policy research");
  await page.getByRole("button", { name: "Create workspace" }).click();
  await expect(page.getByRole("heading", { name: "Document library" })).toBeVisible();

  await page.getByLabel("Document title").fill("Policy update");
  await page.getByLabel("Choose file").setInputFiles({
    buffer: Buffer.from("%PDF-1.7 mocked evidence"),
    mimeType: "application/pdf",
    name: "policy.pdf",
  });
  await page.getByRole("button", { name: "Upload and process" }).click();
  await expect(page.getByText("ready", { exact: true })).toBeVisible();
  await page.getByLabel("Use Policy update as source").check();
  await expect(page.getByText("1 sources selected")).toBeVisible();

  await page.getByLabel("New conversation").fill("Policy review");
  await page.getByRole("button", { name: "Create", exact: true }).click();
  await expect(page.getByText("Ask the first grounded question.")).toBeVisible();
  await page.getByLabel("Message").fill("What changed?");
  await page.getByRole("button", { name: "Send" }).click();

  await expect(page.getByText("Supervisor plan")).toBeVisible();
  await expect(page.getByText("The policy changed in 2026.", { exact: true }).first()).toBeVisible();
  await page.getByRole("button", { name: "Source 1" }).click();
  await expect(page.getByRole("complementary", { name: "Citation preview" })).toContainText(
    "page 4",
  );
  await page.getByRole("button", { name: "Source 2" }).click();
  await expect(page.locator('object[aria-label="Visual citation preview"]')).toHaveAttribute(
    "data",
    /data:image\/svg\+xml/u,
  );
  await expect(page.getByRole("heading", { name: "Run inspector" })).toBeVisible();
  await expect(page.getByRole("table", { name: "Selected retrieval evidence" })).toBeVisible();

  await page.getByRole("button", { name: "Useful" }).click();
  await expect.poll(() => state.feedbackSubmitted).toBe(true);
  await expect.poll(() => state.streamDocumentIds).toEqual([DOCUMENT_ID]);

  const fitsViewport = await page.evaluate(
    () => document.documentElement.scrollWidth <= window.innerWidth,
  );
  expect(fitsViewport).toBe(true);
});

interface JourneyState {
  chatCompleted: boolean;
  conversationCreated: boolean;
  documentReady: boolean;
  feedbackSubmitted: boolean;
  streamDocumentIds: string[];
  workspaceCreated: boolean;
  workspaceListAttempts: number;
}

async function installApiContract(page: Page): Promise<JourneyState> {
  const state: JourneyState = {
    chatCompleted: false,
    conversationCreated: false,
    documentReady: false,
    feedbackSubmitted: false,
    streamDocumentIds: [],
    workspaceCreated: false,
    workspaceListAttempts: 0,
  };
  await page.route("**/api/session", async (route) => {
    await json(route, 401, errorEnvelope("Authentication is required"));
  });
  await page.route("**/api/session/register", async (route) => {
    await json(route, 201, session());
  });
  await page.route("**/api/proxy/**", async (route) => {
    await handleProxy(route, state);
  });
  return state;
}

async function handleProxy(route: Route, state: JourneyState): Promise<void> {
  const request = route.request();
  const url = new URL(request.url());
  const path = url.pathname.replace("/api/proxy/", "");
  const method = request.method();

  if (path === "workspaces" && method === "GET") {
    state.workspaceListAttempts += 1;
    if (state.workspaceListAttempts === 1) {
      await json(route, 503, errorEnvelope("Temporary workspace outage"));
      return;
    }
    await json(route, 200, { items: state.workspaceCreated ? [workspace()] : [], total: state.workspaceCreated ? 1 : 0 });
    return;
  }
  if (path === "workspaces" && method === "POST") {
    state.workspaceCreated = true;
    await json(route, 201, workspace());
    return;
  }
  if (path === "documents" && method === "GET") {
    await json(route, 200, { items: state.workspaceCreated && state.documentReady ? [documentRecord()] : [], total: state.documentReady ? 1 : 0 });
    return;
  }
  if (path === "documents/upload" && method === "POST") {
    await json(route, 202, {
      document_created: true,
      document_id: DOCUMENT_ID,
      document_version_id: VERSION_ID,
      enqueued: true,
      job_created: true,
      job_id: JOB_ID,
    });
    return;
  }
  if (path === `ingestion-jobs/${JOB_ID}` && method === "GET") {
    state.documentReady = true;
    await json(route, 200, ingestionJob());
    return;
  }
  if (path === "conversations" && method === "GET") {
    await json(route, 200, { items: state.conversationCreated ? [conversation()] : [], total: state.conversationCreated ? 1 : 0 });
    return;
  }
  if (path === "conversations" && method === "POST") {
    state.conversationCreated = true;
    await json(route, 201, conversation());
    return;
  }
  if (path === `conversations/${CONVERSATION_ID}` && method === "GET") {
    await json(route, 200, { ...conversation(), messages: state.chatCompleted ? messages() : [] });
    return;
  }
  if (path === "chat/stream" && method === "POST") {
    const payload = request.postDataJSON() as Readonly<{ document_ids?: unknown }>;
    state.streamDocumentIds = Array.isArray(payload.document_ids)
      ? payload.document_ids.filter((item): item is string => typeof item === "string")
      : [];
    state.chatCompleted = true;
    await route.fulfill({
      body: streamBody(),
      contentType: "text/event-stream",
      headers: { "Cache-Control": "no-cache", "X-Accel-Buffering": "no" },
      status: 200,
    });
    return;
  }
  if (path === `runs/${RUN_ID}/steps` && method === "GET") {
    await json(route, 200, runSteps());
    return;
  }
  if (path === `runs/${RUN_ID}/retrieval` && method === "GET") {
    await json(route, 200, retrieval());
    return;
  }
  if (path === `runs/${RUN_ID}` && method === "GET") {
    await json(route, 200, run());
    return;
  }
  if (path === `chat/${ASSISTANT_MESSAGE_ID}/feedback` && method === "POST") {
    state.feedbackSubmitted = true;
    await json(route, 200, feedback());
    return;
  }
  if (path === `documents/visual-assets/${VISUAL_ASSET_ID}/preview` && method === "GET") {
    await json(route, 200, {
      asset_id: "a1000000-0000-0000-0000-000000000001",
      expires_at: "2030-01-01T00:05:00Z",
      media_type: "image/svg+xml",
      url: "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='640' height='360'%3E%3Crect width='640' height='360' fill='%23dff3e7'/%3E%3Ctext x='40' y='180' font-size='32'%3EPolicy chart%3C/text%3E%3C/svg%3E",
      visual_asset_id: VISUAL_ASSET_ID,
    });
    return;
  }
  await json(route, 404, errorEnvelope(`Unhandled test route: ${method} ${path}`));
}

async function json(route: Route, status: number, body: object): Promise<void> {
  await route.fulfill({ contentType: "application/json", json: body, status });
}

function errorEnvelope(message: string): object {
  return { error: { code: "http_error", issues: [], message } };
}

function session(): object {
  return {
    expires_at: "2030-01-01T00:00:00Z",
    user: {
      created_at: "2026-01-01T00:00:00Z",
      display_name: "Ada Lovelace",
      email: "ada@example.com",
      id: USER_ID,
      updated_at: "2026-01-01T00:00:00Z",
    },
  };
}

function workspace(): object {
  return { created_at: "2026-01-01T00:00:00Z", id: WORKSPACE_ID, name: "Policy research", owner_user_id: USER_ID, updated_at: "2026-01-01T00:00:00Z" };
}

function documentRecord(): object {
  return { created_at: "2026-01-01T00:00:00Z", created_by_user_id: USER_ID, current_version_id: VERSION_ID, current_version_number: 1, id: DOCUMENT_ID, media_type: "application/pdf", size_bytes: 2048, source_filename: "policy.pdf", status: "ready", title: "Policy update", updated_at: "2026-01-01T00:00:02Z", upload_status: "ready", workspace_id: WORKSPACE_ID };
}

function ingestionJob(): object {
  return { attempt_count: 1, cancel_requested_at: null, completed_at: "2026-01-01T00:00:02Z", created_at: "2026-01-01T00:00:00Z", document_id: DOCUMENT_ID, document_version_id: VERSION_ID, failure_code: null, heartbeat_at: "2026-01-01T00:00:02Z", id: JOB_ID, max_attempts: 3, progress_percent: 100, requested_by_user_id: USER_ID, stage: "completed", started_at: "2026-01-01T00:00:01Z", status: "completed", updated_at: "2026-01-01T00:00:02Z", workspace_id: WORKSPACE_ID };
}

function conversation(): object {
  return { created_at: "2026-01-01T00:00:00Z", created_by_user_id: USER_ID, id: CONVERSATION_ID, title: "Policy review", updated_at: "2026-01-01T00:00:03Z", workspace_id: WORKSPACE_ID };
}

function messages(): object[] {
  return [
    { content: "What changed?", created_at: "2026-01-01T00:00:02Z", id: USER_MESSAGE_ID, model_name: null, role: "user", sequence_number: 1 },
    { content: "The policy changed in 2026.", created_at: "2026-01-01T00:00:03Z", id: ASSISTANT_MESSAGE_ID, model_name: null, role: "assistant", sequence_number: 2 },
  ];
}

function streamBody(): string {
  return [
    `id: 1\nevent: accepted\ndata: {"run_id":"${RUN_ID}","source_message_id":"${USER_MESSAGE_ID}"}\n\n`,
    `id: 2\nevent: agent_step\ndata: {"run_id":"${RUN_ID}","ordinal":1,"node":"supervisor_plan","status":"succeeded","detail":"planned"}\n\n`,
    `id: 3\nevent: answer_delta\ndata: {"run_id":"${RUN_ID}","text":"The policy changed in 2026."}\n\n`,
    `id: 4\nevent: completed\ndata: {"run_id":"${RUN_ID}","message_id":"${ASSISTANT_MESSAGE_ID}","outcome":"answered"}\n\n`,
  ].join("");
}

function run(): object {
  return { completed_at: "2026-01-01T00:00:04Z", conversation_id: CONVERSATION_ID, created_at: "2026-01-01T00:00:02Z", graph_version: "agent-graph-v1", id: RUN_ID, started_at: "2026-01-01T00:00:02Z", status: "succeeded", triggered_by_message_id: USER_MESSAGE_ID, updated_at: "2026-01-01T00:00:04Z", workspace_id: WORKSPACE_ID };
}

function runSteps(): object {
  return { items: [{ completed_at: "2026-01-01T00:00:03Z", id: "a0000000-0000-0000-0000-000000000001", input_payload: {}, name: "supervisor_plan", output_payload: {}, sequence_number: 1, started_at: "2026-01-01T00:00:02Z", status: "succeeded" }], run_id: RUN_ID, total: 1 };
}

function retrieval(): object {
  const hit = { dense_rank: 1, dense_score: 0.91, document_id: DOCUMENT_ID, document_page_id: "b0000000-0000-0000-0000-000000000001", document_version_id: VERSION_ID, evidence_id: "c0000000-0000-0000-0000-000000000001", fused_rank: 1, id: "d0000000-0000-0000-0000-000000000001", modality: "text", parent_id: "e0000000-0000-0000-0000-000000000001", payload_snapshot: { content: "The policy changed in 2026 on page 4.", page_number: 4 }, point_id: "f0000000-0000-0000-0000-000000000001", rerank_rank: 1, rerank_score: 0.94, rrf_score: 0.8, selected: true, selected_rank: 1, sparse_rank: 1, sparse_score: 0.8 };
  const visualHit = { dense_rank: 2, dense_score: 0.88, document_id: DOCUMENT_ID, document_page_id: "b0000000-0000-0000-0000-000000000001", document_version_id: VERSION_ID, evidence_id: VISUAL_ASSET_ID, fused_rank: 2, id: "d0000000-0000-0000-0000-000000000002", modality: "image", parent_id: "e0000000-0000-0000-0000-000000000002", payload_snapshot: { content: "A policy-change chart on page 4.", page_number: 4, visual_asset_id: VISUAL_ASSET_ID }, point_id: "f0000000-0000-0000-0000-000000000002", rerank_rank: 2, rerank_score: 0.9, rrf_score: 0.75, selected: true, selected_rank: 2, sparse_rank: null, sparse_score: null };
  return { items: [{ consumed_tokens: 80, created_at: "2026-01-01T00:00:03Z", decision: "accepted", dense_candidate_count: 10, dense_model_version: "dense-v1", diagnostics: {}, fused_candidate_count: 12, hits: [hit, visualHit], id: "11000000-0000-0000-0000-000000000001", min_relevance_score: 0.6, modalities: ["text", "image"], requested_by_user_id: USER_ID, reranked_candidate_count: 5, reranker_model_version: "rerank-v1", selected_candidate_count: 2, selected_document_ids: [DOCUMENT_ID], selected_version_ids: [VERSION_ID], sparse_candidate_count: 8, sparse_model_version: "sparse-v1", token_budget: 500 }], run_id: RUN_ID, total: 1 };
}

function feedback(): object {
  return { comment: null, created_at: "2026-01-01T00:00:05Z", id: "12000000-0000-0000-0000-000000000001", message_id: ASSISTANT_MESSAGE_ID, rating: 1, updated_at: "2026-01-01T00:00:05Z", user_id: USER_ID, workspace_id: WORKSPACE_ID };
}
