# AI Code Analyzer Agent System

A **production-ready, multi-agent AI system** that automatically reviews GitHub Pull Requests using **FastAPI**, **LangGraph**, **PostgreSQL**, and a **locally hosted DeepSeek Coder model**.

---

## Architecture Overview

```
GitHub PR Event
     │
     ▼
FastAPI Webhook (/github-webhook)
     │
     ▼
LangGraph Orchestrator
     │
     ├─▶ Context Builder Node
     │       └── Fetches PR files, diffs, AST structure, commit history
     │
     ├─▶ PostgreSQL Memory Node
     │       └── Loads historical findings, module risk, coding rules
     │
     ├─▶ Parallel Agent Layer [asyncio.gather]
     │       ├── Bug Detector          → logic bugs, security vulns
     │       ├── Rules Checker         → style, naming, architecture
     │       ├── Git History Analyzer  → commit churn & risk signals
     │       ├── Past PR Checker       → regression of old issues
     │       └── Comment Verifier      → stale / inaccurate docs
     │
     ├─▶ Aggregator Node
     │       └── Merges + deduplicates all findings
     │
     ├─▶ Confidence Scoring Node
     │       └── Boosts scores, filters below threshold
     │
     └─▶ Output Node
             ├── Posts Markdown review comment on GitHub PR
             └── Persists all findings to PostgreSQL
```

---

## Tech Stack

| Layer | Technology |
|-------|-----------|
| API Framework | FastAPI 0.115 |
| Agent Orchestration | LangGraph 0.2 |
| Database | PostgreSQL 16 via asyncpg |
| LLM | DeepSeek Coder (Ollama / vLLM) |
| HTTP Client | httpx (async) |
| Configuration | Pydantic Settings |
| Containerisation | Docker + Docker Compose |

---

## Project Structure

```
code_analyzer_agent/
├── app/
│   ├── main.py              # FastAPI app + webhook endpoint
│   └── config.py            # Pydantic Settings (env-driven)
├── agents/
│   ├── bug_detector.py      # Security & logic bug detection
│   ├── rules_checker.py     # Coding rules & style enforcement
│   ├── git_history_agent.py # Commit churn & risk analysis
│   ├── past_pr_agent.py     # Repeated mistake detection
│   └── comment_verifier.py  # Documentation accuracy check
├── graph/
│   └── review_graph.py      # LangGraph workflow definition
├── services/
│   ├── github_service.py    # GitHub REST API client
│   ├── context_builder.py   # PR diff + AST + commit enrichment
│   ├── memory_service.py    # PostgreSQL memory layer
│   └── review_poster.py     # Markdown report + GitHub comment
├── database/
│   ├── db.py                # asyncpg pool + CRUD helpers
│   └── schema.sql           # Tables, indexes, seed rules
├── utils/
│   └── deepseek_local_client.py  # Ollama / vLLM HTTP client
├── requirements.txt
├── Dockerfile
├── docker-compose.yml
└── .env.example
```

---

## Quick Start

### Prerequisites

- Python 3.12+
- PostgreSQL 16
- [Ollama](https://ollama.com/) (or vLLM) with DeepSeek Coder pulled
- GitHub Personal Access Token (PAT)

### 1. Install DeepSeek Coder locally

```bash
# Using Ollama
ollama pull deepseek-coder:6.7b
```

### 2. Configure environment

```bash
cd code_analyzer_agent
cp .env.example .env
# Edit .env — fill in GITHUB_TOKEN, GITHUB_WEBHOOK_SECRET, DATABASE_URL
```

### 3a. Run with Docker Compose (recommended)

```bash
docker-compose up --build
```

This starts PostgreSQL, Ollama (pulls the model automatically), and the FastAPI app.

### 3b. Run locally (without Docker)

```bash
# Create and activate virtual environment
python -m venv venv
.\venv\Scripts\activate          # Windows
# source venv/bin/activate       # Linux/macOS

# Install dependencies
pip install -r requirements.txt

# Set PYTHONPATH
$env:PYTHONPATH = "."            # Windows PowerShell
# export PYTHONPATH=.            # Linux/macOS

# Start the server
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

---

## GitHub Webhook Setup

1. Go to your repository → **Settings → Webhooks → Add webhook**
2. Set **Payload URL** to: `https://your-domain.com/github-webhook`
3. Set **Content type** to `application/json`
4. Set **Secret** to the value of `GITHUB_WEBHOOK_SECRET` in your `.env`
5. Select **Pull requests** events
6. Click **Add webhook**

---

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/github-webhook` | GitHub webhook receiver |
| `POST` | `/analyze` | Manual PR analysis trigger |
| `GET` | `/health` | Health check + LLM status |
| `GET` | `/docs` | Interactive Swagger UI |
| `GET` | `/` | API info |

### Manual trigger example

```bash
curl -X POST "http://localhost:8000/analyze?owner=octocat&repo=hello-world&pr_number=42"
```

---

## Database Schema

### `pr_reviews` — Individual agent findings
| Column | Type | Description |
|--------|------|-------------|
| `id` | BIGSERIAL | Primary key |
| `repo` | TEXT | `owner/repo` |
| `pr_number` | INT | PR number |
| `file_path` | TEXT | Changed file |
| `issue_type` | TEXT | bug/rule/history/repeat/docs |
| `severity` | TEXT | high/medium/low |
| `description` | TEXT | Finding description |
| `confidence` | FLOAT | Confidence score 0–1 |
| `agent_name` | TEXT | Which agent found it |
| `created_at` | TIMESTAMPTZ | Timestamp |

### `module_risk` — Aggregated file risk scores
### `coding_rules` — Configurable rule catalogue (10 rules seeded)
### `pr_reports` — Final per-PR report records

---

## Configuration Reference

All settings are in `.env` (see [`.env.example`](.env.example)):

| Variable | Default | Description |
|----------|---------|-------------|
| `GITHUB_TOKEN` | *(required)* | GitHub PAT |
| `GITHUB_WEBHOOK_SECRET` | *(required)* | HMAC webhook secret |
| `DATABASE_URL` | `postgresql://...` | PostgreSQL DSN |
| `LLM_PROVIDER` | `ollama` | `ollama` or `vllm` |
| `OLLAMA_MODEL` | `deepseek-coder:6.7b` | Model to use |
| `CONFIDENCE_THRESHOLD` | `0.65` | Minimum score to surface |
| `MAX_FILES_PER_PR` | `50` | Max files to analyse |
| `PARALLEL_AGENT_TIMEOUT` | `180` | Seconds per agent |

---

## Confidence Scoring

Each finding receives a composite score:

```
final_confidence = base_confidence
                 + severity_bonus   (up to +0.10)
                 + multi_agent_bonus (+0.10 if >1 agent flagged same file)
                 + repeat_bonus     (+0.10 if seen in past PRs)
```

Findings below `CONFIDENCE_THRESHOLD` (default 65%) are silently dropped.

---

## Extending the System

### Add a new agent

1. Create `agents/my_agent.py` following the existing pattern
2. Import and add it to `parallel_agents_node` in `graph/review_graph.py`
3. Store its result key in `GraphState`

### Add coding rules

Insert rows into `coding_rules` table:

```sql
INSERT INTO coding_rules (rule_name, rule_description, category, severity)
VALUES ('my-rule', 'Description of the rule', 'style', 'medium');
```

---

## License

MIT
