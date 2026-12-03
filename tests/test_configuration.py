"""Automated tests for ConfigurationManager loading, saving, validation, and conflicts."""

from __future__ import annotations

import json
from pathlib import Path
import pytest

from app.configuration_manager import ConfigurationError, ConfigurationManager
from app.models import ButtonMapping, OperatingMode


def test_load_defaults_save_and_reload(tmp_path: Path) -> None:
    user_cfg = tmp_path / "user_config.json"
    cm = ConfigurationManager(
        default_path=Path("config/default_mappings.json"),
        user_path=user_cfg,
    )
    assert cm.target_device["name_hint"] == "pTron BT"
    assert cm.settings["debounce_ms"] == 60
    assert len(cm.get_mappings(OperatingMode.MOUSE)) >= 4

    cm.update_settings({"scroll_speed": 7, "debounce_ms": 90})
    saved_path = cm.save()
    assert saved_path.exists()

    cm2 = ConfigurationManager(
        default_path=Path("config/default_mappings.json"),
        user_path=user_cfg,
    )
    assert cm2.settings["scroll_speed"] == 7
    assert cm2.settings["debounce_ms"] == 90


def test_invalid_config_raises_validation_error() -> None:
    with pytest.raises(ConfigurationError):
        ConfigurationManager.validate_config("not-a-dict")

    with pytest.raises(ConfigurationError):
        ConfigurationManager.validate_config({"settings": {"scroll_speed": 999}})

    with pytest.raises(ConfigurationError):
        ConfigurationManager.validate_config(
            {
                "modes": {
                    "mouse_mode": {
                        "mappings": [
                            {
                                "id": "bad1",
                                "event_name": "VK_MEDIA_PLAY_PAUSE",
                                "gesture": "invalid_gesture",
                                "action": "left_click",
                            }
                        ]
                    }
                }
            }
        )


def test_corrupt_user_json_falls_back_to_defaults(tmp_path: Path) -> None:
    user_cfg = tmp_path / "user_config.json"
    user_cfg.write_text("{corrupt json", encoding="utf-8")
    cm = ConfigurationManager(
        default_path=Path("config/default_mappings.json"),
        user_path=user_cfg,
    )
    assert cm.settings["scroll_speed"] == 3


def test_conflict_detection_and_restore_defaults(tmp_path: Path) -> None:
    user_cfg = tmp_path / "user_config.json"
    cm = ConfigurationManager(
        default_path=Path("config/default_mappings.json"),
        user_path=user_cfg,
    )
    dup = ButtonMapping(
        id="dup_play",
        physical_control="Duplicate",
        event_name="VK_MEDIA_PLAY_PAUSE",
        gesture="single_press",
        action="right_click",
        enabled=True,
    )
    conflicts = cm.upsert_mapping(OperatingMode.MOUSE, dup)
    assert len(conflicts) == 1
    assert "VK_MEDIA_PLAY_PAUSE" in conflicts[0]

    cm.restore_defaults()
    assert cm.find_conflicts(OperatingMode.MOUSE) == []
