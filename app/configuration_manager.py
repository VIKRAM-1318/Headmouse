"""Configuration loading, schema validation, conflict checks, and persistence."""

from __future__ import annotations

import copy
import json
import logging
from pathlib import Path
from typing import Any

from app.logging_setup import get_app_root, get_bundle_root
from app.models import ButtonMapping, GestureType, MouseActionType, OperatingMode

logger = logging.getLogger("headmouse.config")

VALID_GESTURES = {g.value for g in GestureType}
VALID_ACTIONS = {a.value for a in MouseActionType}
VALID_LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR"}


class ConfigurationError(ValueError):
    """Raised when configuration data fails validation."""


class ConfigurationManager:
    """Manages default and user HeadMouse configurations with validation."""

    def __init__(
        self,
        default_path: Path | None = None,
        user_path: Path | None = None,
    ) -> None:
        root = get_app_root()
        bundle_root = get_bundle_root()
        self.default_path = default_path or (bundle_root / "config" / "default_mappings.json")
        self.user_path = user_path or (root / "config" / "user_config.json")
        self._data: dict[str, Any] = {}
        self.load()

    @staticmethod
    def _fallback_default_config() -> dict[str, Any]:
        return {
            "schema_version": 1,
            "target_device": {
                "name_hint": "pTron BT",
                "mac_address": "41:42:0E:04:50:34",
                "model_label": "pTron Studio Classic",
            },
            "settings": {
                "debounce_ms": 60,
                "multi_tap_window_ms": 0,
                "long_press_ms": 600,
                "scroll_speed": 3,
                "horizontal_scroll_speed": 3,
                "toggle_shortcut": "Ctrl+Alt+M",
                "filter_injected_only": False,
                "suppress_media_keys_in_mouse_mode": True,
                "auto_switch_headphone_on_disconnect": True,
                "auto_reconnect": False,
                "reconnect_interval_sec": 5,
                "connection_poll_interval_sec": 2.0,
                "enable_core_audio_volume_monitor": True,
                "restore_volume_in_mouse_mode": True,
                "enable_spp_monitor": False,
                "spp_com_port": "",
                "log_level": "INFO",
                "start_minimized": False,
                "launch_on_startup": False,
            },
            "modes": {
                OperatingMode.HEADPHONE.value: {
                    "label": "Headphone Mode",
                    "description": "Normal headphone behavior.",
                    "mappings": [],
                },
                OperatingMode.MOUSE.value: {
                    "label": "Mouse Mode",
                    "description": "Mouse control mappings.",
                    "mappings": [],
                },
            },
        }

    def load(self) -> dict[str, Any]:
        """Load user config if present and valid, otherwise load defaults."""
        default_data = self._load_json_or_fallback(self.default_path)
        if self.user_path.exists():
            try:
                raw = json.loads(self.user_path.read_text(encoding="utf-8"))
                self._data = self.validate_config(raw, base_defaults=default_data)
                logger.info("Loaded user configuration from %s", self.user_path)
                return self._data
            except Exception as exc:
                logger.warning(
                    "Invalid user configuration at %s (%s); falling back to defaults.",
                    self.user_path,
                    exc,
                )
        self._data = self.validate_config(default_data, base_defaults=self._fallback_default_config())
        return self._data

    def _load_json_or_fallback(self, path: Path) -> dict[str, Any]:
        if path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except Exception as exc:
                logger.error("Failed reading %s: %s", path, exc)
        return self._fallback_default_config()

    @classmethod
    def validate_config(
        cls, raw: Any, base_defaults: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Validate and normalize a configuration dictionary."""
        if not isinstance(raw, dict):
            raise ConfigurationError("Configuration root must be a JSON object.")

        defaults = copy.deepcopy(base_defaults or cls._fallback_default_config())
        merged = copy.deepcopy(defaults)

        schema_version = raw.get("schema_version", 1)
        if not isinstance(schema_version, int) or schema_version < 1:
            raise ConfigurationError("schema_version must be a positive integer.")
        merged["schema_version"] = schema_version

        if "target_device" in raw:
            td = raw["target_device"]
            if not isinstance(td, dict):
                raise ConfigurationError("target_device must be an object.")
            for key in ("name_hint", "mac_address", "model_label"):
                if key in td and isinstance(td[key], str):
                    merged["target_device"][key] = td[key].strip()

        if "settings" in raw:
            if not isinstance(raw["settings"], dict):
                raise ConfigurationError("settings must be an object.")
            merged["settings"] = cls._validate_settings(raw["settings"], merged["settings"])

        if "modes" in raw:
            if not isinstance(raw["modes"], dict):
                raise ConfigurationError("modes must be an object.")
            for mode_key, mode_val in raw["modes"].items():
                if not isinstance(mode_val, dict):
                    raise ConfigurationError(f"Mode '{mode_key}' must be an object.")
                raw_mappings = mode_val.get("mappings", [])
                if not isinstance(raw_mappings, list):
                    raise ConfigurationError(f"Mode '{mode_key}' mappings must be a list.")
                validated_mappings = []
                for idx, item in enumerate(raw_mappings):
                    if not isinstance(item, dict):
                        raise ConfigurationError(
                            f"Mapping #{idx} in '{mode_key}' must be an object."
                        )
                    validated_mappings.append(cls._validate_mapping_dict(item).to_dict())
                merged["modes"].setdefault(mode_key, {"label": mode_key, "description": "", "mappings": []})
                if "label" in mode_val and isinstance(mode_val["label"], str):
                    merged["modes"][mode_key]["label"] = mode_val["label"]
                if "description" in mode_val and isinstance(mode_val["description"], str):
                    merged["modes"][mode_key]["description"] = mode_val["description"]
                merged["modes"][mode_key]["mappings"] = validated_mappings

        return merged

    @classmethod
    def _validate_settings(
        cls, raw_settings: dict[str, Any], base: dict[str, Any]
    ) -> dict[str, Any]:
        s = copy.deepcopy(base)
        int_bounds = {
            "debounce_ms": (0, 2000),
            "multi_tap_window_ms": (0, 1500),
            "long_press_ms": (150, 5000),
            "scroll_speed": (1, 20),
            "horizontal_scroll_speed": (1, 20),
            "reconnect_interval_sec": (1, 120),
        }
        for key, (low, high) in int_bounds.items():
            if key in raw_settings:
                val = raw_settings[key]
                if not isinstance(val, int) or isinstance(val, bool) or not (low <= val <= high):
                    raise ConfigurationError(f"{key} must be an integer between {low} and {high}.")
                s[key] = val

        if "connection_poll_interval_sec" in raw_settings:
            val = raw_settings["connection_poll_interval_sec"]
            if not isinstance(val, (int, float)) or isinstance(val, bool) or not (0.5 <= float(val) <= 30.0):
                raise ConfigurationError("connection_poll_interval_sec must be between 0.5 and 30.0.")
            s["connection_poll_interval_sec"] = float(val)

        bool_keys = (
            "filter_injected_only",
            "suppress_media_keys_in_mouse_mode",
            "auto_switch_headphone_on_disconnect",
            "auto_reconnect",
            "enable_core_audio_volume_monitor",
            "restore_volume_in_mouse_mode",
            "enable_spp_monitor",
            "start_minimized",
            "launch_on_startup",
        )
        for key in bool_keys:
            if key in raw_settings:
                if not isinstance(raw_settings[key], bool):
                    raise ConfigurationError(f"{key} must be a boolean.")
                s[key] = raw_settings[key]

        for key in ("toggle_shortcut", "spp_com_port"):
            if key in raw_settings:
                if not isinstance(raw_settings[key], str):
                    raise ConfigurationError(f"{key} must be a string.")
                s[key] = raw_settings[key].strip()

        if "log_level" in raw_settings:
            lvl = str(raw_settings["log_level"]).upper()
            if lvl not in VALID_LOG_LEVELS:
                raise ConfigurationError(f"log_level must be one of {sorted(VALID_LOG_LEVELS)}.")
            s["log_level"] = lvl

        return s

    @classmethod
    def _validate_mapping_dict(cls, item: dict[str, Any]) -> ButtonMapping:
        if not item.get("id") or not isinstance(item["id"], str):
            raise ConfigurationError("Mapping id must be a non-empty string.")
        if not item.get("event_name") or not isinstance(item["event_name"], str):
            raise ConfigurationError(f"Mapping '{item['id']}' requires event_name.")
        gesture = str(item.get("gesture", GestureType.SINGLE_PRESS.value))
        if gesture not in VALID_GESTURES:
            raise ConfigurationError(f"Invalid gesture '{gesture}' in mapping '{item['id']}'.")
        action = str(item.get("action", MouseActionType.NONE.value))
        if action not in VALID_ACTIONS:
            raise ConfigurationError(f"Invalid action '{action}' in mapping '{item['id']}'.")
        params = item.get("action_params", {})
        if not isinstance(params, dict):
            raise ConfigurationError(f"action_params in '{item['id']}' must be an object.")
        return ButtonMapping.from_dict(item)

    def save(self, path: Path | None = None) -> Path:
        """Persist current configuration safely to JSON."""
        target = path or self.user_path
        target.parent.mkdir(parents=True, exist_ok=True)
        validated = self.validate_config(self._data)
        target.write_text(json.dumps(validated, indent=2), encoding="utf-8")
        self._data = validated
        logger.info("Saved configuration to %s", target)
        return target

    def restore_defaults(self) -> dict[str, Any]:
        """Reset in-memory configuration to defaults and persist to user_config.json."""
        defaults = self._load_json_or_fallback(self.default_path)
        self._data = self.validate_config(defaults, base_defaults=self._fallback_default_config())
        self.save()
        return self._data

    @property
    def data(self) -> dict[str, Any]:
        return self._data

    @property
    def settings(self) -> dict[str, Any]:
        return self._data["settings"]

    @property
    def target_device(self) -> dict[str, str]:
        return self._data["target_device"]

    def update_settings(self, updates: dict[str, Any]) -> dict[str, Any]:
        """Validate and apply settings updates."""
        merged = copy.deepcopy(self._data["settings"])
        merged.update(updates)
        self._data["settings"] = self._validate_settings(merged, self._data["settings"])
        return self._data["settings"]

    def update_target_device(self, name_hint: str, mac_address: str = "", model_label: str = "") -> None:
        self._data["target_device"]["name_hint"] = name_hint.strip()
        if mac_address:
            self._data["target_device"]["mac_address"] = mac_address.strip()
        if model_label:
            self._data["target_device"]["model_label"] = model_label.strip()

    def get_mappings(self, mode: str | OperatingMode) -> list[ButtonMapping]:
        mode_key = mode.value if isinstance(mode, OperatingMode) else str(mode)
        mode_obj = self._data.get("modes", {}).get(mode_key, {})
        return [ButtonMapping.from_dict(m) for m in mode_obj.get("mappings", [])]

    def set_mappings(self, mode: str | OperatingMode, mappings: list[ButtonMapping]) -> None:
        mode_key = mode.value if isinstance(mode, OperatingMode) else str(mode)
        self._data.setdefault("modes", {}).setdefault(
            mode_key, {"label": mode_key, "description": "", "mappings": []}
        )
        validated = [self._validate_mapping_dict(m.to_dict()).to_dict() for m in mappings]
        self._data["modes"][mode_key]["mappings"] = validated

    def upsert_mapping(self, mode: str | OperatingMode, mapping: ButtonMapping) -> list[str]:
        """Add or update a mapping and return any conflict warnings."""
        mappings = self.get_mappings(mode)
        replaced = False
        for i, existing in enumerate(mappings):
            if existing.id == mapping.id:
                mappings[i] = mapping
                replaced = True
                break
        if not replaced:
            mappings.append(mapping)
        self.set_mappings(mode, mappings)
        return self.find_conflicts(mode)

    def remove_mapping(self, mode: str | OperatingMode, mapping_id: str) -> bool:
        mappings = self.get_mappings(mode)
        filtered = [m for m in mappings if m.id != mapping_id]
        if len(filtered) == len(mappings):
            return False
        self.set_mappings(mode, filtered)
        return True

    def find_conflicts(self, mode: str | OperatingMode) -> list[str]:
        """Detect enabled mappings sharing the same (event_name, gesture)."""
        seen: dict[tuple[str, str], ButtonMapping] = {}
        warnings: list[str] = []
        for m in self.get_mappings(mode):
            if not m.enabled:
                continue
            key = (m.event_name, m.gesture)
            if key in seen:
                warnings.append(
                    f"Conflict: '{seen[key].id}' and '{m.id}' both bind ({m.event_name}, {m.gesture})."
                )
            else:
                seen[key] = m
        return warnings
