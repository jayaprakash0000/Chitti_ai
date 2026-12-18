# CHITTI AI

A personal AI assistant with two personalities: Chitti 1.0 (warm, blue) and Chitti 2.0 (red-chip emperor: crimson, black and gold).

## Status, honestly

Tested: 43 backend tests (SQLite and PostgreSQL 16 + pgvector), 11 frontend tests, and a 19-step browser run against
the real app (including a hands-free voice conversation, installability and the offline page).

**Not yet verified against live services.** No API keys were available, so OpenAI, Anthropic, Gemini, embeddings,
server speech, search providers, SMTP/IMAP, Google Calendar OAuth and real Web Push delivery were exercised only with
test doubles. Weather (Open-Meteo) was not called by any test. Real microphone transcription and audible speech were
not verified (headless browser). The Docker images were not built. Do the "First run checklist" with your keys.

## On your phone

Chitti is an installable app (PWA) with chat screens modelled on ChatGPT and Gemini, a hands-free voice conversation
mode and optional read-aloud for every reply. See [docs/PHONE.md](docs/PHONE.md) for installing it and for getting the
most natural voice. The Android `.apk` was not built here; PWABuilder can make one from your https address (untested).

## The two personalities

- **Classic** (the original Chitti): innocent, warm, curious, patient. White, silver and soft-blue interface with a glowing blue core.
- **Emperor** (the red-chip Chitti): the red-chip emperor: cocky, imperious, stubborn in style, with a crimson, black and gold
  interface and a crowned core. It is stubborn about opinions but never about facts (it concedes when shown wrong),
  always carries out legitimate requests, and drops the swagger when you are struggling.

Switching plays a blue-to-crimson activation (and a separate return sequence) with spoken lines, subtitles, a Skip
button and reduced-motion support. Replies keep generating while you switch.

## Architecture

    browser ── Next.js (UI, proxies /api) ── FastAPI ── PostgreSQL + pgvector
                                               ├─ app/providers.py  OpenAI-compatible, Anthropic, Gemini (streaming, tools, retry, fallback)
                                               ├─ app/personas.py   the two personalities and voice defaults
                                               ├─ app/retrieval.py  hybrid vector + keyword search
                                               ├─ app/files.py      validation, extraction, OCR
                                               ├─ app/web.py        search and SSRF-guarded page reading
                                               └─ app/tools.py      agent tools, confirmation for risky ones

## Run natively on Windows 11 (No Docker required)

Needs Python 3.12+ and Node 22+ (SQLite is used automatically when `DATABASE_URL` is unset; optional `tesseract` and LibreOffice for OCR / `.doc` files).

    # 1. First-time setup (creates backend\.venv, installs packages, initializes SQLite DB, validates .env, creates Desktop shortcut):
    .\SETUP_CHITTI.bat

    # 2. Launch Chitti AI (one-click, PowerShell, VS Code F5, or Desktop shortcut "Launch Chitti AI"):
    .\START_CHITTI.bat
    # or: .\START_CHITTI.ps1
    # Stop safely: Ctrl+C in the launcher window, or run .\STOP_CHITTI.bat

## Run with Docker (Optional)

    cp .env.example .env      # set POSTGRES_PASSWORD and at least one AI key
    docker compose up --build
    # open http://localhost:3000

## Run for development

Needs Python 3.12+, Node 22+, and for OCR / .doc files: tesseract and LibreOffice.

    cd backend
    pip install -r requirements.txt
    export OPENAI_API_KEY=... OPENAI_MODEL=...     # or Anthropic / Gemini
    uvicorn app.main:app --reload                   # uses SQLite when DATABASE_URL is unset

    cd frontend
    npm install && npm run dev                      # http://localhost:3000

The backend reads real environment variables, not `.env` (Compose loads it for you).

PostgreSQL without Docker: install pgvector, set `DATABASE_URL=postgresql+asyncpg://user:pass@host/db`,
then `alembic upgrade head`.

## Tests

    cd backend && pytest
    TEST_DATABASE_URL=postgresql+asyncpg://.../chitti_test pytest   # WARNING: drops all tables in that database
    cd frontend && npm test && npm run typecheck && npm run build
    ./e2e/run.sh              # after the build; needs playwright + Chromium, ports 3000, 8000, 8999 free

## First run checklist

1. Settings → pick a provider, click the Model box, choose a model for each personality. Send a message to both.
2. Upload a PDF and ask about it.
3. With a search key, ask for recent news and open the cited links.
4. Test the microphone and a spoken reply in Chrome or Edge, in each language you need.
5. Activate 2.0 and listen to the activation lines.
6. If a model rejects the temperature setting, leave Temperature blank.

## Deployment

Put a TLS reverse proxy in front of port 3000, set `COOKIE_SECURE=true`, and set `ALLOW_REGISTRATION=false`
once your accounts exist. Microphone access requires HTTPS (or localhost). Back up the `dbdata` and `uploads` volumes.
Run one backend process: rate limiting is in memory.

## Security and privacy

scrypt password hashes, hashed session tokens in HttpOnly SameSite=Strict cookies, custom-header CSRF check,
per-user ownership checks, content-based upload validation, SSRF guard, no raw HTML in replies, confirmation for
email and file deletion.

Known limits:
- Prompt injection cannot be fully prevented. Files and web pages are marked as untrusted, but a malicious page could
  still steer the model, for example into requesting a URL that carries information from the chat. Turn off web
  access in Settings when working with private material.
- Deleting a memory stops it being retrieved, but text already in chat history stays until you delete that chat.
- Sensitive-information detection for model-proposed memories relies on the model; keep auto-save off to review all.
- Data is not encrypted at rest; use disk encryption.

## Optional integrations (all in `.env.example`)

| Feature | Needs |
|---|---|
| Web search | one of `TAVILY_API_KEY`, `BRAVE_API_KEY`, `SEARXNG_URL` |
| Send / read email | `SMTP_*`, `IMAP_*`, and your address in `EMAIL_ALLOWED_USERS` |
| Google Calendar | `GOOGLE_CLIENT_ID/SECRET`, `APP_URL`, `SECRET_KEY` (redirect URI `APP_URL/api/connections/google/callback`) |
| Password reset | `SMTP_*` and `APP_URL` |
| Push reminders when the app is closed | `python -m app.vapid` keys, then "Enable on this device" in the Connect panel |
| Server speech (any language) | `OPENAI_API_KEY` and Settings → Voice → Server |

## Not implemented

- Speaker recognition / speaker profiles. No voice cloning.
- Automatic language detection with the browser speech engine (use the server engine).
- Speech sounds as human as the voice behind it. Browser voices vary by device; the server voice (OpenAI) is the most natural but is untested without a key.
- Barge-in by voice is not supported (echo from the speaker); tap the orb to interrupt.
- PDF OCR covers at most 30 scanned pages per file. Spreadsheet formulas show their last saved values.
- Redis is not used; background work runs in-process, so run a single backend process.
- Email verification at sign-up.
