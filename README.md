# StudentHQ

Personal academic operating system. Phase 1 proves **read-only** Canvas connectivity: authenticate, load `/api/v1/users/self`, and list active courses.

This repository is a single-user MVP. Do not commit Canvas tokens.

## Security

- Store the Canvas token only in a local `.env` file (or your shell environment).
- `.env` is gitignored. Never paste the token into source, README, screenshots, or chat logs.
- Copy `.env.example` → `.env` and fill in `CANVAS_ACCESS_TOKEN` yourself.

## Windows (PowerShell) setup

From the project folder (`C:\Dev\StudentHQ` or wherever you cloned it):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env
```

In `.env`, set:

```text
CANVAS_BASE_URL=https://learn.maricopa.edu
CANVAS_ACCESS_TOKEN=your-token-here
```

Create a token in Canvas: **Account → Settings → New Access Token**. StudentHQ only sends `GET` requests.

## Canvas connection test

With the venv activated and `.env` populated:

```powershell
python -m studenthq connect
```

Same command, shorter:

```powershell
python -m studenthq
```

Expected success output:

```text
StudentHQ Canvas Connection
---------------------------
Canvas authentication: SUCCESS
User: [name]
Courses found: X
1. Course Name
2. Course Name
```

If authentication fails, the command prints a reason (HTTP 401/403, timeout, missing `.env`) and **does not** print the token.

## Automated tests (no Canvas token required)

```powershell
python -m unittest discover -s tests -v
```

## Linux / macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# edit .env
python -m studenthq connect
python -m unittest discover -s tests -v
```

## What Phase 1 does not do

Semester-wide sync, SQLite storage, dashboard, and Learning Packages are **not** implemented yet. They wait on this connectivity check succeeding against your live Canvas account.
