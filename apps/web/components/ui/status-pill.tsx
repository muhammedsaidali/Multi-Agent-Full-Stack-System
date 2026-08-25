import type { ReactNode } from "react";

export function StatusPill({ children }: Readonly<{ children: ReactNode }>) {
  return <span className="status-pill">{children}</span>;
}
