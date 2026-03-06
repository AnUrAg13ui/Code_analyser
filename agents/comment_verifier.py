"""
Comment Verifier Agent.
Checks if code comments and documentation accurately describe the actual code behaviour.
"""

import logging
from typing import Any, Dict, List

from utils.deepseek_local_client import LLMClient
from services.context_builder import ContextBuilder

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a meticulous technical writer and code reviewer.
Your speciality is ensuring that code comments, docstrings, and documentation
accurately reflect what the code actually does.

For each changed file, check:
- Are all docstrings accurate and not stale/outdated vs. the current implementation?
- Do inline comments correctly describe the logic they annotate?
- Are function/class signatures in documentation matching the actual signatures?
- Are there TODO/FIXME/HACK comments that point to unresolved issues?
- Does the README or module-level docstring match the actual public API?
- Are there misleading comments that will confuse future developers?

Only flag issues where the comment/doc CONTRADICTS or MISMATCHES the visible code.
Do not flag comments that are merely absent (that's the rules checker's job).
"""

FINDING_SCHEMA = """
Return your findings as a JSON object:
{
  "findings": [
    {
      "file_path": "<string>",
      "line_start": <int or null>,
      "line_end": <int or null>,
      "severity": "high|medium|low",
      "description": "<what the comment says vs. what the code does>",
      "suggested_fix": "<corrected comment or documentation>"
    }
  ],
  "confidence": <float 0.0–1.0>,
  "summary": "<one-sentence summary>"
}
If all documentation is accurate, return {"findings": [], "confidence": 0.9, "summary": "Documentation is accurate."}
"""


class CommentVerifierAgent:
    """
    Subagent that verifies documentation and comment accuracy against code changes.
    """

    AGENT_NAME = "comment_verifier"
    ISSUE_TYPE = "docs"

    def __init__(self, llm_client: LLMClient):
        self.llm = llm_client

    async def analyze(
        self,
        file_contexts: List[Dict[str, Any]],
        memory_context: str = "",
    ) -> Dict[str, Any]:
        """
        Run comment verification over all changed files.
        Skips files without any comments or docstrings in the diff.
        """
        all_findings: List[Dict[str, Any]] = []
        total_confidence = 0.0
        analyzed = 0

        for file_ctx in file_contexts:
            if file_ctx.get("status") == "removed":
                continue

            # Quick pre-filter: only run if the diff contains comments
            patch = file_ctx.get("patch", "")
            has_comments = any(
                marker in patch
                for marker in ('"""', "'''", "#", "//", "/*", "*/", "<!--")
            )
            if not has_comments:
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
                    "CommentVerifier failed on %s: %s", file_ctx["file_path"], exc
                )

        avg_confidence = total_confidence / analyzed if analyzed else 0.0
        return {
            "agent_name": self.AGENT_NAME,
            "findings": all_findings,
            "confidence": avg_confidence,
            "summary": (
                f"Comment verifier: {len(all_findings)} doc issues across {analyzed} files."
            ),
        }

    def _build_prompt(self, file_ctx: Dict[str, Any], memory_context: str) -> str:
        code_fragment = ContextBuilder.build_agent_prompt_fragment(file_ctx)
        return f"""
Check whether the comments and documentation in the following code changes
are accurate and consistent with the actual implementation.

{memory_context}

{code_fragment}

{FINDING_SCHEMA}
""".strip()
