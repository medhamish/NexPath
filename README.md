# NexPath

NexPath helps learners turn a target career into skills to develop, a study plan, and practical interview preparation.

## Canonical app

`nexpath.html` is the only product UI. Both `/` and the legacy `index.html` and `dashboard.html` routes lead to it. The older root-level JavaScript files and Express backend are migration references; new backend work belongs in the FastAPI service.

## Run locally

See [`nexpath-backend/README.md`](nexpath-backend/README.md) for Python setup, PostgreSQL, migrations, and the FastAPI server. When the backend is running, open `http://127.0.0.1:8000/`.

The AI features remain disabled until a server-side provider is implemented. Never enter or store an AI provider key in the browser.
