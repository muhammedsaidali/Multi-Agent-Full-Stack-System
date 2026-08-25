import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { DocumentRecord, IngestionJob, Workspace } from "../types/api";
import { DocumentLibrary } from "./document-library";

const mocks = vi.hoisted(() => ({
  cancelIngestionJob: vi.fn(),
  deleteDocument: vi.fn(),
  getIngestionJob: vi.fn(),
  listDocuments: vi.fn(),
  reindexDocument: vi.fn(),
  uploadDocument: vi.fn(),
}));

vi.mock("../services/documents", () => mocks);

const workspace: Workspace = {
  created_at: "2026-01-01T00:00:00Z",
  id: "workspace-1",
  name: "Research",
  owner_user_id: "user-1",
  updated_at: "2026-01-01T00:00:00Z",
};

const document: DocumentRecord = {
  created_at: "2026-02-01T00:00:00Z",
  created_by_user_id: "user-1",
  current_version_id: "version-1",
  current_version_number: 1,
  id: "document-1",
  media_type: "application/pdf",
  size_bytes: 1_048_576,
  source_filename: "research.pdf",
  status: "ready",
  title: "Research report",
  updated_at: "2026-02-01T00:00:00Z",
  upload_status: "ready",
  workspace_id: "workspace-1",
};

const completedJob: IngestionJob = {
  attempt_count: 1,
  cancel_requested_at: null,
  completed_at: "2026-02-01T00:01:00Z",
  created_at: "2026-02-01T00:00:00Z",
  document_id: "document-1",
  document_version_id: "version-1",
  failure_code: null,
  heartbeat_at: "2026-02-01T00:01:00Z",
  id: "job-1",
  max_attempts: 3,
  progress_percent: 100,
  requested_by_user_id: "user-1",
  stage: "completed",
  started_at: "2026-02-01T00:00:01Z",
  status: "completed",
  updated_at: "2026-02-01T00:01:00Z",
  workspace_id: "workspace-1",
};

beforeEach(() => {
  for (const mock of Object.values(mocks)) {
    mock.mockReset();
  }
  mocks.listDocuments.mockResolvedValue({ items: [document], total: 1 });
});

describe("DocumentLibrary", () => {
  it("shows metadata, selects ready sources, and confirms deletion", async () => {
    mocks.deleteDocument.mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(<DocumentLibrary workspace={workspace} />);

    expect(await screen.findByText("Research report")).toBeVisible();
    await user.click(screen.getByLabelText("Use Research report as source"));
    expect(screen.getByText("1 sources selected")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Details" }));
    expect(screen.getByText("research.pdf")).toBeVisible();

    await user.click(screen.getByRole("button", { name: "Delete" }));
    await user.click(screen.getByRole("button", { name: "Confirm delete" }));

    await waitFor(() => {
      expect(mocks.deleteDocument).toHaveBeenCalledWith("workspace-1", "document-1");
      expect(screen.queryByText("Research report")).not.toBeInTheDocument();
    });
  });

  it("uploads with progress and follows the durable ingestion job", async () => {
    mocks.uploadDocument.mockImplementation(
      (details: Readonly<{ onProgress: (percent: number) => void }>) => {
        details.onProgress(60);
        return Promise.resolve({
          document_created: true,
          document_id: "document-1",
          document_version_id: "version-1",
          enqueued: true,
          job_created: true,
          job_id: "job-1",
        });
      },
    );
    mocks.getIngestionJob.mockResolvedValue(completedJob);
    const user = userEvent.setup();
    render(<DocumentLibrary workspace={workspace} />);

    await screen.findByText("Research report");
    await user.type(screen.getByLabelText("Document title"), "New source");
    const fileInput = screen.getByLabelText<HTMLInputElement>("Choose file");
    await user.upload(fileInput, new File(["content"], "source.pdf", { type: "application/pdf" }));
    expect(fileInput.files).toHaveLength(1);
    const submitButton = screen.getByRole("button", { name: "Upload and process" });
    const uploadForm = submitButton.closest("form");
    if (uploadForm === null) {
      throw new Error("Upload form was not rendered.");
    }
    fireEvent.submit(uploadForm);

    await waitFor(() => {
      expect(mocks.uploadDocument).toHaveBeenCalledOnce();
      expect(mocks.getIngestionJob).toHaveBeenCalledWith("workspace-1", "job-1");
    });
  });
});
