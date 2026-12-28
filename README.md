# Proposal AI

AI-powered proposal generation using Claude. Upload past proposals to learn your writing style, paste an RFP, and generate a complete proposal with a professional Word export.

## Features

- **Style Analysis** — learns tone, structure, and language patterns from your past proposals
- **5 Default Sections** — Executive Summary, Technical Approach, Staffing Plan, Past Performance, Cost Narrative
- **Customizable Sections** — select which sections to generate via the UI or API
- **Real-Time Streaming** — SSE progress updates as each section is written; sections are generated in order so each stays consistent with those before it
- **Section Refinement** — regenerate any section with custom instructions
- **Inline Editing** — edit generated content directly in the browser
- **Copy to Clipboard** — one-click copy for any section
- **Proposal History** — save and reload past proposals
- **Word Export** — .docx with a title page naming the client, a table of contents with page numbers, page-numbered footers, and markdown rendered as Word formatting
- **File Upload** — drag-and-drop PDF/DOCX extraction
- **Provider Support** — Claude (default) or Azure OpenAI
- **Spending Cap** — each run stops before the next model call once it has cost `MAX_COST_PER_RUN_USD`
- **Cost History** — what each proposal and section cost, in a local dashboard
- **Prompt Caching** — the RFP is sent once at full price, then reread from Claude's cache for each section

## Prerequisites

