"""Tests for automated pipeline troubleshooting."""

import pytest
from orchestrator.troubleshooter import (
    PipelineTroubleshooter, FailureCategory, DiagnosisResult,
)


@pytest.fixture
def troubleshooter():
    return PipelineTroubleshooter()


class TestFailureDiagnosis:
    def test_diagnose_timeout(self, troubleshooter):
        result = troubleshooter.diagnose("Error: step timed out after 600s")
        assert result.category == FailureCategory.TIMEOUT
        assert result.confidence > 0.5
        assert len(result.suggested_fixes) > 0

    def test_diagnose_permission(self, troubleshooter):
        result = troubleshooter.diagnose("Error: permission denied accessing /var/lib/docker")
        assert result.category == FailureCategory.PERMISSION

    def test_diagnose_oom(self, troubleshooter):
        result = troubleshooter.diagnose("Process killed: out of memory")
        assert result.category == FailureCategory.RESOURCE

    def test_diagnose_disk_full(self, troubleshooter):
        result = troubleshooter.diagnose("write failed: no space left on device")
        assert result.category == FailureCategory.RESOURCE

    def test_diagnose_network(self, troubleshooter):
        result = troubleshooter.diagnose("Error: connection refused to registry.example.com")
        assert result.category == FailureCategory.NETWORK

    def test_diagnose_dependency(self, troubleshooter):
        result = troubleshooter.diagnose("bash: terraform: command not found")
        assert result.category == FailureCategory.DEPENDENCY

    def test_diagnose_config(self, troubleshooter):
        result = troubleshooter.diagnose("Error: invalid YAML syntax on line 42")
        assert result.category == FailureCategory.CONFIG

    def test_diagnose_test_failure(self, troubleshooter):
        result = troubleshooter.diagnose("FAILED test_login: assertion error expected 200 got 500")
        assert result.category == FailureCategory.TEST

    def test_diagnose_build_failure(self, troubleshooter):
        result = troubleshooter.diagnose("Build failed: compilation error in main.go")
        assert result.category == FailureCategory.BUILD

    def test_diagnose_unknown(self, troubleshooter):
        result = troubleshooter.diagnose("Something weird happened xyz123")
        assert result.category == FailureCategory.UNKNOWN
        assert result.confidence < 0.5

    def test_diagnose_with_step_name(self, troubleshooter):
        result = troubleshooter.diagnose("timed out", step_name="build")
        assert "build" in result.related_steps

    def test_diagnose_timeout_by_duration(self, troubleshooter):
        result = troubleshooter.diagnose(
            "Process exited", step_duration=595.0, step_timeout=600
        )
        assert result.category == FailureCategory.TIMEOUT

    def test_multiple_pattern_matches(self, troubleshooter):
        # Error with both timeout and network patterns
        result = troubleshooter.diagnose("connection timed out while fetching dependencies")
        assert result.category in (FailureCategory.TIMEOUT, FailureCategory.NETWORK)
        assert result.confidence > 0.5

    def test_diagnosis_result_to_dict(self, troubleshooter):
        result = troubleshooter.diagnose("permission denied")
        d = result.to_dict()
        assert "category" in d
        assert "confidence" in d
        assert "suggested_fixes" in d


class TestAgentDiagnosis:
    def test_diagnose_lost_agent(self, troubleshooter):
        health = {"status": "lost", "issues": ["Agent heartbeat timeout"]}
        result = troubleshooter.diagnose_agent_issue(health)
        assert result.category == FailureCategory.AGENT

    def test_diagnose_high_cpu(self, troubleshooter):
        health = {"status": "idle", "issues": ["High CPU usage: 95%"]}
        result = troubleshooter.diagnose_agent_issue(health)
        assert result.category == FailureCategory.RESOURCE

    def test_diagnose_high_memory(self, troubleshooter):
        health = {"status": "idle", "issues": ["High memory usage: 92%"]}
        result = troubleshooter.diagnose_agent_issue(health)
        assert result.category == FailureCategory.RESOURCE

    def test_diagnose_disk_issue(self, troubleshooter):
        health = {"status": "idle", "issues": ["Disk nearly full: 96%"]}
        result = troubleshooter.diagnose_agent_issue(health)
        assert result.category == FailureCategory.RESOURCE

    def test_diagnose_unknown_agent_issue(self, troubleshooter):
        health = {"status": "idle", "issues": ["Something weird"]}
        result = troubleshooter.diagnose_agent_issue(health)
        assert result.category == FailureCategory.UNKNOWN


class TestDiagnosisHistory:
    def test_history_tracking(self, troubleshooter):
        troubleshooter.diagnose("timed out")
        troubleshooter.diagnose("permission denied")
        troubleshooter.diagnose("timed out again")
        assert len(troubleshooter.history) == 3

    def test_common_failures(self, troubleshooter):
        troubleshooter.diagnose("timed out")
        troubleshooter.diagnose("permission denied")
        troubleshooter.diagnose("another timeout exceeded")
        counts = troubleshooter.get_common_failures()
        assert counts.get("timeout", 0) == 2
        assert counts.get("permission", 0) == 1
