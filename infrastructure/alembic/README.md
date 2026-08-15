# Database migrations

Run migrations from the repository root after setting `DATABASE_URL`:

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic downgrade base
```

Migration configuration loads only persistence settings. It never requires Ollama to be running.
