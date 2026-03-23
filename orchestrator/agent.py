"""
Build agent management and health monitoring.

Handles agent registration, health checks, resource tracking,
and queue-based job assignment - patterns used by CI/CD platforms
for distributed build execution.
"""

import time
import uuid
from enum import Enum
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field


class AgentStatus(Enum):
    IDLE = "idle"
    BUSY = "busy"
    STOPPING = "stopping"
    STOPPED = "stopped"
    DISCONNECTED = "disconnected"
    LOST = "lost"


@dataclass
class AgentMetrics:
    """Resource metrics for a build agent."""
    cpu_percent: float = 0.0
    memory_percent: float = 0.0
    disk_percent: float = 0.0
    running_jobs: int = 0
    completed_jobs: int = 0
    failed_jobs: int = 0

    @property
    def is_healthy(self) -> bool:
        return (self.cpu_percent < 90.0 and
                self.memory_percent < 90.0 and
                self.disk_percent < 95.0)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "cpu_percent": self.cpu_percent,
            "memory_percent": self.memory_percent,
            "disk_percent": self.disk_percent,
            "running_jobs": self.running_jobs,
            "completed_jobs": self.completed_jobs,
            "failed_jobs": self.failed_jobs,
            "is_healthy": self.is_healthy,
        }


@dataclass
class Agent:
    """Represents a build agent in the CI/CD system."""
    name: str
    id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    tags: List[str] = field(default_factory=list)
    queue: str = "default"
    status: AgentStatus = AgentStatus.IDLE
    metrics: AgentMetrics = field(default_factory=AgentMetrics)
    registered_at: float = field(default_factory=time.time)
    last_heartbeat: float = field(default_factory=time.time)
    current_job: Optional[str] = None
    max_parallel_jobs: int = 1
    metadata: Dict[str, str] = field(default_factory=dict)

    @property
    def uptime(self) -> float:
        return time.time() - self.registered_at

    @property
    def seconds_since_heartbeat(self) -> float:
        return time.time() - self.last_heartbeat

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "tags": self.tags,
            "queue": self.queue,
            "status": self.status.value,
            "metrics": self.metrics.to_dict(),
            "current_job": self.current_job,
            "seconds_since_heartbeat": round(self.seconds_since_heartbeat, 1),
        }


