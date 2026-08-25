"use client";

import { useEffect, useState } from "react";

import { ApiRequestError } from "../lib/api-client";
import { getRun, listRunRetrieval, listRunSteps } from "../services/chat";
import type { AgentRun, AgentStep, RetrievalEvent } from "../types/api";

export function RunInspector({
  runId,
  workspaceId,
}: Readonly<{ runId: string; workspaceId: string }>) {
  const [run, setRun] = useState<AgentRun | undefined>();
  const [steps, setSteps] = useState<readonly AgentStep[]>([]);
  const [retrieval, setRetrieval] = useState<readonly RetrievalEvent[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | undefined>();
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let active = true;
    void Promise.all([
      getRun(workspaceId, runId),
      listRunSteps(workspaceId, runId),
      listRunRetrieval(workspaceId, runId),
    ])
      .then(([runResponse, stepResponse, retrievalResponse]) => {
        if (active) {
          setRun(runResponse);
          setSteps(stepResponse.items);
          setRetrieval(retrievalResponse.items);
          setError(undefined);
        }
      })
      .catch((caught: unknown) => {
        if (active) {
          setError(
            caught instanceof ApiRequestError
              ? caught.message
              : "Run diagnostics could not be loaded.",
          );
        }
      })
      .finally(() => {
        if (active) {
          setLoading(false);
        }
      });
    return () => {
      active = false;
    };
  }, [reloadKey, runId, workspaceId]);

  const selectedHits = retrieval.flatMap((event) => event.hits.filter((hit) => hit.selected));
  const consumedTokens = retrieval.reduce((total, event) => total + event.consumed_tokens, 0);
  const tokenBudget = retrieval.reduce((total, event) => total + event.token_budget, 0);
  const elapsed = duration(run?.started_at, run?.completed_at);

  return (
    <section className="run-inspector" aria-labelledby="run-inspector-heading">
      <div className="run-inspector-heading">
        <div>
          <p className="eyebrow">Latest execution</p>
          <h3 id="run-inspector-heading">Run inspector</h3>
        </div>
        {run !== undefined && <span className={`run-status run-status--${run.status}`}>{run.status}</span>}
      </div>

      {loading && <p className="inspector-state">Loading durable diagnostics…</p>}
      {error !== undefined && (
        <div className="inline-error" role="alert">
          <p>{error}</p>
          <button
            className="text-button"
            onClick={() => {
              setLoading(true);
              setReloadKey((current) => current + 1);
            }}
            type="button"
          >
            Retry diagnostics
          </button>
        </div>
      )}

      {!loading && run !== undefined && (
        <>
          <dl className="run-metrics">
            <div><dt>Graph</dt><dd>{run.graph_version}</dd></div>
            <div><dt>Duration</dt><dd>{elapsed}</dd></div>
            <div><dt>Retrievals</dt><dd>{retrieval.length}</dd></div>
            <div><dt>Selected evidence</dt><dd>{selectedHits.length}</dd></div>
            <div><dt>Token use</dt><dd>{consumedTokens} / {tokenBudget}</dd></div>
          </dl>

          <div className="inspector-grid">
            <section aria-labelledby="trajectory-heading">
              <h4 id="trajectory-heading">Ordered trajectory</h4>
              {steps.length === 0 ? <p>No durable steps were recorded.</p> : (
                <ol className="trajectory-list">
                  {steps.map((step) => (
                    <li key={step.id}>
                      <span>{step.sequence_number}</span>
                      <div><strong>{humanize(step.name)}</strong><small>{step.status} · {duration(step.started_at, step.completed_at)}</small></div>
                    </li>
                  ))}
                </ol>
              )}
            </section>

            <section aria-labelledby="retrieval-heading">
              <h4 id="retrieval-heading">Retrieval quality</h4>
              {retrieval.length === 0 ? <p>No retrieval attempts were recorded.</p> : retrieval.map((event, index) => (
                <article className="retrieval-summary" key={event.id}>
                  <div><strong>Attempt {(index + 1).toString()}</strong><span>{humanize(event.decision)}</span></div>
                  <dl>
                    <div><dt>Dense / sparse</dt><dd>{event.dense_candidate_count} / {event.sparse_candidate_count}</dd></div>
                    <div><dt>Fused / reranked</dt><dd>{event.fused_candidate_count} / {event.reranked_candidate_count}</dd></div>
                    <div><dt>Selected</dt><dd>{event.selected_candidate_count}</dd></div>
                    <div><dt>Min relevance</dt><dd>{event.min_relevance_score.toFixed(2)}</dd></div>
                  </dl>
                </article>
              ))}
            </section>
          </div>

          {selectedHits.length > 0 && (
            <div className="evidence-table-wrap">
              <table className="evidence-table">
                <caption>Selected retrieval evidence</caption>
                <thead><tr><th>Rank</th><th>Modality</th><th>Page</th><th>Rerank score</th><th>Evidence</th></tr></thead>
                <tbody>
                  {selectedHits.map((hit) => (
                    <tr key={hit.id}>
                      <td>{hit.selected_rank ?? "—"}</td>
                      <td>{hit.modality}</td>
                      <td>{snapshotNumber(hit.payload_snapshot, "page_number") ?? "Visual"}</td>
                      <td>{hit.rerank_score.toFixed(3)}</td>
                      <td>{shortIdentifier(hit.evidence_id)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </section>
  );
}

function duration(start: string | null | undefined, end: string | null | undefined): string {
  if (start === null || start === undefined || end === null || end === undefined) {
    return "—";
  }
  const milliseconds = Date.parse(end) - Date.parse(start);
  return Number.isFinite(milliseconds) && milliseconds >= 0
    ? `${(milliseconds / 1000).toFixed(2)}s`
    : "—";
}

function snapshotNumber(payload: Readonly<Record<string, unknown>>, key: string): number | undefined {
  const value = payload[key];
  return typeof value === "number" ? value : undefined;
}

function shortIdentifier(value: string): string {
  return value.length > 12 ? `${value.slice(0, 8)}…` : value;
}

function humanize(value: string): string {
  return value.replaceAll("_", " ").replace(/^./u, (character) => character.toUpperCase());
}
