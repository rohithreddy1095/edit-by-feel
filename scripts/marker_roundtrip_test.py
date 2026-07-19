#!/usr/bin/env python3
"""Offline contract check for the marker workflow used in the judge demo."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from unittest import mock


PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SERVER_PATH = PLUGIN_ROOT / "mcp" / "server.py"
CUSTOM_DATA = "edit-by-feel:judge:marker-v1"


def load_server():
    spec = importlib.util.spec_from_file_location("davinci_resolve_mcp", SERVER_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class FakeProject:
    def GetUniqueId(self):
        return "offline-project"


class FakeTimeline:
    def __init__(self):
        self.markers = {}

    def GetUniqueId(self):
        return "offline-timeline"

    def GetTrackCount(self, _track_type):
        return 0

    def GetMarkers(self):
        return dict(self.markers)

    def GetMarkerByCustomData(self, custom_data):
        for details in self.markers.values():
            if details.get("customData") == custom_data:
                return dict(details)
        return {}

    def AddMarker(self, frame, color, name, note, duration, custom_data):
        if frame in self.markers:
            return False
        self.markers[frame] = {
            "color": color,
            "name": name,
            "note": note,
            "duration": duration,
            "customData": custom_data,
        }
        return True

    def DeleteMarkerByCustomData(self, custom_data):
        for frame, details in list(self.markers.items()):
            if details.get("customData") == custom_data:
                del self.markers[frame]
                return True
        return False


def main() -> None:
    server = load_server()
    project = FakeProject()
    timeline = FakeTimeline()
    context = (object(), object(), project, timeline)
    marker = {
        "operation": "add",
        "frame": 0,
        "color": "Blue",
        "name": "Codex verified",
        "custom_data": CUSTOM_DATA,
    }

    with mock.patch.object(server, "native_context", return_value=context):
        baseline_hash = server.snapshot_hash(project, timeline)
        first = server.native_markers(marker)
        marked_hash = server.snapshot_hash(project, timeline)
        repeated = server.native_markers(marker)
        if repeated.get("idempotent") is not True:
            raise RuntimeError("repeated marker add was not idempotent")
        if len(timeline.markers) != 1:
            raise RuntimeError("repeated marker add created a duplicate")
        server.native_markers(
            {
                "operation": "delete",
                "custom_data": CUSTOM_DATA,
                "confirm": True,
            }
        )
        restored_hash = server.snapshot_hash(project, timeline)

    if marked_hash == baseline_hash:
        raise RuntimeError("marker mutation did not change the snapshot hash")
    if restored_hash != baseline_hash:
        raise RuntimeError("marker cleanup did not restore the snapshot hash")

    print(
        json.dumps(
            {
                "first_add_idempotent": first.get("idempotent", False),
                "repeated_add_idempotent": repeated["idempotent"],
                "marker_count_after_repeat": 1,
                "confirmed_delete": True,
                "restored_snapshot_hash": restored_hash,
                "matches_baseline": True,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
