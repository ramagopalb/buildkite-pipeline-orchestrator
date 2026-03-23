"""
Pipeline configuration management and execution tracking.

Handles pipeline creation, validation, step dependency resolution,
and execution status monitoring - core patterns used by CI/CD platforms.
"""

import yaml
import time
import uuid
from enum import Enum
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field


class StepStatus(Enum):
    PENDING = "pending"
    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"
    BLOCKED = "blocked"
    CANCELED = "canceled"


class PipelineStatus(Enum):
    CREATED = "created"
    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"
    CANCELED = "canceled"


@dataclass
class PipelineStep:
    """Represents a single step in a CI/CD pipeline."""
    name: str
    command: str
    timeout: int = 600
    depends_on: List[str] = field(default_factory=list)
    retry: int = 0
    agents: Dict[str, str] = field(default_factory=dict)
    env: Dict[str, str] = field(default_factory=dict)
    status: StepStatus = StepStatus.PENDING
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    exit_code: Optional[int] = None
    attempt: int = 0

    @property
    def duration(self) -> Optional[float]:
        if self.started_at and self.finished_at:
            return self.finished_at - self.started_at
        return None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "command": self.command,
            "timeout": self.timeout,
            "depends_on": self.depends_on,
            "status": self.status.value,
            "duration": self.duration,
            "exit_code": self.exit_code,
            "attempt": self.attempt,
        }


@dataclass
class Pipeline:
    """Represents a CI/CD pipeline with steps and execution state."""
    name: str
    id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    steps: List[PipelineStep] = field(default_factory=list)
    status: PipelineStatus = PipelineStatus.CREATED
    created_at: float = field(default_factory=time.time)
    metadata: Dict[str, str] = field(default_factory=dict)

    def get_step(self, name: str) -> Optional[PipelineStep]:
        for step in self.steps:
            if step.name == name:
                return step
        return None

    def get_runnable_steps(self) -> List[PipelineStep]:
        """Return steps whose dependencies are all passed."""
        runnable = []
        for step in self.steps:
            if step.status != StepStatus.PENDING:
                continue
            deps_met = all(
                self.get_step(dep) and self.get_step(dep).status == StepStatus.PASSED
                for dep in step.depends_on
            )
            if deps_met:
                runnable.append(step)
        return runnable

    def get_blocked_steps(self) -> List[PipelineStep]:
        """Return steps blocked by failed dependencies."""
        blocked = []
        for step in self.steps:
            if step.status != StepStatus.PENDING:
                continue
            for dep in step.depends_on:
                dep_step = self.get_step(dep)
                if dep_step and dep_step.status == StepStatus.FAILED:
                    blocked.append(step)
                    break
        return blocked

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "status": self.status.value,
            "steps": [s.to_dict() for s in self.steps],
            "metadata": self.metadata,
        }


