"use client";

import { useState } from "react";
import type { SyntheticEvent } from "react";

import { ApiRequestError } from "../lib/api-client";
import { login, register } from "../services/auth";
import type { Session } from "../types/api";
import { Button } from "./ui/button";

type AuthMode = "login" | "register";

export function AuthPanel({
  initialError,
  onAuthenticated,
}: Readonly<{
  initialError?: string;
  onAuthenticated: (session: Session) => void;
}>) {
  const [mode, setMode] = useState<AuthMode>("login");
  const [error, setError] = useState<string | undefined>(initialError);
  const [pending, setPending] = useState(false);

  async function handleSubmit(
    event: SyntheticEvent<HTMLFormElement, SubmitEvent>,
  ): Promise<void> {
    event.preventDefault();
    setError(undefined);
    setPending(true);
    const form = new FormData(event.currentTarget);
    const email = readFormText(form, "email").trim();
    const password = readFormText(form, "password");
    try {
      const session =
        mode === "login"
          ? await login({ email, password })
          : await register({
              display_name: readFormText(form, "displayName").trim(),
              email,
              password,
            });
      onAuthenticated(session);
    } catch (caught) {
      setError(
        caught instanceof ApiRequestError
          ? caught.message
          : "The authentication service is unavailable. Please try again.",
      );
    } finally {
      setPending(false);
    }
  }

  function selectMode(nextMode: AuthMode): void {
    setError(undefined);
    setMode(nextMode);
  }

  return (
    <main className="auth-page">
      <section className="auth-story" aria-labelledby="auth-story-title">
        <a className="brand brand--light" href="#auth-form" aria-label="Lattice sign in">
          <span className="brand-mark brand-mark--light" aria-hidden="true">
            L
          </span>
          <span>Lattice</span>
        </a>
        <div>
          <p className="eyebrow eyebrow--light">Grounded multimodal research</p>
          <h1 id="auth-story-title">Evidence you can inspect. Answers you can trust.</h1>
          <p>
            Keep every document, agent decision, and citation inside a workspace with a complete
            evidence trail.
          </p>
        </div>
        <p className="auth-footnote">Private by workspace · Built for traceability</p>
      </section>

      <section className="auth-form-panel" id="auth-form" aria-labelledby="auth-form-title">
        <div className="auth-card">
          <div className="auth-tabs" aria-label="Authentication mode" role="tablist">
            <button
              aria-selected={mode === "login"}
              className={mode === "login" ? "auth-tab auth-tab--active" : "auth-tab"}
              onClick={() => {
                selectMode("login");
              }}
              role="tab"
              type="button"
            >
              Sign in
            </button>
            <button
              aria-selected={mode === "register"}
              className={mode === "register" ? "auth-tab auth-tab--active" : "auth-tab"}
              onClick={() => {
                selectMode("register");
              }}
              role="tab"
              type="button"
            >
              Create account
            </button>
          </div>

          <div className="auth-heading">
            <p className="eyebrow">Secure workspace access</p>
            <h2 id="auth-form-title">
              {mode === "login" ? "Welcome back" : "Create your account"}
            </h2>
            <p>
              {mode === "login"
                ? "Continue to your research workspaces."
                : "Start with a private workspace for your sources."}
            </p>
          </div>

          <form
            className="form-stack"
            onSubmit={(event) => {
              void handleSubmit(event);
            }}
          >
            {mode === "register" && (
              <label className="field">
                <span>Display name</span>
                <input
                  autoComplete="name"
                  maxLength={200}
                  name="displayName"
                  placeholder="Ada Lovelace"
                  required
                />
              </label>
            )}
            <label className="field">
              <span>Email address</span>
              <input
                autoComplete="email"
                name="email"
                placeholder="you@example.com"
                required
                type="email"
              />
            </label>
            <label className="field">
              <span>Password</span>
              <input
                aria-describedby={mode === "register" ? "password-help" : undefined}
                autoComplete={mode === "login" ? "current-password" : "new-password"}
                minLength={mode === "register" ? 12 : 1}
                name="password"
                required
                type="password"
              />
              {mode === "register" && (
                <small id="password-help">Use at least 12 characters.</small>
              )}
            </label>

            {error !== undefined && (
              <p className="form-error" role="alert">
                {error}
              </p>
            )}

            <Button disabled={pending} type="submit">
              {pending
                ? "Please wait…"
                : mode === "login"
                  ? "Sign in securely"
                  : "Create account"}
            </Button>
          </form>
        </div>
      </section>
    </main>
  );
}

function readFormText(form: FormData, name: string): string {
  const value = form.get(name);
  return typeof value === "string" ? value : "";
}
