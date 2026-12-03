"""Formatting and export utilities for HeadMouse hardware diagnostic reports."""

from __future__ import annotations

import json
from pathlib import Path

from app.models import DiagnosticReport
from diagnostics.event_monitor import PhysicalButtonProbeResult


def render_markdown_report(
    report: DiagnosticReport,
    probe_results: list[PhysicalButtonProbeResult] | None = None,
) -> str:
    """Render a DiagnosticReport into structured Markdown documentation."""
    lines: list[str] = [
        "# HeadMouse Hardware Capability & Diagnostic Report",
        "",
        f"- **Generated:** {report.generated_at}",
        f"- **Operating System:** {report.os_version}",
        f"- **Python Version:** {report.python_version}",
        "",
        "## 1. Local Bluetooth Radio",
        "",
    ]

    if report.radio:
        lines.extend(
            [
                f"- **Adapter:** {report.radio.name}",
                f"- **Radio Address:** `{report.radio.address or 'Unknown'}`",
                f"- **Available:** {report.radio.is_available}",
            ]
        )
    else:
        lines.append("- **Adapter:** Unavailable / Restricted")

    lines.extend(["", "## 2. Target Headphone Identification", ""])
    dev = report.target_device
    if dev:
        vid_hex = f"0x{dev.vendor_id:04X}" if dev.vendor_id is not None else "Unknown"
        pid_hex = f"0x{dev.product_id:04X}" if dev.product_id is not None else "Unknown"
        lines.extend(
            [
                f"- **Device Name:** `{dev.name}`",
                f"- **Bluetooth MAC:** `{dev.address}`",
                f"- **Connected:** {dev.connected}",
                f"- **Authenticated / Paired:** {dev.authenticated}",
                f"- **Class of Device (COD):** `0x{dev.class_of_device:06X}`",
                f"- **Vendor ID / Product ID:** `{vid_hex}` / `{pid_hex}`",
                f"- **Bluetooth Spec (LMP):** {dev.bluetooth_spec_version or 'Unknown'} (LMP={dev.lmp_version})",
                f"- **SPP COM Port:** `{dev.spp_com_port or 'None'}`",
                f"- **PnP Instance ID:** `{dev.pnp_instance_id or 'Unknown'}`",
            ]
        )
    else:
        lines.append("- No target headphone matched.")

    lines.extend(["", "## 3. Detected Bluetooth Services (SDP)", ""])
    if dev and dev.services:
        lines.append("| UUID | Service Name | Protocol | RFCOMM Ch | Profile Version |")
        lines.append("|---|---|---|---|---|")
        for s in dev.services:
            ch = str(s.rfcomm_channel) if s.rfcomm_channel is not None else "-"
            lines.append(
                f"| `0x{s.short_uuid}` | {s.name} | {s.protocol or '-'} | {ch} | {s.profile_version or '-'} |"
            )
    else:
        lines.append("No cached SDP services detected.")

    lines.extend(["", "## 4. Audio Endpoints & Input Interfaces", ""])
    lines.append(f"- **Matching Bluetooth HID / Raw Input Device:** `{report.hid_matches_target_device}`")
    lines.append(f"- **Motion Sensor / Accelerometer Available:** `{report.motion_sensor_available}`")
    lines.append(
        f"- **Firmware-Level Mode Switching Supported:** `{report.firmware_mode_switching_supported}`"
    )
    lines.append("")
    if report.audio_endpoints:
        lines.append("### Audio Endpoints")
        lines.append("")
        lines.append("| Direction | Friendly Name | Description | State |")
        lines.append("|---|---|---|---|")
        for ep in report.audio_endpoints:
            lines.append(
                f"| {ep.direction} | {ep.friendly_name} | {ep.device_desc} | {ep.state_label} |"
            )
        lines.append("")

    if report.raw_input_devices:
        lines.append("### Windows Raw Input Devices")
        lines.append("")
        lines.append("| Type | VID | PID | UsagePage | Usage | Path |")
        lines.append("|---|---|---|---|---|---|")
        for ri in report.raw_input_devices:
            lines.append(
                f"| {ri.type_label} | 0x{ri.vendor_id:04X} | 0x{ri.product_id:04X} | 0x{ri.usage_page:04X} | 0x{ri.usage:04X} | `{ri.path}` |"
            )
        lines.append("")

    if probe_results:
        lines.extend(["## 5. Physical Button Diagnostic Matrix", ""])
        lines.append("| Physical Control | Observed Events | Source | Status | Notes |")
        lines.append("|---|---|---|---|---|")
        for p in probe_results:
            ev = ", ".join(p.observed_events) if p.observed_events else "None observed"
            src = ", ".join(p.sources) if p.sources else "-"
            lines.append(
                f"| {p.control_label} | {ev} | {src} | {p.status} | {p.notes or '-'} |"
            )
        lines.append("")

    lines.extend(["## 6. Unsupported Capabilities & Hardware Limitations", ""])
    for item in report.unsupported_capabilities:
        lines.append(f"- **Unsupported:** {item}")
    for item in report.hardware_limitations:
        lines.append(f"- **Limitation:** {item}")

    lines.extend(["", "## 7. Verified Implementation Options", ""])
    for opt in report.implementation_options:
        lines.append(f"- {opt}")

    if report.diagnostic_notes:
        lines.extend(["", "## 8. Diagnostic Notes", ""])
        for note in report.diagnostic_notes:
            lines.append(f"- {note}")

    return "\n".join(lines) + "\n"


def export_report_files(
    report: DiagnosticReport,
    output_dir: Path,
    probe_results: list[PhysicalButtonProbeResult] | None = None,
) -> tuple[Path, Path]:
    """Export both JSON and Markdown diagnostic reports."""
    output_dir.mkdir(parents=True, exist_ok=True)
    md_path = output_dir / "diagnostic_report.md"
    json_path = output_dir / "diagnostic_report.json"

    md_path.write_text(render_markdown_report(report, probe_results), encoding="utf-8")
    json_path.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
    return md_path, json_path