class PipelineManager:
    """Manages pipeline lifecycle: creation, validation, and execution tracking."""

    def __init__(self):
        self.pipelines: Dict[str, Pipeline] = {}

    def create_pipeline(self, name: str, steps: List[Dict[str, Any]],
                        metadata: Optional[Dict[str, str]] = None) -> Pipeline:
        """Create a new pipeline from step definitions."""
        pipeline_steps = []
        for step_def in steps:
            step = PipelineStep(
                name=step_def["name"],
                command=step_def.get("command", ""),
                timeout=step_def.get("timeout", 600),
                depends_on=step_def.get("depends_on", []),
                retry=step_def.get("retry", 0),
                agents=step_def.get("agents", {}),
                env=step_def.get("env", {}),
            )
            pipeline_steps.append(step)

        pipeline = Pipeline(
            name=name,
            steps=pipeline_steps,
            metadata=metadata or {},
        )
        self.pipelines[pipeline.id] = pipeline
        return pipeline

    def load_from_yaml(self, yaml_content: str) -> Pipeline:
        """Load a pipeline definition from YAML content."""
        config = yaml.safe_load(yaml_content)
        if not isinstance(config, dict):
            raise ValueError("Invalid pipeline YAML: root must be a mapping")

        name = config.get("pipeline", config.get("name", "unnamed"))
        steps = config.get("steps", [])
        metadata = config.get("metadata", {})

        return self.create_pipeline(name, steps, metadata)

    def validate_pipeline(self, pipeline: Pipeline) -> List[str]:
        """Validate pipeline configuration and return list of errors."""
        errors = []
        step_names = {s.name for s in pipeline.steps}

        if not pipeline.steps:
            errors.append("Pipeline has no steps")

        seen_names = set()
        for step in pipeline.steps:
            if not step.name:
                errors.append("Step has empty name")
            if step.name in seen_names:
                errors.append(f"Duplicate step name: {step.name}")
            seen_names.add(step.name)

            if not step.command:
                errors.append(f"Step '{step.name}' has no command")

            if step.timeout <= 0:
                errors.append(f"Step '{step.name}' has invalid timeout: {step.timeout}")

            for dep in step.depends_on:
                if dep not in step_names:
                    errors.append(f"Step '{step.name}' depends on unknown step: {dep}")
                if dep == step.name:
                    errors.append(f"Step '{step.name}' depends on itself")

        # Check for circular dependencies
        if self._has_circular_deps(pipeline):
            errors.append("Pipeline has circular dependencies")

        return errors

    def _has_circular_deps(self, pipeline: Pipeline) -> bool:
        """Detect circular dependencies using DFS."""
        visited = set()
        in_stack = set()

        def dfs(step_name: str) -> bool:
            visited.add(step_name)
            in_stack.add(step_name)
            step = pipeline.get_step(step_name)
            if step:
                for dep in step.depends_on:
                    if dep not in visited:
                        if dfs(dep):
                            return True
                    elif dep in in_stack:
                        return True
            in_stack.discard(step_name)
            return False

        for step in pipeline.steps:
            if step.name not in visited:
                if dfs(step.name):
                    return True
        return False

    def start_step(self, pipeline: Pipeline, step_name: str) -> bool:
        """Mark a step as running."""
        step = pipeline.get_step(step_name)
        if not step or step.status != StepStatus.PENDING:
            return False
        step.status = StepStatus.RUNNING
        step.started_at = time.time()
        step.attempt += 1
        if pipeline.status == PipelineStatus.CREATED:
            pipeline.status = PipelineStatus.RUNNING
        return True

    def complete_step(self, pipeline: Pipeline, step_name: str,
                      exit_code: int = 0) -> bool:
        """Mark a step as completed with the given exit code."""
        step = pipeline.get_step(step_name)
        if not step or step.status != StepStatus.RUNNING:
            return False

        step.finished_at = time.time()
        step.exit_code = exit_code

        if exit_code == 0:
            step.status = StepStatus.PASSED
        else:
            if step.attempt <= step.retry:
                step.status = StepStatus.PENDING
                step.started_at = None
                step.finished_at = None
            else:
                step.status = StepStatus.FAILED
                # Mark downstream steps as blocked
                for blocked in pipeline.get_blocked_steps():
                    blocked.status = StepStatus.BLOCKED

        # Update pipeline status
        self._update_pipeline_status(pipeline)
        return True

    def _update_pipeline_status(self, pipeline: Pipeline):
        """Update overall pipeline status based on step statuses."""
        statuses = {s.status for s in pipeline.steps}

        if all(s == StepStatus.PASSED for s in statuses):
            pipeline.status = PipelineStatus.PASSED
        elif StepStatus.FAILED in statuses:
            # Check if there are still runnable steps
            if not pipeline.get_runnable_steps():
                has_running = StepStatus.RUNNING in statuses
                if not has_running:
                    pipeline.status = PipelineStatus.FAILED
        elif StepStatus.CANCELED in statuses:
            pipeline.status = PipelineStatus.CANCELED

    def cancel_pipeline(self, pipeline: Pipeline):
        """Cancel a running pipeline."""
        for step in pipeline.steps:
            if step.status in (StepStatus.PENDING, StepStatus.RUNNING, StepStatus.BLOCKED):
                step.status = StepStatus.CANCELED
        pipeline.status = PipelineStatus.CANCELED

    def get_pipeline(self, pipeline_id: str) -> Optional[Pipeline]:
        return self.pipelines.get(pipeline_id)

    def list_pipelines(self) -> List[Pipeline]:
        return list(self.pipelines.values())
