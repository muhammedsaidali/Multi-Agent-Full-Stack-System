import type { ReactNode } from "react";

const navigation = ["Overview", "Documents", "Conversations", "Run inspector"] as const;

type AppShellProps = Readonly<{
  children: ReactNode;
  identity?: string;
  onLogout?: () => void;
}>;

export function AppShell({ children, identity, onLogout }: AppShellProps) {
  return (
    <div className="app-frame">
      <header className="topbar">
        <a className="brand" href="#main-content" aria-label="Lattice home">
          <span className="brand-mark" aria-hidden="true">
            L
          </span>
          <span>Lattice</span>
        </a>
        {identity === undefined ? (
          <span className="topbar-note">Multimodal research workspace</span>
        ) : (
          <div className="identity-menu">
            <span className="identity-avatar" aria-hidden="true">
              {identity.slice(0, 1).toUpperCase()}
            </span>
            <span className="identity-name">{identity}</span>
            <button className="text-button" onClick={onLogout} type="button">
              Log out
            </button>
          </div>
        )}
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
          <p className="sidebar-caption">Phase 13 · Product interface</p>
        </aside>
        <main className="content" id="main-content">
          {children}
        </main>
      </div>
    </div>
  );
}
