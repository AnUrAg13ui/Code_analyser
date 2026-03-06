"""
Git History Analyzer Agent.
Identifies risky modules based on commit frequency, churn, and historical bug density.
"""

import logging
from typing import Any, Dict, List

from utils.deepseek_local_client import LLMClient
from services.context_builder import ContextBuilder

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a software reliability engineer who specialises in identifying
high-risk code areas based on git history and change patterns.

Given the recent commit history and current code diff for a file, your job is to:
- Identify if this file/module has a high churn rate (changed frequently)
- Detect patterns suggesting instability (many bug fix commits, reverts, hotfixes)
- Flag areas that have been problematic in the past based on commit messages
- Identify risky refactoring patterns (large removals, rename cascades)
- Highlight modules that are frequently touched by many different authors (ownership diffusion)

Focus on historical risk signals, not on the code correctness directly.
"""

FINDING_SCHEMA = """
Return your findings as a JSON object:
{
  "findings": [
    {
      "file_path": "<string>",
      "line_start": null,
      "line_end": null,
      "severity": "high|medium|low",
      "description": "<risk description based on git history>",
      "suggested_fix": "<recommendation to mitigate the risk>"
    }
  ],
  "confidence": <float 0.0–1.0>,
  "summary": "<one-sentence risk summary>"
}
If no historical risks are found, return {"findings": [], "confidence": 0.85, "summary": "No historical risk signals."}
"""


class GitHistoryAgent:
    """
    Subagent that analyses git commit history to flag high-risk modules.
    """

    AGENT_NAME = "git_history_agent"
    ISSUE_TYPE = "history"

    def __init__(self, llm_client: LLMClient):
        self.llm = llm_client

    async def analyze(
        self,
        file_contexts: List[Dict[str, Any]],
        memory_context: str = "",
    ) -> Dict[str, Any]:
        """
        Run history-based risk analysis over all changed files.
        Only processes files that have meaningful commit history data.
        """
        all_findings: List[Dict[str, Any]] = []
        total_confidence = 0.0
        analyzed = 0

        for file_ctx in file_contexts:
            commit_summary = file_ctx.get("commit_summary", "")
            commit_count = file_ctx.get("previous_commit_count", 0)

            # Only run if we have meaningful history
            if not commit_summary or commit_count < 2:
                continue

            prompt = self._build_prompt(file_ctx, memory_context)
            try:
                result = await self.llm.generate_structured(prompt, SYSTEM_PROMPT)
                findings = result.get("findings", [])
                confidence = float(result.get("confidence", 0.5))

                for f in findings:
                    f["file_path"] = f.get("file_path") or file_ctx["file_path"]
                    f["agent_name"] = self.AGENT_NAME
                    f["issue_type"] = self.ISSUE_TYPE
                    f["confidence"] = confidence
                    all_findings.append(f)

                total_confidence += confidence
                analyzed += 1

            except Exception as exc:
                logger.exception(
                    "GitHistoryAgent failed on %s: %s", file_ctx["file_path"], exc
                )

        avg_confidence = total_confidence / analyzed if analyzed else 0.0
        return {
            "agent_name": self.AGENT_NAME,
            "findings": all_findings,
            "confidence": avg_confidence,
            "summary": (
                f"Git history: {len(all_findings)} risk signals across {analyzed} files."
            ),
        }

    def _build_prompt(self, file_ctx: Dict[str, Any], memory_context: str) -> str:
        code_fragment = ContextBuilder.build_agent_prompt_fragment(file_ctx)
        commit_count = file_ctx.get("previous_commit_count", 0)

        return f"""
Analyze the following file change in the context of its git commit history.
This file has been changed {commit_count} times recently.

{memory_context}

{code_fragment}

{FINDING_SCHEMA}
""".strip()
