"use client";

import { useEffect, useState } from "react";

import { ApiRequestError } from "../lib/api-client";
import { getSession } from "../services/auth";
import type { Session } from "../types/api";
import { AuthPanel } from "./auth-panel";
import { WorkspaceDashboard } from "./workspace-dashboard";

type SessionState =
  | Readonly<{ kind: "loading" }>
  | Readonly<{ kind: "guest"; message?: string }>
  | Readonly<{ kind: "authenticated"; session: Session }>;

export function WorkspaceApplication() {
  const [state, setState] = useState<SessionState>({ kind: "loading" });

  useEffect(() => {
    let active = true;
    void getSession()
      .then((session) => {
        if (active) {
          setState({ kind: "authenticated", session });
        }
      })
      .catch((caught: unknown) => {
        if (!active) {
          return;
        }
        const message =
          caught instanceof ApiRequestError && caught.status !== 401
            ? "We could not restore your session. You can sign in again below."
            : undefined;
        setState(message === undefined ? { kind: "guest" } : { kind: "guest", message });
      });
    return () => {
      active = false;
    };
  }, []);

  if (state.kind === "loading") {
    return (
      <main className="session-loading" aria-busy="true" aria-label="Restoring session">
        <span className="brand-mark" aria-hidden="true">
          L
        </span>
        <p>Restoring your workspace…</p>
      </main>
    );
  }
  if (state.kind === "guest") {
    return (
      <AuthPanel
        {...(state.message === undefined ? {} : { initialError: state.message })}
        onAuthenticated={(session) => {
          setState({ kind: "authenticated", session });
        }}
      />
    );
  }
  return (
    <WorkspaceDashboard
      onSessionEnded={() => {
        setState({ kind: "guest" });
      }}
      session={state.session}
    />
  );
}
