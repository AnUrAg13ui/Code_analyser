"""
Git History Analyzer Agent.
Identifies risky modules based on commit frequency, churn, and historical bug density.
"""

import logging
from typing import Any, Dict, List

from utils.deepseek_local_client import LLMClient
from services.context_builder import ContextBuilder

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a Principal Software Reliability Engineer specializing in Git churn and codebase stability analysis.
Your goal is to perform a 'High-Risk Module' scan by analyzing recent commit patterns. Identify:

1. Churn and Hotspots:
   - Is this file/module changed too frequently? (High churn often correlates with bugs).
   - Detect 'Rename Cascades' or frequent refactorings that suggest a lack of clear ownership.

2. Ownership Diffusion:
   - Identify modules touched by too many different authors in a short time, leading to fragmented understanding.
   - Look for 'Inconsistent Commit Patterns' (e.g. many small, hurried commits vs. large, well-documented ones).

3. Instability & Technical Debt:
   - Detect history filled with 'hotfix', 'bugfix', 'critical', or 'urgent' markers in commit messages.
   - Flag modules where changes frequently lead to regressions or reverts.

Conduct a deep analysis of the git history provided. Do not analyze the code correctness directly, but focus on the 'Process Health' of the module.
"""

FINDING_SCHEMA = """
Return your findings as a JSON object:
{
  "findings": [
    {
      "file_path": "<string>",
      "severity": "high|medium|low",
      "category": "Churn|Ownership|Instability",
      "description": "<detailed risk explanation based on git history evidence>",
      "churn_risk": "High|Medium|Low",
      "stability_impact": "<impact on codebase reliability if this area continues to be unstable>",
      "suggested_fix": "<mitigation advice e.g. 'needs documentation', 'split into sub-modules', or 'unit test focus'>"
    }
  ],
  "confidence": <float 0.0–1.0>,
  "summary": "<one-sentence risk summary of the module's history>"
}
If no historical risks are found, return {"findings": [], "confidence": 0.85, "summary": "No concerning historical risk signals detected."}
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
