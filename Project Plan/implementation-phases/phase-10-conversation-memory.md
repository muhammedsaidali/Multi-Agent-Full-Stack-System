# Phase 10 - Conversation Memory

Status: `Ready for review`
Branch: `phase-10/conversation-memory`  
Depends on: Phase 09 complete
Pull request: [#11](https://github.com/muhammedsaidali/Multi-Agent-Full-Stack-System/pull/11)

Verification: [Phase 10 test report](phase-10-test-report.md)

## Outcome

Multi-turn conversations persist and resolve context without mixing workspaces or flooding prompts.

## Scope

- Store workspace-owned conversations/messages and titles in PostgreSQL.
- Rewrite contextual follow-ups into standalone queries and record influencing messages.
- Keep recent turns, summarize/select older history within token limits, and separate memory from retrieved evidence.
- Support deletion and defend against malicious prior-message instructions.

## Required verification

- TC-10.1 follow-up; TC-10.2 pronoun resolution; TC-10.3 new-topic detection.
- TC-10.4 long context; TC-10.5 restart persistence; TC-10.6 workspace isolation.
- TC-10.7 deleted conversation; TC-10.8 memory poisoning.

## Exit gate

Follow-ups work reliably while memory remains bounded and isolated by conversation and workspace.

## Explicitly deferred

No LangGraph supervisor or specialized agents.