class AgentPool:
    """Manages a pool of build agents with health monitoring and job assignment."""

    HEARTBEAT_TIMEOUT = 60.0  # seconds before agent considered lost

    def __init__(self):
        self.agents: Dict[str, Agent] = {}

    def register_agent(self, name: str, tags: Optional[List[str]] = None,
                       queue: str = "default", max_parallel: int = 1,
                       metadata: Optional[Dict[str, str]] = None) -> Agent:
        """Register a new build agent."""
        agent = Agent(
            name=name,
            tags=tags or [],
            queue=queue,
            max_parallel_jobs=max_parallel,
            metadata=metadata or {},
        )
        self.agents[agent.id] = agent
        return agent

    def deregister_agent(self, agent_id: str) -> bool:
        """Remove an agent from the pool."""
        if agent_id in self.agents:
            agent = self.agents[agent_id]
            agent.status = AgentStatus.STOPPED
            del self.agents[agent_id]
            return True
        return False

    def heartbeat(self, agent_id: str, metrics: Optional[Dict[str, float]] = None) -> bool:
        """Update agent heartbeat and optionally update metrics."""
        agent = self.agents.get(agent_id)
        if not agent:
            return False

        agent.last_heartbeat = time.time()

        if agent.status == AgentStatus.DISCONNECTED:
            agent.status = AgentStatus.IDLE if not agent.current_job else AgentStatus.BUSY

        if metrics:
            agent.metrics.cpu_percent = metrics.get("cpu_percent", agent.metrics.cpu_percent)
            agent.metrics.memory_percent = metrics.get("memory_percent", agent.metrics.memory_percent)
            agent.metrics.disk_percent = metrics.get("disk_percent", agent.metrics.disk_percent)

        return True

    def check_health(self, agent_id: str) -> Dict[str, Any]:
        """Check health status of a specific agent."""
        agent = self.agents.get(agent_id)
        if not agent:
            return {"status": "not_found", "healthy": False}

        # Check for stale heartbeat
        if agent.seconds_since_heartbeat > self.HEARTBEAT_TIMEOUT:
            agent.status = AgentStatus.LOST

        issues = []
        if agent.status == AgentStatus.LOST:
            issues.append("Agent heartbeat timeout - may be disconnected")
        if agent.status == AgentStatus.DISCONNECTED:
            issues.append("Agent is disconnected")
        if not agent.metrics.is_healthy:
            if agent.metrics.cpu_percent >= 90:
                issues.append(f"High CPU usage: {agent.metrics.cpu_percent}%")
            if agent.metrics.memory_percent >= 90:
                issues.append(f"High memory usage: {agent.metrics.memory_percent}%")
            if agent.metrics.disk_percent >= 95:
                issues.append(f"Disk nearly full: {agent.metrics.disk_percent}%")

        return {
            "agent_id": agent.id,
            "agent_name": agent.name,
            "status": agent.status.value,
            "healthy": len(issues) == 0 and agent.status not in (
                AgentStatus.LOST, AgentStatus.DISCONNECTED, AgentStatus.STOPPED
            ),
            "issues": issues,
            "metrics": agent.metrics.to_dict(),
        }

    def check_all_health(self) -> Dict[str, Any]:
        """Check health of all agents in the pool."""
        results = {}
        for agent_id in self.agents:
            results[agent_id] = self.check_health(agent_id)

        total = len(results)
        healthy = sum(1 for r in results.values() if r.get("healthy", False))

        return {
            "total_agents": total,
            "healthy_agents": healthy,
            "unhealthy_agents": total - healthy,
            "agents": results,
        }

    def find_available_agent(self, queue: str = "default",
                             required_tags: Optional[List[str]] = None) -> Optional[Agent]:
        """Find an available agent matching queue and tag requirements."""
        required_tags = required_tags or []

        candidates = []
        for agent in self.agents.values():
            if agent.status != AgentStatus.IDLE:
                continue
            if agent.queue != queue:
                continue
            if not all(tag in agent.tags for tag in required_tags):
                continue
            if agent.metrics.running_jobs >= agent.max_parallel_jobs:
                continue
            candidates.append(agent)

        if not candidates:
            return None

        # Prefer agent with lowest resource usage
        candidates.sort(key=lambda a: a.metrics.cpu_percent + a.metrics.memory_percent)
        return candidates[0]

    def assign_job(self, agent_id: str, job_id: str) -> bool:
        """Assign a job to an agent."""
        agent = self.agents.get(agent_id)
        if not agent or agent.status != AgentStatus.IDLE:
            return False

        agent.current_job = job_id
        agent.status = AgentStatus.BUSY
        agent.metrics.running_jobs += 1
        return True

    def complete_job(self, agent_id: str, success: bool = True) -> bool:
        """Mark current job on agent as complete."""
        agent = self.agents.get(agent_id)
        if not agent or agent.status != AgentStatus.BUSY:
            return False

        agent.current_job = None
        agent.status = AgentStatus.IDLE
        agent.metrics.running_jobs = max(0, agent.metrics.running_jobs - 1)

        if success:
            agent.metrics.completed_jobs += 1
        else:
            agent.metrics.failed_jobs += 1

        return True

    def get_agent(self, agent_id: str) -> Optional[Agent]:
        return self.agents.get(agent_id)

    def list_agents(self, queue: Optional[str] = None,
                    status: Optional[AgentStatus] = None) -> List[Agent]:
        """List agents with optional filtering."""
        agents = list(self.agents.values())
        if queue:
            agents = [a for a in agents if a.queue == queue]
        if status:
            agents = [a for a in agents if a.status == status]
        return agents

    def get_pool_stats(self) -> Dict[str, Any]:
        """Get aggregate statistics for the agent pool."""
        agents = list(self.agents.values())
        if not agents:
            return {"total": 0, "by_status": {}, "by_queue": {}}

        by_status = {}
        for agent in agents:
            status = agent.status.value
            by_status[status] = by_status.get(status, 0) + 1

        by_queue = {}
        for agent in agents:
            q = agent.queue
            if q not in by_queue:
                by_queue[q] = {"total": 0, "idle": 0, "busy": 0}
            by_queue[q]["total"] += 1
            if agent.status == AgentStatus.IDLE:
                by_queue[q]["idle"] += 1
            elif agent.status == AgentStatus.BUSY:
                by_queue[q]["busy"] += 1

        return {
            "total": len(agents),
            "by_status": by_status,
            "by_queue": by_queue,
            "total_completed_jobs": sum(a.metrics.completed_jobs for a in agents),
            "total_failed_jobs": sum(a.metrics.failed_jobs for a in agents),
        }
