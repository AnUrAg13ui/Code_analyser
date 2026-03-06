"""
FastAPI application — entry point.
Exposes the GitHub webhook endpoint and health/status routes.
"""

import hashlib
import hmac
import json
import logging
import time
from contextlib import asynccontextmanager
from typing import Any, Dict

import uvicorn
from fastapi import FastAPI, HTTPException, Request, BackgroundTasks, Depends, Header
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import get_settings
from database.db import (
    init_db, close_pool, get_all_reports, get_report_detail,
    get_findings_for_pr, get_top_risk_modules, get_overall_stats
)
from graph.review_graph import run_review_workflow, close_checkpointer_pool
from services.github_service import get_github_service
from utils.deepseek_local_client import get_llm_client

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
)
logger = logging.getLogger(__name__)
settings = get_settings()


# ──────────────────────────────────────────────────────────────────────────────
# Application lifecycle
# ──────────────────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialise resources on startup, clean up on shutdown."""
    logger.info("Starting %s v%s", settings.APP_NAME, settings.APP_VERSION)
    await init_db()
    logger.info("Database schema ready.")

    llm = get_llm_client()
    llm_ok = await llm.health_check()
    if llm_ok:
        logger.info(
            "LLM endpoint reachable ✓  provider=%s  model=%s",
            llm.provider, llm.model_name,
        )
    else:
        logger.warning(
            "⚠️  Could not reach LLM endpoint at startup (provider=%s). "
            "Ensure the model runner is started first.",
            llm.provider,
        )

    yield  # Application is running

    if settings.USE_DATABASE:
        await close_pool()
        await close_checkpointer_pool()
    await get_llm_client().close()
    logger.info("Shutdown complete.")


# ──────────────────────────────────────────────────────────────────────────────
# App instance
# ──────────────────────────────────────────────────────────────────────────────

app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description=(
        "Production-ready AI Code Analyzer using FastAPI, LangGraph, "
        "PostgreSQL, and a locally hosted DeepSeek Coder model."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ──────────────────────────────────────────────────────────────────────────────
# Background task
# ──────────────────────────────────────────────────────────────────────────────

async def run_analysis_background(owner: str, repo: str, pr_number: int) -> None:
    """Runs the full LangGraph workflow in the background."""
    start = time.perf_counter()
    try:
        state = await run_review_workflow(owner, repo, pr_number)
        elapsed = time.perf_counter() - start
        if state.get("error"):
            logger.error(
                "Analysis for %s/%s PR #%d failed: %s",
                owner, repo, pr_number, state["error"],
            )
        else:
            logger.info(
                "Analysis for %s/%s PR #%d complete in %.1fs — %s",
                owner, repo, pr_number, elapsed, state.get("report_summary"),
            )
    except Exception as exc:
        elapsed = time.perf_counter() - start
        logger.exception(
            "Unhandled error in analysis for %s/%s PR #%d after %.1fs: %s",
            owner, repo, pr_number, elapsed, exc,
        )


# ──────────────────────────────────────────────────────────────────────────────
# Webhook endpoint
# ──────────────────────────────────────────────────────────────────────────────

@app.post("/github-webhook", status_code=202)
async def github_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    x_hub_signature_256: str = Header(default=""),
    x_github_event: str = Header(default=""),
):
    """
    Receives GitHub webhook events, verifies the HMAC signature,
    and kicks off the analysis workflow for pull_request events.
    """
    raw_body = await request.body()

    # ── Signature verification ────────────────────────────────────
    gh_service = get_github_service()
    if not gh_service.verify_webhook_signature(raw_body, x_hub_signature_256):
        logger.warning("Invalid webhook signature — rejecting request.")
        raise HTTPException(status_code=401, detail="Invalid signature")

    # ── Parse payload ─────────────────────────────────────────────
    try:
        payload: Dict[str, Any] = json.loads(raw_body)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Invalid JSON payload")

    event_type = x_github_event
    action = payload.get("action", "")

    logger.info(">>> Received GitHub Webhook: Event='%s', Action='%s'", event_type, action)

    # Only process pull_request opened/synchronize/reopened events
    if event_type != "pull_request" or action not in ("opened", "synchronize", "reopened"):
        logger.info(">>> Webhook ignored: %s/%s is not a targeted PR lifecycle event.", event_type, action)
        return JSONResponse(
            status_code=200,
            content={"status": "ignored", "reason": f"Event '{event_type}/{action}' not handled"},
        )

    pr = payload.get("pull_request", {})
    pr_number = pr.get("number")
    repo_data = payload.get("repository", {})
    repo_full = repo_data.get("full_name", "")  # "owner/repo"

    if not pr_number or not repo_full:
        logger.error(">>> Webhook payload missing critical data: pr_number=%s, repo=%s", pr_number, repo_full)
        raise HTTPException(status_code=422, detail="Missing pr_number or repository")

    try:
        owner, repo_name = repo_full.split("/", 1)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"Unexpected repo format: {repo_full}")

    logger.info("Queuing analysis for %s PR #%d", repo_full, pr_number)

    # Fire analysis in background — return immediately to GitHub
    background_tasks.add_task(
        run_analysis_background, owner, repo_name, pr_number
    )

    return JSONResponse(
        status_code=202,
        content={
            "status": "accepted",
            "message": f"Analysis started for {repo_full} PR #{pr_number}",
        },
    )


