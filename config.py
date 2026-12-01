"""
Configuration management for OpenGameBoost.
"""
import json
import ntpath
import os
import logging
from typing import Dict, Any

logger = logging.getLogger(__name__)


def normalize_process_name(name: str) -> str:
    """Tidy a program name a user typed: drop quotes and folders, add .exe if missing."""
    if not isinstance(name, str):
        return ""
    name = ntpath.basename(name.strip().strip('"').strip())
    if name and "." not in name:
        name += ".exe"
    return name


def add_protected_process(processes: list, name: str) -> bool:
    """Add a program to a protected list unless it's already there. Returns True if added."""
    name = normalize_process_name(name)
    if not name or name.lower() in {p.lower() for p in processes if isinstance(p, str)}:
        return False
    processes.append(name)
    return True


DEFAULT_CONFIG = {
    "general": {
        "start_minimized": False,
        "start_with_windows": False,
        "minimize_to_tray": True,
        "check_updates": True,
    },
    # Game Mode toggles, saved so they survive a restart.
    "game_mode": {
        "suspend_explorer": True,
        "suspend_browsers": True,
        # Off by default: a paused launcher can't start games.
        "suspend_launchers": False,
        "memory_optimization": True,
        "high_performance_power": True,
        "network_tweaks": False,
        "gpu_priority": False,
        # Launchers (by name, e.g. "Steam") that stay running even when
        # Suspend Launchers is on.
        "launchers_kept_running": [],
    },
    # Programs Game Mode never pauses or memory-trims, on top of the
    # supported games, which are always protected.
    "protection": {
        "processes": [],
    },
    "game_detector": {
        "enabled": False,
        "auto_optimize": True,
        "check_interval": 5,
    },
    "memory": {
        "enabled": True,
        "auto_optimize": True,
    },
    "network": {
        "enabled": True,
        "disable_nagle": True,
        "disable_netbios": True,
        "optimize_dns": True,
    },
    "power": {
        "enabled": True,
        "auto_switch": True,
    },
    "registry": {
        "enabled": True,
        "gpu_priority": True,
        "game_bar": True,
        "mouse_optimization": True,
    },
}


class Config:
    """Configuration manager for OpenGameBoost."""
    
    def __init__(self, config_path: str = None):
        if config_path is None:
            # Use AppData folder on Windows
            appdata = os.environ.get('APPDATA', os.path.expanduser('~'))
            config_dir = os.path.join(appdata, 'OpenGameBoost')
            os.makedirs(config_dir, exist_ok=True)
            self.config_path = os.path.join(config_dir, 'config.json')
        else:
            self.config_path = config_path
        
        self.config: Dict[str, Any] = {}
        self.load()
    
    def _deep_copy_defaults(self) -> Dict[str, Any]:
        """Create a deep copy of DEFAULT_CONFIG to prevent mutation."""
        return json.loads(json.dumps(DEFAULT_CONFIG))
    
    def load(self) -> bool:
        """Load configuration from file."""
        try:
            if os.path.exists(self.config_path):
                with open(self.config_path, 'r') as f:
                    self.config = json.load(f)
                # Merge with defaults to ensure all keys exist
                self._merge_defaults()
                if self._migrate():
                    self.save()
                logger.info(f"Configuration loaded from {self.config_path}")
                return True
            else:
                self.config = self._deep_copy_defaults()
                self.save()
                logger.info("Created default configuration")
                return True
        except Exception as e:
            logger.error(f"Error loading configuration: {e}")
            self.config = self._deep_copy_defaults()
            return False
    
    def save(self) -> bool:
        """Save configuration to file."""
        try:
            with open(self.config_path, 'w') as f:
                json.dump(self.config, f, indent=2)
            logger.info(f"Configuration saved to {self.config_path}")
            return True
        except Exception as e:
            logger.error(f"Error saving configuration: {e}")
            return False
    
    def _merge_defaults(self):
        """Merge loaded config with defaults to ensure all keys exist."""
        def merge_dict(base: dict, override: dict) -> dict:
            result = base.copy()
            for key, value in override.items():
                if key in result and isinstance(result[key], dict) and isinstance(value, dict):
                    result[key] = merge_dict(result[key], value)
                else:
                    result[key] = value
            return result
        
        self.config = merge_dict(self._deep_copy_defaults(), self.config)

    def _migrate(self) -> bool:
        """Upgrade settings saved by older versions. Returns True if anything changed."""
        changed = False

        protection = self.config.get("protection")
        if not isinstance(protection, dict):
            protection = {}
            self.config["protection"] = protection
            changed = True
        if not isinstance(protection.get("processes"), list):
            protection["processes"] = []
            changed = True

        # memory.exclude_processes was never read by the app; its entries now
        # live in the protected list, which covers suspension too.
        memory = self.config.get("memory")
        if isinstance(memory, dict) and "exclude_processes" in memory:
            legacy = memory.pop("exclude_processes")
            for name in legacy if isinstance(legacy, list) else []:
                add_protected_process(protection["processes"], name)
            changed = True

        return changed

    def get(self, section: str, key: str = None, default: Any = None) -> Any:
        """Get a configuration value."""
        try:
            if key is None:
                return self.config.get(section, default)
            return self.config.get(section, {}).get(key, default)
        except Exception:
            return default
    
    def set(self, section: str, key: str, value: Any):
        """Set a configuration value."""
        if section not in self.config:
            self.config[section] = {}
        self.config[section][key] = value
    
    def reset_to_defaults(self):
        """Reset all configuration to defaults."""
        self.config = self._deep_copy_defaults()
        self.save()
