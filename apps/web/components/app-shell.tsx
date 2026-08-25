import type { ReactNode } from "react";

const navigation = ["Overview", "Documents", "Conversations", "Run inspector"] as const;

export function AppShell({ children }: Readonly<{ children: ReactNode }>) {
  return (
    <div className="app-frame">
      <header className="topbar">
        <a className="brand" href="#main-content" aria-label="Lattice home">
          <span className="brand-mark" aria-hidden="true">
            L
          </span>
          <span>Lattice</span>
        </a>
        <span className="topbar-note">Multimodal research workspace</span>
      </header>

      <div className="workspace-frame">
        <aside className="sidebar">
          <nav aria-label="Primary navigation">
            <ul className="nav-list">
              {navigation.map((item, index) => (
                <li key={item}>
                  <span className={index === 0 ? "nav-item nav-item--active" : "nav-item"}>
                    <span className="nav-dot" aria-hidden="true" />
                    {item}
                  </span>
                </li>
              ))}
            </ul>
          </nav>
          <p className="sidebar-caption">Phase 13 · Frontend foundation</p>
        </aside>
        <main className="content" id="main-content">
          {children}
        </main>
      </div>
    </div>
  );
}
