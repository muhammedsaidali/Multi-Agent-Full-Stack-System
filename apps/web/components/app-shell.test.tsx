import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { AppShell } from "./app-shell";

describe("AppShell", () => {
  it("exposes one primary navigation and a named content landmark", () => {
    render(
      <AppShell>
        <h1>Workspace overview</h1>
      </AppShell>,
    );

    expect(screen.getByRole("navigation", { name: "Primary navigation" })).toBeVisible();
    expect(screen.getByRole("main")).toContainElement(
      screen.getByRole("heading", { name: "Workspace overview" }),
    );
    expect(screen.getByRole("link", { name: "Lattice home" })).toHaveAttribute(
      "href",
      "#main-content",
    );
  });
});
