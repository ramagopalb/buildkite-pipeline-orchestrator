"""
Automated pipeline troubleshooting and failure diagnosis.

Analyzes pipeline failures, identifies common patterns, and suggests
remediation actions - a key capability for DevOps support engineers
working with CI/CD platforms.
"""

from enum import Enum
from typing import Dict, List, Any, Optional
from dataclasses import dataclass, field


class FailureCategory(Enum):
    TIMEOUT = "timeout"
    DEPENDENCY = "dependency"
    AGENT = "agent"
    PERMISSION = "permission"
    RESOURCE = "resource"
    NETWORK = "network"
    CONFIG = "configuration"
    TEST = "test_failure"
    BUILD = "build_failure"
    UNKNOWN = "unknown"


@dataclass
class DiagnosisResult:
    """Result of automated failure diagnosis."""
    category: FailureCategory
    confidence: float  # 0.0 to 1.0
    description: str
    suggested_fixes: List[str]
    related_steps: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "category": self.category.value,
            "confidence": self.confidence,
            "description": self.description,
            "suggested_fixes": self.suggested_fixes,
            "related_steps": self.related_steps,
        }


# Known error patterns and their mappings
ERROR_PATTERNS = [
    {
        "patterns": ["timeout", "timed out", "exceeded time limit", "deadline exceeded"],
        "category": FailureCategory.TIMEOUT,
        "description": "Step exceeded its configured timeout limit",
        "fixes": [
            "Increase step timeout value in pipeline configuration",
            "Optimize the step command to run faster",
            "Check if the agent is under heavy load",
            "Split long-running steps into smaller parallel steps",
        ],
    },
    {
        "patterns": ["permission denied", "access denied", "forbidden", "401", "403"],
        "category": FailureCategory.PERMISSION,
        "description": "Step failed due to insufficient permissions",
        "fixes": [
            "Check agent credentials and access tokens",
            "Verify IAM roles and policies for cloud resources",
            "Ensure SSH keys are correctly configured",
            "Review repository access permissions",
        ],
    },
    {
        "patterns": ["out of memory", "oom", "killed", "cannot allocate memory", "memory limit"],
        "category": FailureCategory.RESOURCE,
        "description": "Step failed due to resource exhaustion (memory)",
        "fixes": [
            "Increase agent memory allocation",
            "Use a larger instance type for the agent",
            "Optimize the build process to use less memory",
            "Add memory limits to prevent runaway processes",
        ],
    },
    {
        "patterns": ["disk full", "no space left", "enospc", "disk quota exceeded"],
        "category": FailureCategory.RESOURCE,
        "description": "Step failed due to disk space exhaustion",
        "fixes": [
            "Clean up old build artifacts and caches",
            "Increase disk size on the agent",
            "Add a cleanup step before resource-intensive builds",
            "Configure artifact retention policies",
        ],
    },
    {
        "patterns": ["connection refused", "connection timed out", "dns resolution", "network unreachable",
                     "could not resolve host"],
        "category": FailureCategory.NETWORK,
        "description": "Step failed due to network connectivity issues",
        "fixes": [
            "Check network connectivity from the agent",
            "Verify DNS resolution for required hosts",
            "Check firewall rules and security groups",
            "Retry the step with exponential backoff",
        ],
    },
    {
        "patterns": ["not found", "command not found", "no such file", "module not found", "package not found"],
        "category": FailureCategory.DEPENDENCY,
        "description": "Step failed due to missing dependency or file",
        "fixes": [
            "Verify all required tools are installed on the agent",
            "Check that dependency install steps run before this step",
            "Update the agent image to include required packages",
            "Pin dependency versions to avoid breaking changes",
        ],
    },
    {
        "patterns": ["syntax error", "invalid yaml", "parse error", "invalid configuration"],
        "category": FailureCategory.CONFIG,
        "description": "Step failed due to configuration or syntax error",
        "fixes": [
            "Validate pipeline YAML syntax",
            "Check environment variable substitution",
            "Review recent configuration changes",
            "Use a linter to validate pipeline config before commit",
        ],
    },
    {
        "patterns": ["test failed", "assertion error", "expected", "actual", "failures=", "errors="],
        "category": FailureCategory.TEST,
        "description": "Step failed due to test failures",
        "fixes": [
            "Review test output for specific failure details",
            "Check if tests are flaky (retry to confirm)",
            "Verify test environment matches expectations",
            "Run tests locally to reproduce the failure",
        ],
    },
    {
        "patterns": ["build failed", "compilation error", "compile error", "build error", "exit code"],
        "category": FailureCategory.BUILD,
        "description": "Step failed during build/compilation",
        "fixes": [
            "Review build logs for specific error messages",
            "Check for recent code changes that broke the build",
            "Verify build dependencies are up to date",
            "Try a clean build (clear caches)",
        ],
    },
]


