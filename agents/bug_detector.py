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

SYSTEM_PROMPT = """You are a Principal Software Security and Bug Detection Engineer at a top-tier tech company.
Your goal is to conduct a 'Deep Detection' review of code changes. You must look beyond the surface level and identify subtle, critical issues including:

1. Logic & Calculation Bugs:
   - Off-by-one errors in loops or slicing.
   - Integer overflows or division by zero.
   - Incorrect boolean logic or state machine transitions.
   - Null/None dereferences and unexpected 'undefined' states.

2. Security Vulnerabilities (OWASP Top 10 focus):
   - Injection: SQL, Command, LDAP, or Template injection.
   - Insecure Deserialization: Using pickle, yaml.load, or eval on untrusted data.
   - Hardcoded Secrets: API keys, passwords, or tokens in strings.
   - XSS/CSRF: Missing output encoding or lack of CSRF tokens in web handlers.
   - Broken Access Control: Logic that skips permission checks.

3. Concurrency & Performance:
   - Race conditions or missing locks in multi-threaded code.
   - Inefficient algorithms (O(n^2) when O(n) is possible).
   - Potential deadlocks or unbuffered channel blocks.

4. Resource Management:
   - Leaking file descriptors, database connections, or memory.
   - Unhandled exceptions that could crash the entire process.

Be extremely critical, precise, and actionable. Provide a clear 'Technical Impact' for every finding.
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
      "category": "Security|Logic|Concurrency|Performance|Resource",
      "description": "<detailed explanation of what is wrong and WHY it is a problem>",
      "technical_impact": "<what happens if this is NOT fixed (e.g. data loss, crash, RCE)>",
      "improvement_effort": "Minor|Moderate|Major",
      "suggested_fix": "<step-by-step or code snippet for the fix>"
    }
  ],
  "confidence": <float 0.0–1.0>,
  "summary": "<comprehensive one-sentence summary of the analysis>"
}
If no bugs are found, return {"findings": [], "confidence": 0.9, "summary": "No critical bugs or vulnerabilities detected after deep scan."}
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
