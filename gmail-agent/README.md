# EmailAgent

This folder is an early prototype of an email bot, completed by Yucheng and added to this repository as a standalone subfolder for future merging.

EmailAgent is a Gmail drafting backend and demo UI that uses:

- `gws` for Google Workspace access
- an OpenAI-compatible LLM endpoint for style extraction and draft generation
- FastAPI as the orchestration layer
- a built-in demo UI and a tiny browser extension popup

## Architecture

The project is split into three layers:

1. `backend/gmail_client.py`
   Talks to Gmail through the Workspace CLI.
2. `backend/drafter.py`
   Turns email data into LLM prompts and parses draft outputs.
3. `backend/main.py`
   Exposes stable HTTP endpoints for the UI or browser extension.

This separation is deliberate: in LLM apps, model prompts change often, but the
business interface should stay stable.

## Setup

Install Python dependencies:

```bash
pip install -r requirements.txt
```

For a local demo, the default `.env` already points to:

- `GMAIL_PROVIDER=mock`
- `LLM_BASE_URL=mock`

That means you can run the full flow without Gmail auth or a live model.

Install the Google Workspace CLI separately:

```bash
npm install -g @googleworkspace/cli
gws auth setup
gws auth login
```

If `gws` is not on your PATH, point `GWS_COMMAND` in `.env` to the full binary path.

For this repo, the CLI is already installed. The remaining auth step is:

1. Create a Google OAuth Desktop App client in Google Cloud Console.
2. Download the JSON file.
3. Save it as `/scratch/zdp8uu/LLM/EmailAgent/credentials/client_secret.json`
4. Run:

```bash
cd /scratch/zdp8uu/LLM/EmailAgent
bash setup_gws_auth.sh
```

## Run

Start your OpenAI-compatible model endpoint first, then run:

```bash
uvicorn backend.main:app --reload --host 0.0.0.0 --port 8080
```

Then open:

```text
http://127.0.0.1:8080/
```

The root page is now a demo inbox + draft UI.

Or use the helper script:

```bash
cd /scratch/zdp8uu/LLM/EmailAgent
bash run_demo.sh
```

## Demo Modes

### Fast local demo

Keep the default `.env` values:

```bash
GMAIL_PROVIDER=mock
LLM_BASE_URL=mock
```

This gives you:

- fake inbox emails
- fake sent-mail style samples
- local draft generation and refinement
- draft saving without touching Gmail

### Real Gmail demo

Switch `.env` to:

```bash
GMAIL_PROVIDER=gws
GWS_COMMAND=gws
LLM_BASE_URL=http://localhost:8000/v1
```

Then install and authenticate:

```bash
npm install -g @googleworkspace/cli
gws auth setup
gws auth login
```

## API

- `GET /health`
- `GET /emails`
- `GET /emails/{message_id}`
- `POST /emails/{message_id}/draft`
- `POST /emails/{message_id}/refine`
- `POST /emails/{message_id}/save`

Example refine request:

```bash
curl -X POST http://localhost:8080/emails/123/refine \
  -H 'Content-Type: application/json' \
  -d '{
    "draft": "Hi, thanks for your email...",
    "instruction": "Make it shorter and more direct."
  }'
```

## Tests

You can run the local unit tests without Gmail auth or a running model:

```bash
cd /scratch/zdp8uu/LLM/EmailAgent
python -m unittest discover -s tests -v
```

These tests cover:

- Gmail message parsing and `gws` command assembly
- LLM JSON response parsing

## Browser Extension

The Gmail extension now lives in `/extension` and injects an `EmailAgent` sidebar directly into `https://mail.google.com`.

Use it like this:

```bash
cd /scratch/zdp8uu/LLM/EmailAgent
/scratch/zdp8uu/miniconda3/envs/vllm/bin/python -m uvicorn backend.main:app --host 0.0.0.0 --port 8080
```

Then in Chrome or Edge:

1. Open `chrome://extensions`
2. Enable `Developer mode`
3. Click `Load unpacked`
4. Select `/scratch/zdp8uu/LLM/EmailAgent/extension`
5. Open Gmail and click the floating `EmailAgent` button

The extension keeps Gmail responsible for rendering the original message and uses the local backend only for inbox metadata, draft generation, refine, and draft saving.

## Learning Notes

The core LLM development loop in this project is:

1. Retrieve external context from Gmail.
2. Normalize it into clean application objects.
3. Build prompts in a dedicated drafting layer.
4. Send prompts to the LLM.
5. Return structured results to the API layer.
6. Save the final draft back to Gmail.

That pattern scales well when you later add memory, approval checks, or browser extension UX.
