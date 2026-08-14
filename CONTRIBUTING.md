# Contributing

## Phase discipline

Work on one project-plan phase at a time. Do not begin the next phase until the current phase passes its required tests, is reviewed, approved, and merged.

Use the branch name documented in `Project Plan/implementation-phases/`. Keep commits scoped to one tested task and preserve unrelated worktree changes.

## Development setup

```powershell
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements-dev.txt
npm install
```

Copy `.env.example` to `.env` for local overrides. Never commit `.env`, credentials, API keys, tokens, or production data.

## Validation

Run the complete local validation suite:

```powershell
python scripts/tasks.py validate
```

Individual tasks are available through `python scripts/tasks.py --list`. Before opening a pull request, also run pre-commit from the activated environment:

```powershell
$env:PRE_COMMIT_HOME = Join-Path (Get-Location) ".cache\pre-commit"
python scripts/tasks.py pre-commit
```

## Tests

Pytest markers are registered for `unit`, `integration`, `e2e`, `slow`, `security`, and `evaluation`. Use the narrowest applicable marker when adding a test. Tests requiring network access, Ollama, databases, object storage, or other services must not be placed in the default unit suite.

## Pull requests

Describe the phase and task, list verification commands and results, identify known limitations, and confirm that no deferred feature was implemented early. A reviewer must approve the phase before it is merged.