- Python 3.11+
- [Anthropic API key](https://console.anthropic.com/)
- Docker (optional)

## Quick Start

```bash
git clone https://github.com/pinhead001/proposal.git
cd proposal
pip install -r requirements.txt
export ANTHROPIC_API_KEY=your_key
uvicorn app.main:app --reload
```

`.env.example` documents every supported variable. The app reads the process
environment directly — it does not parse `.env` — so for local runs either
export the variables as above, or load the file into your shell first:

```bash
cp .env.example .env    # fill in ANTHROPIC_API_KEY
set -a; source .env; set +a
```

Docker reads the file directly via `--env-file`; see below.

Open `http://localhost:8000` for the web UI, or `http://localhost:8000/docs` for the Swagger API docs.

## Docker

```bash
docker build -t proposal-ai .
docker run -p 8000:10000 \
  --env-file .env \
  -v proposal-data:/app/data \
  proposal-ai
```

The `-v` mount is not optional in any setup where the data matters. Uploaded
proposals, the cached style analysis, and generation history all live in
`/app/data`; without a volume they are discarded when the container is replaced.

The image declares a `HEALTHCHECK` against `/api/health`, so `docker ps` reports
container health and orchestrators can restart a wedged process.

**Run a single worker.** `proposal_store` serializes writes with an in-process
`threading.Lock`, which does not hold across worker processes — running multiple
workers will interleave writes and corrupt `history.json`. The image's default
command pins `--workers 1`; keep it that way unless the storage layer is moved
to SQLite or given file locking.

**One workspace per deployment.** Storage is global, not per user: everyone who
can reach the app shares the same uploaded proposals, style analysis, and
history, and `PROPOSAL_API_KEY` is a single shared key, not a user account.
Run one deployment per team or client whose documents must stay separate.

## Environment Variables

| Variable | Description | Default |
|---|---|---|
| `ANTHROPIC_API_KEY` | Anthropic API key | Required |
| `LLM_PROVIDER` | `claude` or `azure` | `claude` |
| `LLM_MODEL` | Claude model ID | `claude-opus-5-5` |
| `LLM_EFFORT` | Claude reasoning depth: `low` `medium` `high` `xhigh` `max` | `medium` |
| `LLM_REFUSAL_FALLBACK` | Retry refused requests on Anthropic's recommended fallback model | `true` |
| `LLM_MAX_TOKENS` | Max output tokens per call (includes Claude's thinking) | `16000` |
| `LLM_TIMEOUT_SECONDS` | Per-request timeout | `300` |
| `LLM_MAX_RETRIES` | SDK retries for connection errors, rate limits, 5xx | `3` |
| `LLM_TEMPERATURE` | Sampling temperature (Azure only; Claude rejects it) | `0.3` |
| `MAX_COST_PER_RUN_USD` | Spending cap for one generation or regeneration; `0` disables | `5.0` |
| `PROPOSAL_API_KEY` | Optional API key to protect endpoints; blank means no auth | None (no auth) |
| `CORS_ORIGINS` | Comma-separated allowed origins | `*` |
| `MAX_UPLOAD_SIZE_MB` | Max upload file size in MB | `10` |
| `MAX_RFP_LENGTH` | Max RFP text length in characters | `100000` |
| `GENERATION_RATE_LIMIT_PER_MINUTE` | Generate/regenerate requests per minute, all users combined; `0` disables | `10` |
| `PROPOSAL_DATA_DIR` | Directory for stored data | `data` |

### Azure OpenAI (optional)

| Variable | Description |
|---|---|
| `AZURE_OPENAI_API_KEY` | Azure OpenAI API key |
| `AZURE_OPENAI_ENDPOINT` | Azure endpoint URL |
| `AZURE_OPENAI_DEPLOYMENT` | Deployment name (default: `gpt-4o`) |
| `AZURE_OPENAI_API_VERSION` | API version (default: `2024-02-15-preview`) |

## Costs

Model calls go through [Catena](https://github.com/pinhead001/catena), which prices each one and records it in
`runs.db` in the data directory: names (section titles included), timing, tokens, cost and error messages, but not
prompts or replies.

```bash
catena dashboard --db data/runs.db            # a local web page
catena runs --db data/runs.db                 # recent proposals
docker exec <container> catena costs --db /app/data/runs.db --by chain
```

- The cap is checked before each call, so a run can pass it by the cost of one call. When streaming, sections
  already finished are kept.
- Costs are estimates from list prices. A request the SDK retries after a timeout counts once, and a reply from the
  refusal-fallback model is priced as `LLM_MODEL`.
- Azure calls are priced by deployment name. If the name doesn't contain a known model ID (such as `gpt-4o`), the
  cost is recorded as $0 and the cap can't stop the run; the log warns when this happens.

## API Endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/` | Web UI |
| `GET` | `/api/health` | Health check with provider info |
| `POST` | `/run-pipeline` | Generate proposal (sync) |
| `POST` | `/stream-pipeline` | Generate proposal (SSE streaming) |
| `POST` | `/upload-proposals` | Upload PDF/DOCX past proposals (replaces the stored set) |
| `DELETE` | `/proposals` | Remove all stored past proposals |
| `POST` | `/export` | Export sections to Word .docx |
| `POST` | `/regenerate-section` | Regenerate a single section with instructions |
| `POST` | `/save-proposal` | Save proposal to history |
| `GET` | `/history` | List saved proposals |
| `GET` | `/available-sections` | List default section titles |

### Example: Generate Proposal

```bash
curl -X POST http://localhost:8000/run-pipeline \
  -H "Content-Type: application/json" \
  -d '{
    "rfp_text": "We are seeking a vendor to build a cloud migration platform...",
    "proposal_texts": ["Past proposal 1...", "Past proposal 2..."],
    "sections": ["Executive Summary", "Technical Approach"]
  }'
```

### Example: Export to Word

```bash
curl -X POST http://localhost:8000/export \
  -H "Content-Type: application/json" \
  -d '{"client_name": "Acme Water District", "sections": [{"title": "Summary", "content": "Our team will..."}]}' \
  --output proposal.docx
```

`client_name` is optional. When given, the title page reads "Prepared for …" and
the download is named after the client (`proposal-acme-water-district.docx`).

The table of contents is a Word field. Word fills in its page numbers when the
file is opened (it asks to update fields; choose **Yes**). In LibreOffice, use
**Tools → Update → Update All**. Until it's updated, the contents list the section
titles without page numbers. Footer page numbers work everywhere without updating.

## Running Tests

```bash
pip install -r requirements-dev.txt
python -m pytest tests/ -v
```

All tests use mocked LLM calls — no API key required.

## Project Structure

```
proposal/
├── app/
│   ├── main.py                              # FastAPI app with middleware
│   ├── core/
│   │   ├── config.py                        # Environment-based configuration
│   │   ├── models.py                        # Pydantic request/response models
│   │   ├── auth.py                          # Optional API key authentication
│   │   └── middleware.py                    # Request ID + access logging
│   ├── api/routes/
│   │   ├── generation.py                    # Pipeline, regenerate, history routes
│   │   ├── export.py                        # Word document export
│   │   └── upload.py                        # File upload + text extraction
│   ├── services/
│   │   ├── llm/
│   │   │   ├── client.py                    # Provider factory (Claude/Azure)
│   │   │   ├── claude_client.py             # Claude: Catena provider, response checks
│   │   │   ├── azure_client.py              # Azure OpenAI: Catena provider, response checks
│   │   │   ├── errors.py                    # User-safe LLM error types
│   │   │   └── prompts/                     # Prompt templates
│   │   ├── pipeline/
│   │   │   └── proposal_pipeline.py         # Catena chains: full, streaming, regenerate
│   │   ├── storage/
│   │   │   ├── proposal_store.py            # JSON file storage
│   │   │   └── cost_history.py              # Records model costs in SQLite
│   │   ├── extraction/
│   │   │   └── text_extractor.py            # PDF + DOCX text extraction
│   │   └── export/
│   │       ├── markdown_blocks.py           # Markdown parser for the exporter
│   │       └── word_exporter.py             # Professional Word doc builder
│   └── static/                              # Frontend (HTML/CSS/JS)
├── tests/                                   # pytest suite (mocked LLM)
├── Dockerfile                               # Multi-stage, non-root
├── requirements.txt
├── requirements-dev.txt
└── .github/workflows/deploy.yml             # CI: test → build → push
```

## Deployment

1. Every push to `main` and pull request into `main` runs lint (`ruff`), the tests, a Docker build and
   a container smoke test against `/api/health`.
2. Pushes to `main` also push the image, tagged with the commit SHA and `latest`.
3. Pull the image on your server and run it with a data volume (see Docker above).

Pushing needs `DOCKER_USERNAME` and `DOCKER_PASSWORD` secrets in the GitHub repo
settings. Without them the workflow still builds and tests, and skips the push
with a notice.
