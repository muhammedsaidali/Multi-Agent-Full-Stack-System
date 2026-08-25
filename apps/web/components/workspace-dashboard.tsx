"use client";

import { useEffect, useState } from "react";
import type { SyntheticEvent } from "react";

import { ApiRequestError } from "../lib/api-client";
import { logout } from "../services/auth";
import { createWorkspace, listWorkspaces } from "../services/workspaces";
import type { Session, Workspace } from "../types/api";
import { AppShell } from "./app-shell";
import { ChatWorkspace } from "./chat-workspace";
import { DocumentLibrary } from "./document-library";
import { Button } from "./ui/button";
import { StatusPill } from "./ui/status-pill";

export function WorkspaceDashboard({
  onSessionEnded,
  session,
}: Readonly<{ onSessionEnded: () => void; session: Session }>) {
  const [workspaces, setWorkspaces] = useState<readonly Workspace[]>([]);
  const [selectedWorkspaceId, setSelectedWorkspaceId] = useState<string | undefined>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | undefined>();
  const [creating, setCreating] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);
  const [selectedDocumentIds, setSelectedDocumentIds] = useState<readonly string[]>([]);

  useEffect(() => {
    let active = true;
    void listWorkspaces()
      .then((response) => {
        if (!active) {
          return;
        }
        setWorkspaces(response.items);
        setSelectedWorkspaceId((current) => current ?? response.items[0]?.id);
      })
      .catch((caught: unknown) => {
        if (!active) {
          return;
        }
        if (caught instanceof ApiRequestError && caught.status === 401) {
          onSessionEnded();
          return;
        }
        setError(
          caught instanceof ApiRequestError
            ? caught.message
            : "Workspaces could not be loaded. Please try again.",
        );
      })
      .finally(() => {
        if (active) {
          setLoading(false);
        }
      });
    return () => {
      active = false;
    };
  }, [onSessionEnded, reloadKey]);

  async function handleCreate(
    event: SyntheticEvent<HTMLFormElement, SubmitEvent>,
  ): Promise<void> {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const workspaceName = data.get("workspaceName");
    const name = typeof workspaceName === "string" ? workspaceName.trim() : "";
    if (name.length === 0) {
      return;
    }
    setCreating(true);
    setError(undefined);
    try {
      const workspace = await createWorkspace(name);
      setWorkspaces((current) => [...current, workspace]);
      setSelectedWorkspaceId(workspace.id);
      setSelectedDocumentIds([]);
      form.reset();
    } catch (caught) {
      setError(
        caught instanceof ApiRequestError
          ? caught.message
          : "The workspace could not be created. Please try again.",
      );
    } finally {
      setCreating(false);
    }
  }

  async function handleLogout(): Promise<void> {
    setLoggingOut(true);
    try {
      await logout();
    } finally {
      onSessionEnded();
    }
  }

  const selectedWorkspace = workspaces.find((workspace) => workspace.id === selectedWorkspaceId);

  return (
    <AppShell
      identity={session.user.display_name}
      onLogout={() => {
        void handleLogout();
      }}
    >
      <section className="dashboard-heading" aria-labelledby="dashboard-title">
        <div>
          <StatusPill>Authenticated</StatusPill>
          <p className="eyebrow">Workspace dashboard</p>
          <h1 id="dashboard-title">Good to see you, {session.user.display_name}.</h1>
          <p className="hero-copy">
            Choose a workspace to continue, or create a private home for a new research project.
          </p>
        </div>
        <div className="session-detail">
          <span>Signed in as</span>
          <strong>{session.user.email}</strong>
          {loggingOut && <small>Closing session…</small>}
        </div>
      </section>

      <section className="workspace-panel" aria-labelledby="workspace-heading">
        <div className="section-heading">
          <div>
            <p className="eyebrow">Your research spaces</p>
            <h2 id="workspace-heading">Workspaces</h2>
          </div>
          <span className="workspace-count">
            {workspaces.length} {workspaces.length === 1 ? "workspace" : "workspaces"}
          </span>
        </div>

        {error !== undefined && (
          <div className="inline-error" role="alert">
            <p>{error}</p>
            <Button
              onClick={() => {
                setLoading(true);
                setError(undefined);
                setReloadKey((current) => current + 1);
              }}
              tone="quiet"
            >
              Try again
            </Button>
          </div>
        )}

        <div className="workspace-layout">
          <div className="workspace-list" aria-busy={loading}>
            {loading && <p className="empty-state">Loading workspaces…</p>}
            {!loading && workspaces.length === 0 && (
              <div className="empty-state">
                <strong>No workspaces yet</strong>
                <p>Create one to begin organizing sources and conversations.</p>
              </div>
            )}
            {workspaces.map((workspace) => (
              <button
                aria-pressed={workspace.id === selectedWorkspaceId}
                className={
                  workspace.id === selectedWorkspaceId
                    ? "workspace-row workspace-row--selected"
                    : "workspace-row"
                }
                key={workspace.id}
                onClick={() => {
                  setSelectedWorkspaceId(workspace.id);
                  setSelectedDocumentIds([]);
                }}
                type="button"
              >
                <span className="workspace-glyph" aria-hidden="true">
                  {workspace.name.slice(0, 1).toUpperCase()}
                </span>
                <span>
                  <strong>{workspace.name}</strong>
                  <small>Created {new Date(workspace.created_at).toLocaleDateString()}</small>
                </span>
                <span className="row-arrow" aria-hidden="true">
                  →
                </span>
              </button>
            ))}
          </div>

          <aside className="workspace-create" aria-labelledby="create-workspace-heading">
            <p className="eyebrow">New project</p>
            <h3 id="create-workspace-heading">Create a workspace</h3>
            <p>Each workspace has an isolated document library, conversations, and run history.</p>
            <form
              className="form-stack form-stack--compact"
              onSubmit={(event) => {
                void handleCreate(event);
              }}
            >
              <label className="field">
                <span>Workspace name</span>
                <input
                  maxLength={200}
                  name="workspaceName"
                  placeholder="Market landscape"
                  required
                />
              </label>
              <Button disabled={creating} type="submit">
                {creating ? "Creating…" : "Create workspace"}
              </Button>
            </form>
          </aside>
        </div>
      </section>

      {selectedWorkspace !== undefined && (
        <>
          <DocumentLibrary
            onSourceSelectionChange={setSelectedDocumentIds}
            workspace={selectedWorkspace}
          />
          <ChatWorkspace
            key={selectedWorkspace.id}
            selectedDocumentIds={selectedDocumentIds}
            workspace={selectedWorkspace}
          />
        </>
      )}
    </AppShell>
  );
}
