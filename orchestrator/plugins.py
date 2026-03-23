"""
Plugin registry and management for CI/CD pipelines.

Manages pipeline plugins (Bash-based and Go-based), handles
registration, validation, and version tracking - reflecting
Buildkite's open-source plugin ecosystem.
"""

from enum import Enum
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field


class PluginType(Enum):
    BASH = "bash"
    GO = "go"
    PYTHON = "python"
    DOCKER = "docker"


class PluginStatus(Enum):
    ACTIVE = "active"
    DEPRECATED = "deprecated"
    DISABLED = "disabled"


@dataclass
class Plugin:
    """Represents a CI/CD pipeline plugin."""
    name: str
    plugin_type: PluginType
    version: str
    description: str
    repository: str = ""
    hooks: List[str] = field(default_factory=list)
    configuration: Dict[str, Any] = field(default_factory=dict)
    status: PluginStatus = PluginStatus.ACTIVE
    required_env: List[str] = field(default_factory=list)

    @property
    def full_name(self) -> str:
        return f"{self.name}@{self.version}"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "type": self.plugin_type.value,
            "version": self.version,
            "description": self.description,
            "repository": self.repository,
            "hooks": self.hooks,
            "status": self.status.value,
            "required_env": self.required_env,
        }


class PluginRegistry:
    """Registry for managing CI/CD pipeline plugins."""

    # Valid hook points in the pipeline lifecycle
    VALID_HOOKS = [
        "pre-checkout",
        "checkout",
        "post-checkout",
        "pre-command",
        "command",
        "post-command",
        "pre-artifact",
        "post-artifact",
        "pre-exit",
    ]

    def __init__(self):
        self.plugins: Dict[str, Plugin] = {}

    def register(self, name: str, plugin_type: PluginType, version: str,
                 description: str, repository: str = "",
                 hooks: Optional[List[str]] = None,
                 configuration: Optional[Dict[str, Any]] = None,
                 required_env: Optional[List[str]] = None) -> Plugin:
        """Register a new plugin."""
        plugin = Plugin(
            name=name,
            plugin_type=plugin_type,
            version=version,
            description=description,
            repository=repository,
            hooks=hooks or [],
            configuration=configuration or {},
            required_env=required_env or [],
        )
        self.plugins[plugin.full_name] = plugin
        return plugin

    def validate_plugin(self, plugin: Plugin) -> List[str]:
        """Validate a plugin configuration and return errors."""
        errors = []

        if not plugin.name:
            errors.append("Plugin name is required")

        if not plugin.version:
            errors.append("Plugin version is required")

        if not plugin.description:
            errors.append("Plugin description is required")

        # Validate hooks
        for hook in plugin.hooks:
            if hook not in self.VALID_HOOKS:
                errors.append(f"Invalid hook '{hook}'. Valid hooks: {', '.join(self.VALID_HOOKS)}")

        # Validate version format (simple semver check)
        parts = plugin.version.split(".")
        if len(parts) < 2:
            errors.append(f"Invalid version format: {plugin.version} (expected semver like 1.0.0)")
        else:
            for part in parts:
                if not part.isdigit():
                    errors.append(f"Invalid version format: {plugin.version} (non-numeric segment)")
                    break

        return errors

    def get_plugin(self, name: str, version: Optional[str] = None) -> Optional[Plugin]:
        """Get a plugin by name, optionally filtered by version."""
        if version:
            return self.plugins.get(f"{name}@{version}")

        # Return latest version
        matching = [p for p in self.plugins.values() if p.name == name]
        if not matching:
            return None
        return max(matching, key=lambda p: p.version)

    def list_plugins(self, plugin_type: Optional[PluginType] = None,
                     status: Optional[PluginStatus] = None) -> List[Plugin]:
        """List plugins with optional filtering."""
        plugins = list(self.plugins.values())
        if plugin_type:
            plugins = [p for p in plugins if p.plugin_type == plugin_type]
        if status:
            plugins = [p for p in plugins if p.status == status]
        return plugins

    def deprecate_plugin(self, name: str, version: str) -> bool:
        """Mark a plugin version as deprecated."""
        key = f"{name}@{version}"
        if key in self.plugins:
            self.plugins[key].status = PluginStatus.DEPRECATED
            return True
        return False

    def disable_plugin(self, name: str, version: str) -> bool:
        """Disable a plugin version."""
        key = f"{name}@{version}"
        if key in self.plugins:
            self.plugins[key].status = PluginStatus.DISABLED
            return True
        return False

    def check_env_requirements(self, plugin: Plugin,
                               available_env: Dict[str, str]) -> List[str]:
        """Check if required environment variables are available."""
        missing = []
        for env_var in plugin.required_env:
            if env_var not in available_env:
                missing.append(env_var)
        return missing

    def resolve_plugins(self, plugin_refs: List[Dict[str, str]]) -> Dict[str, Any]:
        """Resolve a list of plugin references and return status."""
        resolved = []
        unresolved = []

        for ref in plugin_refs:
            name = ref.get("name", "")
            version = ref.get("version")
            plugin = self.get_plugin(name, version)

            if plugin:
                if plugin.status == PluginStatus.ACTIVE:
                    resolved.append(plugin.to_dict())
                elif plugin.status == PluginStatus.DEPRECATED:
                    resolved.append({**plugin.to_dict(), "warning": "Plugin is deprecated"})
                else:
                    unresolved.append({
                        "name": name,
                        "version": version,
                        "reason": "Plugin is disabled",
                    })
            else:
                unresolved.append({
                    "name": name,
                    "version": version,
                    "reason": "Plugin not found in registry",
                })

        return {
            "resolved": resolved,
            "unresolved": unresolved,
            "all_resolved": len(unresolved) == 0,
        }
