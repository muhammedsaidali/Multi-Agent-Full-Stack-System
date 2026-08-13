# Phase 14 - Security Hardening

Status: `Not started`  
Branch: `phase-14/security`  
Depends on: Phase 13 complete

## Outcome

Authorization, file handling, URL access, prompts, logs, dependencies, and containers withstand adversarial tests.

## Scope

- Add secure authentication/token handling and owner/admin/member/viewer roles.
- Authorize every resource and enforce tenant filters in Qdrant and signed object access.
- Add rate limits, upload restrictions, audit logs, secure headers/CORS, and secret redaction.
- Block SSRF to localhost, loopback/private/metadata destinations, unsafe schemes, and redirect/DNS rebinding paths; bound size/time.
- Add prompt-injection defenses plus dependency and container scanning.

## Required verification

- TC-14.1 API isolation; TC-14.2 vector isolation; TC-14.3 citation isolation.
- TC-14.4 expired token; TC-14.5 roles; TC-14.6 file signature; TC-14.7 traversal.
- TC-14.8 localhost; TC-14.9 private ranges; TC-14.10 metadata; TC-14.11 redirect.
- TC-14.12 PDF prompt injection; TC-14.13 rate limit; TC-14.14 log redaction.

## Exit gate

No critical authorization, upload, or SSRF test is failing. Deployment work remains blocked otherwise.
