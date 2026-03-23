"""Tests for pipeline configuration and execution tracking."""

import pytest
from orchestrator.pipeline import (
    PipelineManager, Pipeline, PipelineStep,
    StepStatus, PipelineStatus,
)


@pytest.fixture
def manager():
    return PipelineManager()


@pytest.fixture
def simple_steps():
    return [
        {"name": "build", "command": "make build", "timeout": 300},
        {"name": "test", "command": "make test", "timeout": 600},
        {"name": "deploy", "command": "make deploy", "depends_on": ["build", "test"]},
    ]


class TestPipelineCreation:
    def test_create_pipeline(self, manager, simple_steps):
        pipeline = manager.create_pipeline("deploy-app", simple_steps)
        assert pipeline.name == "deploy-app"
        assert len(pipeline.steps) == 3
        assert pipeline.status == PipelineStatus.CREATED

    def test_create_pipeline_with_metadata(self, manager, simple_steps):
        pipeline = manager.create_pipeline("deploy-app", simple_steps,
                                           metadata={"branch": "main"})
        assert pipeline.metadata["branch"] == "main"

    def test_pipeline_has_unique_id(self, manager, simple_steps):
        p1 = manager.create_pipeline("app1", simple_steps)
        p2 = manager.create_pipeline("app2", simple_steps)
        assert p1.id != p2.id

    def test_pipeline_stored_in_manager(self, manager, simple_steps):
        pipeline = manager.create_pipeline("deploy-app", simple_steps)
        assert manager.get_pipeline(pipeline.id) is pipeline

    def test_list_pipelines(self, manager, simple_steps):
        manager.create_pipeline("app1", simple_steps)
        manager.create_pipeline("app2", simple_steps)
        assert len(manager.list_pipelines()) == 2


class TestPipelineValidation:
    def test_valid_pipeline(self, manager, simple_steps):
        pipeline = manager.create_pipeline("deploy-app", simple_steps)
        errors = manager.validate_pipeline(pipeline)
        assert errors == []

    def test_empty_pipeline(self, manager):
        pipeline = manager.create_pipeline("empty", [])
        errors = manager.validate_pipeline(pipeline)
        assert "Pipeline has no steps" in errors

    def test_duplicate_step_names(self, manager):
        steps = [
            {"name": "build", "command": "make build"},
            {"name": "build", "command": "make build2"},
        ]
        pipeline = manager.create_pipeline("dup", steps)
        errors = manager.validate_pipeline(pipeline)
        assert any("Duplicate" in e for e in errors)

    def test_unknown_dependency(self, manager):
        steps = [
            {"name": "deploy", "command": "make deploy", "depends_on": ["nonexistent"]},
        ]
        pipeline = manager.create_pipeline("bad-dep", steps)
        errors = manager.validate_pipeline(pipeline)
        assert any("unknown step" in e for e in errors)

    def test_self_dependency(self, manager):
        steps = [
            {"name": "build", "command": "make build", "depends_on": ["build"]},
        ]
        pipeline = manager.create_pipeline("self-dep", steps)
        errors = manager.validate_pipeline(pipeline)
        assert any("depends on itself" in e for e in errors)

    def test_empty_command(self, manager):
        steps = [{"name": "noop", "command": ""}]
        pipeline = manager.create_pipeline("no-cmd", steps)
        errors = manager.validate_pipeline(pipeline)
        assert any("no command" in e for e in errors)

    def test_circular_dependency(self, manager):
        steps = [
            {"name": "a", "command": "cmd", "depends_on": ["b"]},
            {"name": "b", "command": "cmd", "depends_on": ["a"]},
        ]
        pipeline = manager.create_pipeline("circular", steps)
        errors = manager.validate_pipeline(pipeline)
        assert any("circular" in e.lower() for e in errors)


class TestPipelineYaml:
    def test_load_from_yaml(self, manager):
        yaml_content = """
pipeline: my-build
steps:
  - name: build
    command: make build
    timeout: 300
  - name: test
    command: make test
    depends_on:
      - build
"""
        pipeline = manager.load_from_yaml(yaml_content)
        assert pipeline.name == "my-build"
        assert len(pipeline.steps) == 2
        assert pipeline.steps[1].depends_on == ["build"]


class TestPipelineExecution:
    def test_start_step(self, manager, simple_steps):
        pipeline = manager.create_pipeline("app", simple_steps)
        assert manager.start_step(pipeline, "build")
        assert pipeline.get_step("build").status == StepStatus.RUNNING
        assert pipeline.status == PipelineStatus.RUNNING

    def test_complete_step_success(self, manager, simple_steps):
        pipeline = manager.create_pipeline("app", simple_steps)
        manager.start_step(pipeline, "build")
        assert manager.complete_step(pipeline, "build", exit_code=0)
        assert pipeline.get_step("build").status == StepStatus.PASSED

    def test_complete_step_failure(self, manager, simple_steps):
        pipeline = manager.create_pipeline("app", simple_steps)
        manager.start_step(pipeline, "build")
        assert manager.complete_step(pipeline, "build", exit_code=1)
        assert pipeline.get_step("build").status == StepStatus.FAILED

    def test_runnable_steps(self, manager, simple_steps):
        pipeline = manager.create_pipeline("app", simple_steps)
        runnable = pipeline.get_runnable_steps()
        # build and test have no deps, so both are runnable
        names = {s.name for s in runnable}
        assert "build" in names
        assert "test" in names
        assert "deploy" not in names

    def test_blocked_steps_after_failure(self, manager, simple_steps):
        pipeline = manager.create_pipeline("app", simple_steps)
        manager.start_step(pipeline, "build")
        manager.complete_step(pipeline, "build", exit_code=1)
        # deploy depends on build, should be blocked
        deploy = pipeline.get_step("deploy")
        assert deploy.status == StepStatus.BLOCKED

    def test_pipeline_passes_when_all_steps_pass(self, manager):
        steps = [
            {"name": "build", "command": "make build"},
            {"name": "test", "command": "make test"},
        ]
        pipeline = manager.create_pipeline("app", steps)
        manager.start_step(pipeline, "build")
        manager.complete_step(pipeline, "build", exit_code=0)
        manager.start_step(pipeline, "test")
        manager.complete_step(pipeline, "test", exit_code=0)
        assert pipeline.status == PipelineStatus.PASSED

    def test_cancel_pipeline(self, manager, simple_steps):
        pipeline = manager.create_pipeline("app", simple_steps)
        manager.start_step(pipeline, "build")
        manager.cancel_pipeline(pipeline)
        assert pipeline.status == PipelineStatus.CANCELED
        assert pipeline.get_step("build").status == StepStatus.CANCELED

    def test_step_retry(self, manager):
        steps = [{"name": "flaky", "command": "test", "retry": 1}]
        pipeline = manager.create_pipeline("app", steps)
        manager.start_step(pipeline, "flaky")
        manager.complete_step(pipeline, "flaky", exit_code=1)
        # Should be back to pending for retry
        assert pipeline.get_step("flaky").status == StepStatus.PENDING
        assert pipeline.get_step("flaky").attempt == 1

    def test_step_to_dict(self, manager, simple_steps):
        pipeline = manager.create_pipeline("app", simple_steps)
        d = pipeline.get_step("build").to_dict()
        assert d["name"] == "build"
        assert d["status"] == "pending"

    def test_pipeline_to_dict(self, manager, simple_steps):
        pipeline = manager.create_pipeline("app", simple_steps)
        d = pipeline.to_dict()
        assert d["name"] == "app"
        assert len(d["steps"]) == 3