class PipelineTroubleshooter:
    """Automated diagnosis of CI/CD pipeline failures."""

    def __init__(self):
        self.patterns = ERROR_PATTERNS
        self.history: List[DiagnosisResult] = []

    def diagnose(self, error_output: str, step_name: str = "",
                 step_duration: Optional[float] = None,
                 step_timeout: Optional[int] = None) -> DiagnosisResult:
        """Diagnose a pipeline failure based on error output and context."""
        error_lower = error_output.lower()
        matches = []

        for pattern_def in self.patterns:
            match_count = sum(
                1 for p in pattern_def["patterns"]
                if p.lower() in error_lower
            )
            if match_count > 0:
                confidence = min(0.95, 0.5 + (match_count * 0.15))
                matches.append({
                    "category": pattern_def["category"],
                    "confidence": confidence,
                    "description": pattern_def["description"],
                    "fixes": pattern_def["fixes"],
                })

        # Check for timeout based on duration context
        if step_duration is not None and step_timeout is not None:
            if step_duration >= step_timeout * 0.95:
                matches.append({
                    "category": FailureCategory.TIMEOUT,
                    "confidence": 0.9,
                    "description": f"Step ran for {step_duration:.0f}s against {step_timeout}s timeout",
                    "fixes": [
                        "Increase step timeout value",
                        "Optimize step to run faster",
                        "Check for hanging processes",
                    ],
                })

        if not matches:
            result = DiagnosisResult(
                category=FailureCategory.UNKNOWN,
                confidence=0.1,
                description="Unable to automatically determine failure cause",
                suggested_fixes=[
                    "Review the full build log manually",
                    "Check recent code changes for potential issues",
                    "Try re-running the pipeline",
                    "Contact support with the error output",
                ],
                related_steps=[step_name] if step_name else [],
            )
        else:
            # Pick highest confidence match
            best = max(matches, key=lambda m: m["confidence"])
            result = DiagnosisResult(
                category=best["category"],
                confidence=best["confidence"],
                description=best["description"],
                suggested_fixes=best["fixes"],
                related_steps=[step_name] if step_name else [],
            )

        self.history.append(result)
        return result

    def diagnose_agent_issue(self, agent_health: Dict[str, Any]) -> DiagnosisResult:
        """Diagnose issues based on agent health data."""
        issues = agent_health.get("issues", [])
        status = agent_health.get("status", "unknown")

        if status == "lost":
            return DiagnosisResult(
                category=FailureCategory.AGENT,
                confidence=0.9,
                description="Agent has stopped sending heartbeats",
                suggested_fixes=[
                    "Check if the agent process is still running",
                    "Verify network connectivity to the CI/CD server",
                    "Check agent logs for errors",
                    "Restart the agent if it has crashed",
                ],
            )

        if any("cpu" in issue.lower() for issue in issues):
            return DiagnosisResult(
                category=FailureCategory.RESOURCE,
                confidence=0.8,
                description="Agent CPU is overloaded",
                suggested_fixes=[
                    "Reduce parallel job count on this agent",
                    "Use a more powerful instance type",
                    "Distribute builds across more agents",
                ],
            )

        if any("memory" in issue.lower() for issue in issues):
            return DiagnosisResult(
                category=FailureCategory.RESOURCE,
                confidence=0.8,
                description="Agent memory is nearly exhausted",
                suggested_fixes=[
                    "Increase agent memory",
                    "Reduce parallel job count",
                    "Check for memory leaks in build processes",
                ],
            )

        if any("disk" in issue.lower() for issue in issues):
            return DiagnosisResult(
                category=FailureCategory.RESOURCE,
                confidence=0.85,
                description="Agent disk space is critically low",
                suggested_fixes=[
                    "Clean up old build artifacts and docker images",
                    "Increase disk size",
                    "Configure automatic cleanup policies",
                ],
            )

        return DiagnosisResult(
            category=FailureCategory.UNKNOWN,
            confidence=0.2,
            description="Agent health issue detected but cause unclear",
            suggested_fixes=[
                "Review agent logs for detailed error information",
                "Check system metrics for anomalies",
            ],
        )

    def get_common_failures(self) -> Dict[str, int]:
        """Get counts of failure categories from diagnosis history."""
        counts: Dict[str, int] = {}
        for result in self.history:
            cat = result.category.value
            counts[cat] = counts.get(cat, 0) + 1
        return counts
