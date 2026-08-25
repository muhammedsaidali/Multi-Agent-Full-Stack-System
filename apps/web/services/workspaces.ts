import { apiRequest } from "../lib/api-client";
import type { Workspace, WorkspaceList } from "../types/api";

export function listWorkspaces(): Promise<WorkspaceList> {
  return apiRequest<WorkspaceList>("workspaces");
}

export function createWorkspace(name: string): Promise<Workspace> {
  return apiRequest<Workspace>("workspaces", {
    body: JSON.stringify({ name }),
    method: "POST",
  });
}
