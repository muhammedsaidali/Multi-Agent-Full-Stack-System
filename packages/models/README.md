# Model Gateway

All application model interactions use `ModelGateway`. The gateway accepts a `ModelProvider`, allowing production code to use Ollama and tests to inject deterministic in-memory providers without a running model service.

## Configuration

Copy `.env.example` to `.env` and configure these required values:

- `OLLAMA_BASE_URL`
- `OLLAMA_TEXT_MODEL`
- `OLLAMA_VISION_MODEL`
- `OLLAMA_EMBEDDING_MODEL`
- `OLLAMA_CONTEXT_LIMIT`
- `OLLAMA_REQUEST_TIMEOUT_SECONDS`
- `OLLAMA_MAX_RETRIES`

Settings and the Ollama client load lazily. Importing application modules does not read configuration, contact Ollama, or initialize a model.

## Application usage

```python
from packages.models import create_model_gateway

gateway = create_model_gateway()
health = gateway.ensure_ready()
answer = gateway.generate_text("Reply with one sentence.")
```

The gateway also exposes `generate_structured()`, `generate_embedding()`, and `analyze_image()`. A retry value of `2` permits one initial attempt plus two retries. Controlled failures use `ModelConnectionError`, `ModelUnavailableError`, `ModelTimeoutError`, or `ModelResponseError`.

## Deterministic tests

Pass a provider implementing `ModelProvider` to `create_model_gateway(provider=fake)`. This path does not load settings or create an Ollama client, so unit tests remain deterministic.

## Live acceptance

After configuring `.env` and starting Ollama, run the opt-in integration suite:

```powershell
$env:RUN_OLLAMA_INTEGRATION = "1"
python -m pytest tests/integration/test_ollama_model_gateway.py -m "integration and slow"
```

The default test suite skips this module so CI and unit tests never require a local Ollama process.
