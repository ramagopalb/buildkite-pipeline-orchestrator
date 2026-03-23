"""Tests for build agent management and health monitoring."""

import time
import pytest
from orchestrator.agent import AgentPool, Agent, AgentStatus, AgentMetrics


@pytest.fixture
def pool():
    return AgentPool()


@pytest.fixture
def pool_with_agents(pool):
    pool.register_agent("agent-1", tags=["linux", "docker"], queue="default")
    pool.register_agent("agent-2", tags=["linux", "gpu"], queue="gpu")
    pool.register_agent("agent-3", tags=["linux", "docker"], queue="default")
    return pool


class TestAgentRegistration:
    def test_register_agent(self, pool):
        agent = pool.register_agent("agent-1", tags=["linux"])
        assert agent.name == "agent-1"
        assert agent.status == AgentStatus.IDLE
        assert "linux" in agent.tags

    def test_register_with_queue(self, pool):
        agent = pool.register_agent("agent-1", queue="deploy")
        assert agent.queue == "deploy"

    def test_deregister_agent(self, pool):
        agent = pool.register_agent("agent-1")
        assert pool.deregister_agent(agent.id)
        assert agent.id not in pool.agents

    def test_deregister_nonexistent(self, pool):
        assert not pool.deregister_agent("fake-id")

    def test_unique_ids(self, pool):
        a1 = pool.register_agent("agent-1")
        a2 = pool.register_agent("agent-2")
        assert a1.id != a2.id


class TestAgentHealth:
    def test_healthy_agent(self, pool):
        agent = pool.register_agent("agent-1")
        health = pool.check_health(agent.id)
        assert health["healthy"] is True
        assert health["issues"] == []

    def test_high_cpu_unhealthy(self, pool):
        agent = pool.register_agent("agent-1")
        agent.metrics.cpu_percent = 95.0
        health = pool.check_health(agent.id)
        assert health["healthy"] is False
        assert any("CPU" in issue for issue in health["issues"])

    def test_high_memory_unhealthy(self, pool):
        agent = pool.register_agent("agent-1")
        agent.metrics.memory_percent = 92.0
        health = pool.check_health(agent.id)
        assert health["healthy"] is False
        assert any("memory" in issue for issue in health["issues"])

    def test_disk_full_unhealthy(self, pool):
        agent = pool.register_agent("agent-1")
        agent.metrics.disk_percent = 96.0
        health = pool.check_health(agent.id)
        assert health["healthy"] is False
        assert any("Disk" in issue for issue in health["issues"])

    def test_lost_agent(self, pool):
        agent = pool.register_agent("agent-1")
        agent.last_heartbeat = time.time() - 120  # 2 minutes ago
        health = pool.check_health(agent.id)
        assert health["healthy"] is False
        assert agent.status == AgentStatus.LOST

    def test_check_nonexistent(self, pool):
        health = pool.check_health("fake-id")
        assert health["healthy"] is False
        assert health["status"] == "not_found"

    def test_check_all_health(self, pool_with_agents):
        result = pool_with_agents.check_all_health()
        assert result["total_agents"] == 3
        assert result["healthy_agents"] == 3

    def test_metrics_is_healthy(self):
        m = AgentMetrics(cpu_percent=50, memory_percent=60, disk_percent=70)
        assert m.is_healthy is True
        m.cpu_percent = 95
        assert m.is_healthy is False


class TestAgentHeartbeat:
    def test_heartbeat_updates_time(self, pool):
        agent = pool.register_agent("agent-1")
        old_hb = agent.last_heartbeat
        time.sleep(0.01)
        pool.heartbeat(agent.id)
        assert agent.last_heartbeat > old_hb

    def test_heartbeat_with_metrics(self, pool):
        agent = pool.register_agent("agent-1")
        pool.heartbeat(agent.id, {"cpu_percent": 45.0, "memory_percent": 60.0})
        assert agent.metrics.cpu_percent == 45.0
        assert agent.metrics.memory_percent == 60.0

    def test_heartbeat_recovers_disconnected(self, pool):
        agent = pool.register_agent("agent-1")
        agent.status = AgentStatus.DISCONNECTED
        pool.heartbeat(agent.id)
        assert agent.status == AgentStatus.IDLE

    def test_heartbeat_nonexistent(self, pool):
        assert not pool.heartbeat("fake-id")


class TestAgentJobAssignment:
    def test_find_available_agent(self, pool_with_agents):
        agent = pool_with_agents.find_available_agent(queue="default")
        assert agent is not None
        assert agent.queue == "default"

    def test_find_agent_with_tags(self, pool_with_agents):
        agent = pool_with_agents.find_available_agent(
            queue="default", required_tags=["docker"]
        )
        assert agent is not None
        assert "docker" in agent.tags

    def test_find_no_matching_agent(self, pool_with_agents):
        agent = pool_with_agents.find_available_agent(
            queue="default", required_tags=["windows"]
        )
        assert agent is None

    def test_assign_job(self, pool):
        agent = pool.register_agent("agent-1")
        assert pool.assign_job(agent.id, "job-123")
        assert agent.status == AgentStatus.BUSY
        assert agent.current_job == "job-123"

    def test_assign_job_to_busy_agent(self, pool):
        agent = pool.register_agent("agent-1")
        pool.assign_job(agent.id, "job-1")
        assert not pool.assign_job(agent.id, "job-2")

    def test_complete_job_success(self, pool):
        agent = pool.register_agent("agent-1")
        pool.assign_job(agent.id, "job-1")
        assert pool.complete_job(agent.id, success=True)
        assert agent.status == AgentStatus.IDLE
        assert agent.metrics.completed_jobs == 1

    def test_complete_job_failure(self, pool):
        agent = pool.register_agent("agent-1")
        pool.assign_job(agent.id, "job-1")
        pool.complete_job(agent.id, success=False)
        assert agent.metrics.failed_jobs == 1

    def test_busy_agent_not_available(self, pool):
        agent = pool.register_agent("agent-1", queue="default")
        pool.assign_job(agent.id, "job-1")
        assert pool.find_available_agent(queue="default") is None


class TestAgentListing:
    def test_list_all(self, pool_with_agents):
        assert len(pool_with_agents.list_agents()) == 3

    def test_list_by_queue(self, pool_with_agents):
        agents = pool_with_agents.list_agents(queue="default")
        assert len(agents) == 2

    def test_list_by_status(self, pool_with_agents):
        agents = pool_with_agents.list_agents(status=AgentStatus.IDLE)
        assert len(agents) == 3

    def test_pool_stats(self, pool_with_agents):
        stats = pool_with_agents.get_pool_stats()
        assert stats["total"] == 3
        assert stats["by_status"]["idle"] == 3
        assert "default" in stats["by_queue"]

    def test_agent_to_dict(self, pool):
        agent = pool.register_agent("agent-1", tags=["linux"])
        d = agent.to_dict()
        assert d["name"] == "agent-1"
        assert d["status"] == "idle"
        assert "linux" in d["tags"]
