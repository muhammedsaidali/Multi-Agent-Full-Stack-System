# Infrastructure

Phase 16 provides a reproducible local container stack while keeping Ollama on the host during the
first deployment checkpoint.

## Prerequisites

- Docker Engine with Compose v2
- Ollama reachable on the host at port `11434`
- The text, embedding, and vision models named in `.env`

## Local stack

Create local configuration and replace the blank object-storage credentials with strong development
values:

```powershell
Copy-Item .env.example .env
```

Start the database, object store, queue, vector store, schema migration, API, worker, and web app:

```powershell
docker compose --env-file .env -f infrastructure/compose.yaml up --build -d
docker compose --env-file .env -f infrastructure/compose.yaml ps
```

The web application is available only on `http://127.0.0.1:8080`; FastAPI is available on
`http://127.0.0.1:8000`. PostgreSQL, Redis, MinIO, and Qdrant also bind only to loopback for local
inspection. The migration and object-storage initialization containers must finish successfully
before API and worker startup.
If a default host port is already reserved, change its corresponding `*_HOST_PORT` value in `.env`;
container-to-container ports remain unchanged.

To enable the optional **Cloud · Groq** choice in chat, create a Groq API key and set
`GROQ_API_KEY` in `.env` before starting the stack. The key remains in the API container and is
never sent to the browser. **Local · Ollama** remains the default, and document embeddings continue
to use the configured local Ollama embedding model for both chat choices.

Stop containers without deleting retained data:

```powershell
docker compose --env-file .env -f infrastructure/compose.yaml down
```

Do not use `down --volumes` for routine shutdown. The named volumes contain PostgreSQL, Redis,
MinIO, and Qdrant state.

## Current Phase 16 boundary

The API and web images run as non-root users and expose container health checks. Host Ollama,
production secrets, HTTPS ingress, backup/restore, rollback, and clean staging acceptance are handled
by later Phase 16 checkpoints.
