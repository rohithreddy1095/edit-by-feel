#!/usr/bin/env python3
"""Read-only live smoke check for the DaVinci Resolve MCP server."""

from __future__ import annotations

import base64
import importlib.util
import json
import sys
from pathlib import Path


PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SERVER_PATH = PLUGIN_ROOT / "mcp" / "server.py"


def load_server():
    spec = importlib.util.spec_from_file_location("davinci_resolve_mcp", SERVER_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def main() -> None:
    server = load_server()
    status = server.resolve_status()
    metadata, encoded = server.capture_ui_snapshot(
        activate=True,
        max_width=1200,
        wait_ms=250,
    )
    image = base64.b64decode(encoded)
    if image[:8] != b"\x89PNG\r\n\x1a\n":
        raise RuntimeError("UI snapshot was not a PNG")
    second_metadata, second_encoded = server.ui_command(
        {
            "snapshot_id": metadata["snapshot_id"],
            "command": "activate",
            "wait_ms": 100,
        }
    )
    if second_metadata["snapshot_id"] == metadata["snapshot_id"]:
        raise RuntimeError("UI action did not issue a fresh snapshot ID")
    summary = {
        "status_mode": status["recommended_mode"],
        "resolve_running": status["gui"]["resolve_running"],
        "accessibility_enabled": status["gui"]["accessibility_enabled"],
        "native_module_loaded": status["native"]["module_loaded"],
        "native_connected": status["native"]["connected"],
        "first_snapshot": {
            "width": metadata["image_width"],
            "height": metadata["image_height"],
            "png_bytes": len(image),
        },
        "after_snapshot": {
            "width": second_metadata["image_width"],
            "height": second_metadata["image_height"],
            "png_bytes": len(base64.b64decode(second_encoded)),
        },
    }
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Smoke test failed: {exc}", file=sys.stderr)
        raise
