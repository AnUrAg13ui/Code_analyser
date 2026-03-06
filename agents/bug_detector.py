"""
Bug Detector Agent.
Detects logic bugs, security vulnerabilities, memory leaks, and unsafe code patterns.
"""

import json
import logging
from typing import Any, Dict, List

from utils.deepseek_local_client import LLMClient
from services.context_builder import ContextBuilder

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are an expert software security and bug detection engineer.
Your task is to analyze code changes and identify:
- Logic bugs (off-by-one errors, null/None dereferences, race conditions)
- Security vulnerabilities (injection, XSS, SSRF, insecure deserialization, hardcoded secrets)
- Memory leaks or resource management issues (unclosed files, connections)
- Unsafe code patterns (eval, exec, shell=True, pickle.loads from untrusted sources)
- Exception handling issues (swallowed exceptions, overly broad except clauses)

Be precise and actionable. Focus ONLY on the changed lines in the diff.
"""

FINDING_SCHEMA = """
Return your findings as a JSON object with this exact structure:
{
  "findings": [
    {
      "file_path": "<string>",
      "line_start": <int or null>,
      "line_end": <int or null>,
      "severity": "high|medium|low",
      "description": "<clear description of the bug>",
      "suggested_fix": "<concrete fix recommendation>"
    }
  ],
  "confidence": <float 0.0–1.0>,
  "summary": "<one-sentence summary>"
}
If no bugs are found, return {"findings": [], "confidence": 0.9, "summary": "No bugs detected."}
"""


class BugDetectorAgent:
    """
    Subagent responsible for detecting bugs and security issues.
    Invoked in parallel with other agents by the LangGraph orchestrator.
    """

    AGENT_NAME = "bug_detector"
    ISSUE_TYPE = "bug"

    def __init__(self, llm_client: LLMClient):
        self.llm = llm_client

    async def analyze(
        self,
        file_contexts: List[Dict[str, Any]],
        memory_context: str = "",
    ) -> Dict[str, Any]:
        """
        Run bug detection over all changed files.

        Args:
            file_contexts: List of file context dicts from ContextBuilder.
            memory_context: Formatted historical memory string.

        Returns:
            Dict with 'findings', 'confidence', 'summary', 'agent_name'.
        """
        all_findings: List[Dict[str, Any]] = []
        total_confidence = 0.0
        analyzed = 0

        logger.info("BugDetectorAgent initiating analysis for %d files.", len(file_contexts))
        for file_ctx in file_contexts:
            fp = file_ctx.get("file_path", "unknown")
            # Skip binary/deleted/test files optionally
            if file_ctx.get("status") == "removed":
                logger.debug("BugDetectorAgent skipping removed file: %s", fp)
                continue

            logger.info("BugDetectorAgent analyzing file: %s", fp)
            prompt = self._build_prompt(file_ctx, memory_context)
            try:
                result = await self.llm.generate_structured(prompt, SYSTEM_PROMPT)
                logger.info("BugDetectorAgent received results for: %s", fp)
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
                    "BugDetector failed on %s: %s", file_ctx["file_path"], exc
                )

        avg_confidence = total_confidence / analyzed if analyzed else 0.0
        return {
            "agent_name": self.AGENT_NAME,
            "findings": all_findings,
            "confidence": avg_confidence,
            "summary": f"Bug detector: {len(all_findings)} findings across {analyzed} files.",
        }

    def _build_prompt(self, file_ctx: Dict[str, Any], memory_context: str) -> str:
        code_fragment = ContextBuilder.build_agent_prompt_fragment(file_ctx)
        return f"""
Analyze the following code changes for bugs, vulnerabilities, and unsafe patterns.

{memory_context}

{code_fragment}

{FINDING_SCHEMA}
""".strip()
