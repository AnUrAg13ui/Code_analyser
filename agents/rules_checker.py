"""
Rules Checker Agent.
Detects coding style violations, naming issues, architecture violations, and bad practices.
"""

import logging
from typing import Any, Dict, List

from utils.deepseek_local_client import LLMClient
from services.context_builder import ContextBuilder

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are an world-class Software Architect and Engineering Manager.
Your goal is to ensure the code changes follow best-in-class architectural patterns and project coding standards.
Focus on detecting issues that lead to 'Technial Debt':

1. Architectural Flaws:
   - Circular dependencies or tight coupling between modules.
   - God classes or methods with too many responsibilities (SRP violation).
   - Poor encapsulation and leaking internal details on public APIs.
   - Violations of the Open/Closed Principle or Liskov Substitution Principle.

2. Maintainability & Readability:
   - Obfuscated or overly clever code that is hard for others to read.
   - Poor variable/function naming (vague names like 'data', 'handler', 'temp').
   - Inconsistent coding styles (e.g. mixture of camelCase and snake_case in Python).
   - Missing or poor-quality documentation (docstrings) for public interfaces.
   - Functions that are unnecessarily complex or too long (>30 lines).

3. Anti-Patterns & Best Practices:
   - Use of 'Magic Numbers' or hardcoded strings that should be constants.
   - Mutable default arguments in Python (e.g. list/dict as default param).
   - Global state or excessive use of singletons.
   - Bad exception handling (e.g. 'try...except: pass').

Assess the 'Structural Risk' and provide a clear fix.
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
      "rule_name": "<vague name or specific rule code (e.g. PEP-8, SRP)>",
      "description": "<detailed explanation of what violation is and why it matters for maintainability>",
      "structural_risk": "<long-term impact if NOT fixed (e.g. Technical Debt, Hard to Test)>",
      "readability_impact": "High|Medium|Low",
      "suggested_fix": "<concrete refactoring advice or example code>"
    }
  ],
  "confidence": <float 0.0–1.0>,
  "summary": "<one-sentence summary of the rule-compliance scan>"
}
If no violations are found, return {"findings": [], "confidence": 0.9, "summary": "Code adheres to high architectural standards."}
"""


class RulesCheckerAgent:
    """
    Subagent responsible for enforcing project coding rules and style standards.
    """

    AGENT_NAME = "rules_checker"
    ISSUE_TYPE = "rule"

    def __init__(self, llm_client: LLMClient):
        self.llm = llm_client

    async def analyze(
        self,
        file_contexts: List[Dict[str, Any]],
        memory_context: str = "",
        active_rules: str = "",
    ) -> Dict[str, Any]:
        """
        Run rules checking over all changed files.

        Args:
            file_contexts: List of file context dicts.
            memory_context: Formatted historical memory string.
            active_rules: Formatted list of active coding rules.

        Returns:
            Dict with 'findings', 'confidence', 'summary', 'agent_name'.
        """
        all_findings: List[Dict[str, Any]] = []
        total_confidence = 0.0
        analyzed = 0

        for file_ctx in file_contexts:
            if file_ctx.get("status") == "removed":
                continue

            prompt = self._build_prompt(file_ctx, memory_context, active_rules)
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
                    "RulesChecker failed on %s: %s", file_ctx["file_path"], exc
                )

        avg_confidence = total_confidence / analyzed if analyzed else 0.0
        return {
            "agent_name": self.AGENT_NAME,
            "findings": all_findings,
            "confidence": avg_confidence,
            "summary": f"Rules checker: {len(all_findings)} violations across {analyzed} files.",
        }

    def _build_prompt(
        self, file_ctx: Dict[str, Any], memory_context: str, active_rules: str
    ) -> str:
        code_fragment = ContextBuilder.build_agent_prompt_fragment(file_ctx)
        rules_section = (
            f"\n## Active Coding Rules\n{active_rules}\n"
            if active_rules
            else ""
        )
        return f"""
Analyze the following code changes for coding rule violations and bad practices.

{memory_context}
{rules_section}
{code_fragment}

{FINDING_SCHEMA}
""".strip()
