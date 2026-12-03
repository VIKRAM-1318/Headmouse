"""Standalone Phase 2 CLI diagnostic utility for inspecting headphones and live events."""

from __future__ import annotations

import argparse
from pathlib import Path
import time

from app.logging_setup import get_app_root
from diagnostics.device_inspector import DeviceInspector
from diagnostics.diagnostic_report import export_report_files, render_markdown_report
from diagnostics.event_monitor import DiagnosticEventMonitor
from input.button_detector import ButtonDetector


def main() -> int:
    parser = argparse.ArgumentParser(description="HeadMouse Phase 2 Hardware Diagnostic Tool")
    parser.add_argument("--name", default="pTron BT", help="Target Bluetooth device name hint")
    parser.add_argument("--mac", default="41:42:0E:04:50:34", help="Target Bluetooth MAC address")
    parser.add_argument(
        "--listen",
        type=int,
        default=0,
        help="Listen for live media/audio button events for N seconds before generating report.",
    )
    parser.add_argument(
        "--export-dir",
        default=str(get_app_root() / "logs"),
        help="Directory to write diagnostic_report.md and diagnostic_report.json",
    )
    args = parser.parse_args()

    event_monitor = DiagnosticEventMonitor()
    inspector = DeviceInspector()

    if args.listen > 0:
        print(f"[HeadMouse Diagnostics] Listening for headphone button events for {args.listen}s...")
        print("Press Play/Pause, Next, Previous, Vol+, Vol- on your headphones now.")
        detector = ButtonDetector()
        detector.on_raw_event = lambda ev: (
            event_monitor.record_raw_event(ev, "Observed"),
            print(
                f"  [{ev.iso_timestamp}] {ev.event_name} ({ev.source}) "
                f"{'DOWN' if ev.is_key_down else 'UP'} injected={ev.is_injected} {ev.details}"
            ),
        )
        detector.start()
        try:
            time.sleep(args.listen)
        except KeyboardInterrupt:
            pass
        finally:
            detector.stop()

    report = inspector.inspect(
        target_name_hint=args.name,
        target_mac=args.mac,
        observed_events=event_monitor.get_entries(),
    )
    md_text = render_markdown_report(report)
    print(md_text)

    md_path, json_path = export_report_files(report, Path(args.export_dir))
    print(f"Exported Markdown report: {md_path}")
    print(f"Exported JSON report:     {json_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
