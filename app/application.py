"""Central application controller coordinating Bluetooth, input, modes, mouse, and diagnostics."""

from __future__ import annotations

import atexit
import logging
from pathlib import Path
import threading
from typing import Callable

from app.configuration_manager import ConfigurationManager
from app.logging_setup import configure_logging, get_app_root
from app.mode_manager import ModeManager
from app.models import (
    BluetoothDeviceInfo,
    ButtonMapping,
    ConnectionState,
    DiagnosticLogEntry,
    DiagnosticReport,
    GestureType,
    InterpretedEvent,
    MouseActionType,
    OperatingMode,
    RawButtonEvent,
)
from bluetooth.connection_monitor import ConnectionMonitor
from bluetooth.device_manager import BluetoothDeviceManager
from diagnostics.device_inspector import DeviceInspector
from diagnostics.diagnostic_report import export_report_files
from diagnostics.event_monitor import DiagnosticEventMonitor
from input.button_detector import ButtonDetector
from input.event_interpreter import EventInterpreter
from input.input_mapper import InputMapper
from mouse.mouse_actions import MouseActionSpec
from mouse.mouse_controller import MouseBackend, MouseController

logger = logging.getLogger("headmouse.controller")


class HeadMouseController:
    """Orchestrates all HeadMouse subsystems with strict UI/hardware separation."""

    def __init__(
        self,
        config_manager: ConfigurationManager | None = None,
        mouse_backend: MouseBackend | None = None,
        enable_system_hooks: bool = True,
    ) -> None:
        self.config = config_manager or ConfigurationManager()
        self.log_file = configure_logging(self.config.settings.get("log_level", "INFO"))

        td = self.config.target_device
        self.bt_manager = BluetoothDeviceManager(
            name_hint=td.get("name_hint", "pTron BT"),
            mac_address=td.get("mac_address", ""),
        )
        self.conn_monitor = ConnectionMonitor(
            self.bt_manager,
            poll_interval_sec=self.config.settings.get("connection_poll_interval_sec", 2.0),
            auto_reconnect=self.config.settings.get("auto_reconnect", False),
            reconnect_interval_sec=self.config.settings.get("reconnect_interval_sec", 5),
        )
        self.inspector = DeviceInspector(device_manager=self.bt_manager)
        self.event_monitor = DiagnosticEventMonitor()
        self.mode_manager = ModeManager(OperatingMode.HEADPHONE.value)

        self.mouse_controller = MouseController(
            backend=mouse_backend,
            scroll_speed=self.config.settings.get("scroll_speed", 3),
            horizontal_scroll_speed=self.config.settings.get("horizontal_scroll_speed", 3),
        )
        self.input_mapper = InputMapper()
        self.interpreter = EventInterpreter(
            debounce_ms=self.config.settings.get("debounce_ms", 60),
            multi_tap_window_ms=self.config.settings.get("multi_tap_window_ms", 0),
            long_press_ms=self.config.settings.get("long_press_ms", 600),
        )
        self.detector = ButtonDetector()
        self._enable_system_hooks = enable_system_hooks
        self._started = False
        self._shutdown_lock = threading.Lock()
        self._was_mouse_before_disconnect = False

        # External UI callbacks
        self.on_connection_changed: Callable[[ConnectionState, BluetoothDeviceInfo | None, str], None] | None = None
        self.on_mode_changed: Callable[[str, str], None] | None = None
        self.on_diagnostic_entry: Callable[[DiagnosticLogEntry], None] | None = None
        self.on_status_message: Callable[[str], None] | None = None

        self._wire_components()
        self._reload_mappings_into_engine()
        atexit.register(self.shutdown)

    def _wire_components(self) -> None:
        self.mode_manager.add_before_exit_callback(self._on_before_mode_exit)
        self.mode_manager.add_mode_changed_listener(self._on_mode_switched)

        self.conn_monitor.on_state_changed = self._handle_bt_state_changed
        self.conn_monitor.on_unexpected_disconnect = self._handle_unexpected_disconnect
        self.conn_monitor.on_error = lambda msg: self.event_monitor.record_system_event(
            "BT_MONITOR_ERROR", "BluetoothMonitor", "Error", error_info=msg
        )

        self.detector.on_raw_event = self._handle_raw_event
        self.detector.on_hotkey = self.toggle_mode
        self.detector.suppress_predicate = self._should_suppress_raw_event

        self.interpreter.on_interpreted = self._handle_interpreted_event
        self.interpreter.has_long_press_mapping = lambda ev_name: self.input_mapper.has_gesture(
            self.mode_manager.current_mode, ev_name, GestureType.LONG_PRESS
        )
        self.interpreter.has_hold_release_mapping = lambda ev_name: (
            self.input_mapper.has_gesture(
                self.mode_manager.current_mode, ev_name, GestureType.PRESS_AND_HOLD
            )
            or self.input_mapper.has_gesture(
                self.mode_manager.current_mode, ev_name, GestureType.RELEASE
            )
        )

        self.event_monitor.add_listener(self._forward_diagnostic_entry)

    def _reload_mappings_into_engine(self) -> None:
        for mode in self.mode_manager.list_modes():
            self.input_mapper.load_mappings(
                mode.mode_id, self.config.get_mappings(mode.mode_id)
            )

    def start(self) -> None:
        """Start background Bluetooth monitoring and Windows input hooks."""
        if self._started:
            return
        self._started = True
        self.apply_settings_to_runtime()

        if self._enable_system_hooks:
            hook_ok = self.detector.start()
            if not hook_ok and self.detector.hook_error:
                self.event_monitor.record_system_event(
                    "HOOK_INIT",
                    "WH_KEYBOARD_LL",
                    "Error",
                    error_info=self.detector.hook_error,
                )
        self.conn_monitor.start()
        self.event_monitor.record_system_event(
            "APP_STARTED",
            "HeadMouse",
            "Ready",
            details=f"Initial mode={self.mode_manager.current_mode}",
        )

    def shutdown(self) -> None:
        """Safely release held mouse buttons, stop hooks, and stop monitor threads."""
        with self._shutdown_lock:
            if not self._started:
                self.mouse_controller.release_all_buttons()
                return
            self._started = False
            logger.info("Shutting down HeadMouseController...")
            self.mouse_controller.release_all_buttons()
            self.interpreter.reset()
            self.detector.stop()
            self.conn_monitor.stop()

    def apply_settings_to_runtime(self) -> None:
        s = self.config.settings
        configure_logging(s.get("log_level", "INFO"))
        self.mouse_controller.configure(
            scroll_speed=s.get("scroll_speed", 3),
            horizontal_scroll_speed=s.get("horizontal_scroll_speed", 3),
        )
        self.interpreter.configure(
            debounce_ms=s.get("debounce_ms", 60),
            multi_tap_window_ms=s.get("multi_tap_window_ms", 0),
            long_press_ms=s.get("long_press_ms", 600),
        )
        self.conn_monitor.configure(
            poll_interval_sec=s.get("connection_poll_interval_sec", 2.0),
            auto_reconnect=s.get("auto_reconnect", False),
            reconnect_interval_sec=s.get("reconnect_interval_sec", 5),
        )
        td = self.config.target_device
        self.bt_manager.set_target(
            name_hint=td.get("name_hint", "pTron BT"),
            mac_address=td.get("mac_address", ""),
        )
        spp_port = s.get("spp_com_port", "") or (
            self.bt_manager.target_device.spp_com_port
            if self.bt_manager.target_device
            else ""
        )
        self.detector.configure(
            hotkey=s.get("toggle_shortcut", "Ctrl+Alt+M"),
            filter_injected_only=s.get("filter_injected_only", False),
            enable_audio_monitor=s.get("enable_core_audio_volume_monitor", True),
            enable_spp_monitor=s.get("enable_spp_monitor", False),
            spp_com_port=spp_port,
        )
        self.detector.set_mouse_mode_audio_guard(
            self.mode_manager.is_mouse_mode,
            s.get("restore_volume_in_mouse_mode", True),
        )

    def _on_before_mode_exit(self, old_mode: str) -> None:
        released = self.mouse_controller.release_all_buttons()
        self.interpreter.reset()
        if released:
            self.event_monitor.record_system_event(
                "SAFETY_RELEASE",
                "MouseController",
                "Released",
                details=f"Released {released} on leaving {old_mode}",
            )

    def _on_mode_switched(self, old_mode: str, new_mode: str) -> None:
        is_mouse = new_mode == OperatingMode.MOUSE.value
        self.detector.set_mouse_mode_audio_guard(
            is_mouse,
            self.config.settings.get("restore_volume_in_mouse_mode", True),
        )
        self.event_monitor.record_system_event(
            "MODE_SWITCH",
            "ModeManager",
            new_mode,
            details=f"{old_mode} -> {new_mode}",
        )
        if self.on_mode_changed:
            self.on_mode_changed(old_mode, new_mode)

    def set_mode(self, mode: str | OperatingMode) -> tuple[bool, str]:
        return self.mode_manager.set_mode(mode)

    def toggle_mode(self) -> tuple[bool, str]:
        return self.mode_manager.toggle_mode()

    def _should_suppress_raw_event(self, raw: RawButtonEvent) -> bool:
        if not self.mode_manager.is_mouse_mode:
            return False
        if not self.config.settings.get("suppress_media_keys_in_mouse_mode", True):
            return False
        return self.input_mapper.should_suppress_key(
            OperatingMode.MOUSE.value, raw.event_name
        )

    def _handle_raw_event(self, raw: RawButtonEvent) -> None:
        mode = self.mode_manager.current_mode
        if mode == OperatingMode.HEADPHONE.value:
            self.event_monitor.record_raw_event(raw, "Pass-through (Headphone Mode)")
            return

        # In Mouse Mode, interpret and dispatch mapped mouse actions
        suppressed = self._should_suppress_raw_event(raw)
        label = "Intercepted (Mouse Mode)" if suppressed else "Observed (Mouse Mode)"
        self.event_monitor.record_raw_event(raw, label)
        self.interpreter.process(raw)

    def _handle_interpreted_event(self, ev: InterpretedEvent) -> None:
        if not self.mode_manager.is_mouse_mode:
            return
        spec = self.input_mapper.resolve(OperatingMode.MOUSE.value, ev)
        if spec is None or spec.action == MouseActionType.NONE:
            return
        ok, desc = self.mouse_controller.execute(spec)
        self.event_monitor.record_system_event(
            event_name=f"{ev.event_name} ({ev.gesture.value})",
            source="MouseController",
            detection_result=f"Executed: {desc}" if ok else f"Failed: {desc}",
            details=f"via {ev.source}",
            error_info="" if ok else desc,
        )

    def _handle_bt_state_changed(
        self, state: ConnectionState, dev: BluetoothDeviceInfo | None, msg: str
    ) -> None:
        self.event_monitor.record_system_event(
            "BT_STATE",
            "BluetoothManager",
            state.value,
            details=msg,
        )
        if state == ConnectionState.CONNECTED and self._was_mouse_before_disconnect:
            self._was_mouse_before_disconnect = False
        if self.on_connection_changed:
            self.on_connection_changed(state, dev, msg)

    def _handle_unexpected_disconnect(
        self, dev: BluetoothDeviceInfo | None, msg: str
    ) -> None:
        released = self.mouse_controller.release_all_buttons()
        self.interpreter.reset()
        self.event_monitor.record_system_event(
            "BT_DISCONNECT",
            "ConnectionMonitor",
            "Disconnected",
            details=f"{msg} | released={released}",
        )
        if (
            self.mode_manager.is_mouse_mode
            and self.config.settings.get("auto_switch_headphone_on_disconnect", True)
        ):
            self._was_mouse_before_disconnect = True
            self.mode_manager.set_mode(OperatingMode.HEADPHONE.value)

    def _forward_diagnostic_entry(self, entry: DiagnosticLogEntry) -> None:
        if self.on_diagnostic_entry:
            self.on_diagnostic_entry(entry)

    # ---- Mapping & Test Helpers ----

    def save_mappings(self, mode: str, mappings: list[ButtonMapping]) -> list[str]:
        self.config.set_mappings(mode, mappings)
        conflicts = self.config.find_conflicts(mode)
        self.config.save()
        self._reload_mappings_into_engine()
        return conflicts

    def restore_default_mappings(self) -> None:
        self.config.restore_defaults()
        self.apply_settings_to_runtime()
        self._reload_mappings_into_engine()

    def test_mapping_action(self, mapping: ButtonMapping) -> tuple[bool, str]:
        """Safely test a mapping's configured MouseActionSpec."""
        try:
            spec = MouseActionSpec(
                action=MouseActionType(mapping.action),
                params=dict(mapping.action_params),
            )
            ok, desc = self.mouse_controller.execute(spec)
            self.event_monitor.record_system_event(
                f"TEST_{mapping.event_name}",
                "MappingTester",
                "Success" if ok else "Failed",
                details=desc,
            )
            return ok, desc
        except Exception as exc:
            return False, str(exc)

    def run_diagnostic_inspection(self) -> DiagnosticReport:
        td = self.config.target_device
        return self.inspector.inspect(
            target_name_hint=td.get("name_hint", "pTron BT"),
            target_mac=td.get("mac_address", ""),
            observed_events=self.event_monitor.get_entries(),
        )

    def export_diagnostic_report(self, output_dir: Path | None = None) -> tuple[Path, Path]:
        report = self.run_diagnostic_inspection()
        target_dir = output_dir or (get_app_root() / "logs")
        return export_report_files(
            report,
            target_dir,
            probe_results=self.event_monitor.get_probe_results(),
        )
