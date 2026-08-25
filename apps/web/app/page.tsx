import { AppShell } from "../components/app-shell";
import { Button } from "../components/ui/button";
import { StatusPill } from "../components/ui/status-pill";

const foundations = [
  {
    detail: "Next.js application routing and a responsive, accessible shell.",
    label: "Application",
  },
  {
    detail: "A typed client aligned to the FastAPI /v1 response and error contracts.",
    label: "API boundary",
  },
  {
    detail: "Strict linting, type checks, component tests, and browser-test wiring.",
    label: "Quality gates",
  },
] as const;

export default function HomePage() {
  return (
    <AppShell>
      <section className="hero" aria-labelledby="page-title">
        <div>
          <StatusPill>Foundation ready</StatusPill>
          <p className="eyebrow">Workspace overview</p>
          <h1 id="page-title">Trace every answer back to evidence.</h1>
          <p className="hero-copy">
            Lattice brings documents, multimodal retrieval, and grounded agent runs into one
            inspectable workspace.
          </p>
        </div>
        <div className="hero-actions" aria-label="Foundation actions">
          <Button type="button">Create workspace</Button>
          <Button type="button" tone="quiet">
            View API status
          </Button>
        </div>
      </section>

      <section className="foundation-panel" aria-labelledby="foundation-heading">
        <div className="section-heading">
          <div>
            <p className="eyebrow">Phase 13 · Checkpoint 1</p>
            <h2 id="foundation-heading">Frontend foundation</h2>
          </div>
          <span className="verified-mark">Verified locally</span>
        </div>
        <div className="foundation-grid">
          {foundations.map((foundation, index) => (
            <article className="foundation-card" key={foundation.label}>
              <span className="card-index" aria-hidden="true">
                0{index + 1}
              </span>
              <h3>{foundation.label}</h3>
              <p>{foundation.detail}</p>
            </article>
          ))}
        </div>
      </section>

      <aside className="next-step" aria-label="Next implementation checkpoint">
        <span className="next-step-mark" aria-hidden="true" />
        <div>
          <strong>Next checkpoint</strong>
          <p>Authentication and workspace selection will replace these inactive previews.</p>
        </div>
      </aside>
    </AppShell>
  );
}
