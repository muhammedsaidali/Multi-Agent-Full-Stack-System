import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { Session } from "../types/api";
import { AuthPanel } from "./auth-panel";

const { loginMock, registerMock } = vi.hoisted(() => ({
  loginMock: vi.fn(),
  registerMock: vi.fn(),
}));

vi.mock("../services/auth", () => ({ login: loginMock, register: registerMock }));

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

beforeEach(() => {
  loginMock.mockReset();
  registerMock.mockReset();
});

describe("AuthPanel", () => {
  it("submits the login contract and returns the public session", async () => {
    loginMock.mockResolvedValue(session);
    const onAuthenticated = vi.fn();
    const user = userEvent.setup();
    render(<AuthPanel onAuthenticated={onAuthenticated} />);

    await user.type(screen.getByLabelText("Email address"), "ada@example.com");
    await user.type(screen.getByLabelText("Password"), "correct horse battery staple");
    await user.click(screen.getByRole("button", { name: "Sign in securely" }));

    await waitFor(() => {
      expect(loginMock).toHaveBeenCalledWith({
        email: "ada@example.com",
        password: "correct horse battery staple",
      });
      expect(onAuthenticated).toHaveBeenCalledWith(session);
    });
  });

  it("switches to registration and enforces the backend password minimum", async () => {
    const user = userEvent.setup();
    render(<AuthPanel onAuthenticated={vi.fn()} />);

    await user.click(screen.getByRole("tab", { name: "Create account" }));

    expect(screen.getByLabelText("Display name")).toBeRequired();
    expect(screen.getByLabelText(/Password/u)).toHaveAttribute("minlength", "12");
    expect(screen.getByRole("button", { name: "Create account" })).toBeVisible();
  });
});
