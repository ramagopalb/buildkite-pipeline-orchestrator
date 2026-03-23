"""Tests for plugin registry and management."""

import pytest
from orchestrator.plugins import (
    PluginRegistry, Plugin, PluginType, PluginStatus,
)


@pytest.fixture
def registry():
    return PluginRegistry()


@pytest.fixture
def registry_with_plugins(registry):
    registry.register(
        name="docker-compose",
        plugin_type=PluginType.BASH,
        version="1.0.0",
        description="Run docker-compose in pipeline steps",
        repository="https://github.com/buildkite-plugins/docker-compose",
        hooks=["pre-command", "command", "post-command"],
        required_env=["DOCKER_HOST"],
    )
    registry.register(
        name="cache",
        plugin_type=PluginType.BASH,
        version="2.1.0",
        description="Cache build dependencies between runs",
        hooks=["pre-command", "post-command"],
    )
    registry.register(
        name="test-collector",
        plugin_type=PluginType.GO,
        version="1.3.0",
        description="Collect and report test results",
        hooks=["post-command"],
    )
    return registry


class TestPluginRegistration:
    def test_register_plugin(self, registry):
        plugin = registry.register(
            name="docker",
            plugin_type=PluginType.BASH,
            version="1.0.0",
            description="Docker plugin",
        )
        assert plugin.name == "docker"
        assert plugin.plugin_type == PluginType.BASH
        assert plugin.full_name == "docker@1.0.0"

    def test_register_with_hooks(self, registry):
        plugin = registry.register(
            name="docker",
            plugin_type=PluginType.BASH,
            version="1.0.0",
            description="Docker plugin",
            hooks=["pre-command", "command"],
        )
        assert len(plugin.hooks) == 2

    def test_register_with_env(self, registry):
        plugin = registry.register(
            name="aws",
            plugin_type=PluginType.BASH,
            version="1.0.0",
            description="AWS plugin",
            required_env=["AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"],
        )
        assert len(plugin.required_env) == 2


class TestPluginValidation:
    def test_valid_plugin(self, registry):
        plugin = registry.register(
            name="docker",
            plugin_type=PluginType.BASH,
            version="1.0.0",
            description="Docker plugin",
            hooks=["pre-command"],
        )
        errors = registry.validate_plugin(plugin)
        assert errors == []

    def test_missing_name(self, registry):
        plugin = Plugin(name="", plugin_type=PluginType.BASH,
                        version="1.0.0", description="test")
        errors = registry.validate_plugin(plugin)
        assert any("name" in e.lower() for e in errors)

    def test_missing_version(self, registry):
        plugin = Plugin(name="test", plugin_type=PluginType.BASH,
                        version="", description="test")
        errors = registry.validate_plugin(plugin)
        assert any("version" in e.lower() for e in errors)

    def test_invalid_hook(self, registry):
        plugin = registry.register(
            name="test",
            plugin_type=PluginType.BASH,
            version="1.0.0",
            description="test",
            hooks=["invalid-hook"],
        )
        errors = registry.validate_plugin(plugin)
        assert any("Invalid hook" in e for e in errors)

    def test_invalid_version_format(self, registry):
        plugin = Plugin(name="test", plugin_type=PluginType.BASH,
                        version="abc", description="test")
        errors = registry.validate_plugin(plugin)
        assert any("version" in e.lower() for e in errors)


class TestPluginLookup:
    def test_get_by_name_and_version(self, registry_with_plugins):
        plugin = registry_with_plugins.get_plugin("docker-compose", "1.0.0")
        assert plugin is not None
        assert plugin.name == "docker-compose"

    def test_get_latest_version(self, registry_with_plugins):
        plugin = registry_with_plugins.get_plugin("cache")
        assert plugin is not None
        assert plugin.name == "cache"

    def test_get_nonexistent(self, registry_with_plugins):
        plugin = registry_with_plugins.get_plugin("nonexistent")
        assert plugin is None

    def test_list_all_plugins(self, registry_with_plugins):
        plugins = registry_with_plugins.list_plugins()
        assert len(plugins) == 3

    def test_list_by_type(self, registry_with_plugins):
        bash_plugins = registry_with_plugins.list_plugins(plugin_type=PluginType.BASH)
        assert len(bash_plugins) == 2

    def test_list_by_status(self, registry_with_plugins):
        active = registry_with_plugins.list_plugins(status=PluginStatus.ACTIVE)
        assert len(active) == 3


class TestPluginLifecycle:
    def test_deprecate_plugin(self, registry_with_plugins):
        assert registry_with_plugins.deprecate_plugin("cache", "2.1.0")
        plugin = registry_with_plugins.get_plugin("cache", "2.1.0")
        assert plugin.status == PluginStatus.DEPRECATED

    def test_disable_plugin(self, registry_with_plugins):
        assert registry_with_plugins.disable_plugin("cache", "2.1.0")
        plugin = registry_with_plugins.get_plugin("cache", "2.1.0")
        assert plugin.status == PluginStatus.DISABLED

    def test_deprecate_nonexistent(self, registry_with_plugins):
        assert not registry_with_plugins.deprecate_plugin("fake", "1.0.0")


class TestPluginEnvironment:
    def test_env_check_pass(self, registry_with_plugins):
        plugin = registry_with_plugins.get_plugin("docker-compose", "1.0.0")
        missing = registry_with_plugins.check_env_requirements(
            plugin, {"DOCKER_HOST": "unix:///var/run/docker.sock"}
        )
        assert missing == []

    def test_env_check_fail(self, registry_with_plugins):
        plugin = registry_with_plugins.get_plugin("docker-compose", "1.0.0")
        missing = registry_with_plugins.check_env_requirements(plugin, {})
        assert "DOCKER_HOST" in missing


class TestPluginResolution:
    def test_resolve_all_found(self, registry_with_plugins):
        refs = [
            {"name": "docker-compose", "version": "1.0.0"},
            {"name": "cache", "version": "2.1.0"},
        ]
        result = registry_with_plugins.resolve_plugins(refs)
        assert result["all_resolved"] is True
        assert len(result["resolved"]) == 2

    def test_resolve_with_missing(self, registry_with_plugins):
        refs = [
            {"name": "docker-compose", "version": "1.0.0"},
            {"name": "nonexistent", "version": "1.0.0"},
        ]
        result = registry_with_plugins.resolve_plugins(refs)
        assert result["all_resolved"] is False
        assert len(result["unresolved"]) == 1

    def test_resolve_deprecated_warning(self, registry_with_plugins):
        registry_with_plugins.deprecate_plugin("cache", "2.1.0")
        refs = [{"name": "cache", "version": "2.1.0"}]
        result = registry_with_plugins.resolve_plugins(refs)
        assert result["all_resolved"] is True
        assert "warning" in result["resolved"][0]

    def test_resolve_disabled_fails(self, registry_with_plugins):
        registry_with_plugins.disable_plugin("cache", "2.1.0")
        refs = [{"name": "cache", "version": "2.1.0"}]
        result = registry_with_plugins.resolve_plugins(refs)
        assert result["all_resolved"] is False

    def test_plugin_to_dict(self, registry_with_plugins):
        plugin = registry_with_plugins.get_plugin("docker-compose", "1.0.0")
        d = plugin.to_dict()
        assert d["name"] == "docker-compose"
        assert d["type"] == "bash"
        assert "hooks" in d