# ──────────────────────────────────────────────────────────────────────────────
# Manual trigger endpoint (for testing)
# ──────────────────────────────────────────────────────────────────────────────

@app.post("/analyze")
async def manual_analyze(
    owner: str,
    repo: str,
    pr_number: int,
    background_tasks: BackgroundTasks,
):
    """
    Manually trigger analysis for a PR (useful for testing without a webhook).
    """
    logger.info("Manual analysis triggered for %s/%s PR #%d", owner, repo, pr_number)
    background_tasks.add_task(run_analysis_background, owner, repo, pr_number)
    return {
        "status": "accepted",
        "message": f"Analysis started for {owner}/{repo} PR #{pr_number}",
    }


# ──────────────────────────────────────────────────────────────────────────────
# Dashboard API Endpoints
# ──────────────────────────────────────────────────────────────────────────────

@app.get("/reports")
async def list_reports(limit: int = 50):
    """List recent PR reports."""
    reports = await get_all_reports(limit=limit)
    return {"reports": reports}


@app.get("/reports/detail")
async def report_detail(owner: str, repo: str, pr_number: int):
    """Fetch detail for one PR report."""
    full_repo = f"{owner}/{repo}"
    report = await get_report_detail(full_repo, pr_number)
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    return report


@app.get("/findings")
async def list_findings(owner: str, repo: str, pr_number: int):
    """List all individual findings for a PR."""
    full_repo = f"{owner}/{repo}"
    findings = await get_findings_for_pr(full_repo, pr_number)
    return {"findings": findings}


@app.get("/stats")
async def dashboard_stats():
    """Overall system statistics and high-risk modules."""
    stats = await get_overall_stats()
    top_risks = await get_top_risk_modules(limit=5)
    return {
        "summary": stats,
        "top_risks": top_risks
    }


@app.get("/rules")
async def list_rules(enabled_only: bool = True):
    """List agent coding rules."""
    rules = await get_coding_rules(enabled_only=enabled_only)
    return {"rules": rules}


# ──────────────────────────────────────────────────────────────────────────────
# Health & Status endpoints
# ──────────────────────────────────────────────────────────────────────────────

@app.get("/health")
async def health_check():
    """Quick readiness probe."""
    llm = get_llm_client()
    llm_ok = await llm.health_check()
    return {
        "status": "ok",
        "version": settings.APP_VERSION,
        "llm_provider": llm.provider,
        "llm_model": llm.model_name,
        "llm_base_url": llm.base_url,
        "llm_reachable": llm_ok,
    }


@app.get("/")
async def root():
    return {
        "name": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "docs": "/docs",
        "health": "/health",
    }


# ──────────────────────────────────────────────────────────────────────────────
# Entry point
# ──────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host=settings.HOST,
        port=settings.PORT,
        workers=settings.WORKERS,
        log_level=settings.LOG_LEVEL.lower(),
        reload=settings.DEBUG,
    )
