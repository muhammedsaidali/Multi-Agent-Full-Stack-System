import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { Session, Workspace } from "../types/api";
import { WorkspaceDashboard } from "./workspace-dashboard";

const { createWorkspaceMock, listWorkspacesMock, logoutMock } = vi.hoisted(() => ({
  createWorkspaceMock: vi.fn(),
  listWorkspacesMock: vi.fn(),
  logoutMock: vi.fn(),
}));

vi.mock("../services/auth", () => ({ logout: logoutMock }));
vi.mock("../services/workspaces", () => ({
  createWorkspace: createWorkspaceMock,
  listWorkspaces: listWorkspacesMock,
}));
vi.mock("./document-library", () => ({
  DocumentLibrary: () => <section>Document library</section>,
}));
vi.mock("./chat-workspace", () => ({
  ChatWorkspace: () => <section>Workspace chat</section>,
}));

const session: Session = {
  expires_at: "2030-01-01T00:00:00Z",
  user: {
    created_at: "2026-01-01T00:00:00Z",
    display_name: "Ada Lovelace",
    email: "ada@example.com",
    id: "user-1",
    is_active: true,
  },
};

const workspace: Workspace = {
  created_at: "2026-02-01T00:00:00Z",
  id: "workspace-1",
  name: "Research",
  owner_user_id: "user-1",
  updated_at: "2026-02-01T00:00:00Z",
};

beforeEach(() => {
  createWorkspaceMock.mockReset();
  listWorkspacesMock.mockReset();
  logoutMock.mockReset();
});

describe("WorkspaceDashboard", () => {
  it("lists and creates tenant-scoped workspaces", async () => {
    listWorkspacesMock.mockResolvedValue({ items: [workspace], total: 1 });
    createWorkspaceMock.mockResolvedValue({
      ...workspace,
      id: "workspace-2",
      name: "Market landscape",
    });
    const user = userEvent.setup();
    render(<WorkspaceDashboard onSessionEnded={vi.fn()} session={session} />);

    expect(await screen.findByText("Research")).toBeVisible();
    await user.type(screen.getByLabelText("Workspace name"), "Market landscape");
    await user.click(screen.getByRole("button", { name: "Create workspace" }));

    await waitFor(() => {
      expect(createWorkspaceMock).toHaveBeenCalledWith("Market landscape");
      expect(screen.getByText("Market landscape")).toBeVisible();
    });
  });

  it("revokes the session before returning to authentication", async () => {
    listWorkspacesMock.mockResolvedValue({ items: [], total: 0 });
    logoutMock.mockResolvedValue(undefined);
    const onSessionEnded = vi.fn();
    const user = userEvent.setup();
    render(<WorkspaceDashboard onSessionEnded={onSessionEnded} session={session} />);

    await user.click(screen.getByRole("button", { name: "Log out" }));

    await waitFor(() => {
      expect(logoutMock).toHaveBeenCalledOnce();
      expect(onSessionEnded).toHaveBeenCalledOnce();
    });
  });
});
