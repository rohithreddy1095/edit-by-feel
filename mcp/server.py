#!/usr/bin/env python3
"""Dependency-free MCP server for checkpointed DaVinci Resolve control."""

from __future__ import annotations

import base64
import contextlib
import ctypes
import hashlib
import importlib
import json
import math
import os
import platform
import plistlib
import struct
import subprocess
import sys
import tempfile
import time
import traceback
import uuid
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


SERVER_NAME = "davinci-resolve"
SERVER_VERSION = "0.1.0"
LATEST_PROTOCOL = "2025-11-25"
SUPPORTED_PROTOCOLS = {
    "2025-11-25",
}
MAX_PROCESS_OUTPUT = 2_000_000
MAX_SNAPSHOT_AGE_SECONDS = 45
DEFAULT_SCREENSHOT_WIDTH = 1600
MAX_UI_BATCH_ACTIONS = 6
MAX_UI_BATCH_WAIT_MS = 8_000
MAX_VISUAL_CHANGE_RATIO = 0.0025
VISUAL_SAMPLE_STEP = 8
VISUAL_CHANNEL_DELTA = 24
NATIVE_UI_HELPER_SOURCE = Path(__file__).with_name("resolve_ui_input.swift")

RESOLVE_COLORS = [
    "Blue",
    "Cyan",
    "Green",
    "Yellow",
    "Red",
    "Pink",
    "Purple",
    "Fuchsia",
    "Rose",
    "Lavender",
    "Sky",
    "Mint",
    "Lemon",
    "Sand",
    "Cocoa",
    "Cream",
]

ITEM_PROPERTY_KEYS = {
    "Pan",
    "Tilt",
    "ZoomX",
    "ZoomY",
    "ZoomGang",
    "RotationAngle",
    "AnchorPointX",
    "AnchorPointY",
    "Pitch",
    "Yaw",
    "FlipX",
    "FlipY",
    "CropLeft",
    "CropRight",
    "CropTop",
    "CropBottom",
    "CropSoftness",
    "CropRetain",
    "DynamicZoomEase",
    "CompositeMode",
    "Opacity",
    "Distortion",
    "RetimeProcess",
    "MotionEstimation",
    "Scaling",
    "ResizeFilter",
}
ITEM_BOOLEAN_PROPERTIES = {"ZoomGang", "FlipX", "FlipY", "CropRetain"}
ITEM_INTEGER_PROPERTIES = {
    "DynamicZoomEase",
    "CompositeMode",
    "RetimeProcess",
    "MotionEstimation",
    "Scaling",
    "ResizeFilter",
}

RENDER_SETTING_KEYS = {
    "TargetDir",
    "CustomName",
    "SelectAllFrames",
    "MarkIn",
    "MarkOut",
    "ExportVideo",
    "ExportAudio",
    "FormatWidth",
    "FormatHeight",
    "FrameRate",
    "VideoQuality",
    "ExportSubtitle",
    "SubtitleFormat",
    "NetworkOptimization",
    "ReplaceExistingFilesInPlace",
}

EXPORT_FORMATS = {
    "drt": "EXPORT_DRT",
    "otio": "EXPORT_OTIO",
    "fcpxml-1.10": "EXPORT_FCPXML_1_10",
    "fcpxml-1.9": "EXPORT_FCPXML_1_9",
    "fcpxml-1.8": "EXPORT_FCPXML_1_8",
    "fcp7-xml": "EXPORT_FCP_7_XML",
    "edl": "EXPORT_EDL",
    "aaf": "EXPORT_AAF",
    "ale": "EXPORT_ALE",
}

EXPORT_SUBTYPES = {
    "none": "EXPORT_NONE",
    "aaf-new": "EXPORT_AAF_NEW",
    "aaf-existing": "EXPORT_AAF_EXISTING",
    "cdl": "EXPORT_CDL",
    "sdl": "EXPORT_SDL",
    "missing-clips": "EXPORT_MISSING_CLIPS",
}

UI_COMMANDS = {
    "activate",
    "save_project",
    "undo",
    "redo",
    "play_pause",
    "stop",
    "mark_in",
    "mark_out",
    "add_marker",
    "blade_at_playhead",
    "select_all",
    "delete_selected",
    "ripple_delete_selected",
    "escape",
    "return",
    "left",
    "right",
    "up",
    "down",
}

DESTRUCTIVE_UI_COMMANDS = {"delete_selected", "ripple_delete_selected"}
UI_BATCH_COMMANDS = {
    "save_project",
    "play_pause",
    "stop",
    "mark_in",
    "mark_out",
    "select_all",
    "escape",
    "return",
    "left",
    "right",
    "up",
    "down",
}
UI_BATCH_REPEATABLE_COMMANDS = {"left", "right", "up", "down"}
UI_BATCH_TERMINAL_COMMANDS = {
    "save_project",
    "play_pause",
    "stop",
    "mark_in",
    "mark_out",
    "escape",
    "return",
}

INSERT_TEMPLATE_METHODS = {
    "generator": "InsertGeneratorIntoTimeline",
    "fusion_generator": "InsertFusionGeneratorIntoTimeline",
    "ofx_generator": "InsertOFXGeneratorIntoTimeline",
    "title": "InsertTitleIntoTimeline",
    "fusion_title": "InsertFusionTitleIntoTimeline",
    "fusion_composition": "InsertFusionCompositionIntoTimeline",
}

AUTO_CAPTION_LANGUAGES = {
    "auto": "AUTO_CAPTION_AUTO",
    "danish": "AUTO_CAPTION_DANISH",
    "dutch": "AUTO_CAPTION_DUTCH",
    "english": "AUTO_CAPTION_ENGLISH",
    "french": "AUTO_CAPTION_FRENCH",
    "german": "AUTO_CAPTION_GERMAN",
    "italian": "AUTO_CAPTION_ITALIAN",
    "japanese": "AUTO_CAPTION_JAPANESE",
    "korean": "AUTO_CAPTION_KOREAN",
    "mandarin_simplified": "AUTO_CAPTION_MANDARIN_SIMPLIFIED",
    "mandarin_traditional": "AUTO_CAPTION_MANDARIN_TRADITIONAL",
    "norwegian": "AUTO_CAPTION_NORWEGIAN",
    "portuguese": "AUTO_CAPTION_PORTUGUESE",
    "russian": "AUTO_CAPTION_RUSSIAN",
    "spanish": "AUTO_CAPTION_SPANISH",
    "swedish": "AUTO_CAPTION_SWEDISH",
}
AUTO_CAPTION_PRESETS = {
    "default": "AUTO_CAPTION_SUBTITLE_DEFAULT",
    "teletext": "AUTO_CAPTION_TELETEXT",
    "netflix": "AUTO_CAPTION_NETFLIX",
}
AUTO_CAPTION_LINE_BREAKS = {
    "single": "AUTO_CAPTION_LINE_SINGLE",
    "double": "AUTO_CAPTION_LINE_DOUBLE",
}
COLOR_GRADE_MODES = {
    "no_keyframes": 0,
    "source_timecode": 1,
    "start_frames": 2,
}


class ToolError(Exception):
    """A user-actionable MCP tool failure."""


class InvalidParams(Exception):
    """A protocol-level argument validation failure."""


def object_schema(
    properties: Optional[Dict[str, Any]] = None,
    required: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    schema: Dict[str, Any] = {
        "type": "object",
        "properties": properties or {},
        "additionalProperties": False,
    }
    if required:
        schema["required"] = list(required)
    return schema


def schema_type_matches(value: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(float(value))
        )
    if expected == "null":
        return value is None
    return False


def validate_schema(value: Any, schema: Dict[str, Any], path: str = "$") -> None:
    expected = schema.get("type")
    if expected is not None:
        expected_types = expected if isinstance(expected, list) else [expected]
        if not any(schema_type_matches(value, item) for item in expected_types):
            labels = ", ".join(str(item) for item in expected_types)
            raise InvalidParams(f"{path} must have type {labels}.")
    if "enum" in schema and value not in schema["enum"]:
        raise InvalidParams(f"{path} must be one of {schema['enum']}.")
    if isinstance(value, str):
        if len(value) < int(schema.get("minLength", 0)):
            raise InvalidParams(f"{path} is shorter than minLength.")
        if "maxLength" in schema and len(value) > int(schema["maxLength"]):
            raise InvalidParams(f"{path} is longer than maxLength.")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if not math.isfinite(float(value)):
            raise InvalidParams(f"{path} must be finite.")
        if "minimum" in schema and value < schema["minimum"]:
            raise InvalidParams(f"{path} must be at least {schema['minimum']}.")
        if "maximum" in schema and value > schema["maximum"]:
            raise InvalidParams(f"{path} must be at most {schema['maximum']}.")
    if isinstance(value, list):
        if len(value) < int(schema.get("minItems", 0)):
            raise InvalidParams(f"{path} has too few items.")
        if "maxItems" in schema and len(value) > int(schema["maxItems"]):
            raise InvalidParams(f"{path} has too many items.")
        if schema.get("uniqueItems"):
            encoded = [
                json.dumps(item, sort_keys=True, separators=(",", ":"), allow_nan=False)
                for item in value
            ]
            if len(encoded) != len(set(encoded)):
                raise InvalidParams(f"{path} must contain unique items.")
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for index, item in enumerate(value):
                validate_schema(item, item_schema, f"{path}[{index}]")
    if isinstance(value, dict):
        required = schema.get("required", [])
        for key in required:
            if key not in value:
                raise InvalidParams(f"{path}.{key} is required.")
        properties = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            unknown = sorted(set(value) - set(properties))
            if unknown:
                raise InvalidParams(f"{path} has unknown fields: {', '.join(unknown)}.")
        for key, item in value.items():
            if key in properties:
                validate_schema(item, properties[key], f"{path}.{key}")
    if "anyOf" in schema:
        matched = False
        messages = []
        for candidate in schema["anyOf"]:
            try:
                validate_schema(value, candidate, path)
                matched = True
                break
            except InvalidParams as exc:
                messages.append(str(exc))
        if not matched:
            raise InvalidParams(f"{path} did not satisfy any allowed shape: {'; '.join(messages)}")


def tool(
    name: str,
    description: str,
    input_schema: Dict[str, Any],
    *,
    read_only: bool = False,
    destructive: bool = False,
    idempotent: bool = False,
) -> Dict[str, Any]:
    return {
        "name": name,
        "description": description,
        "inputSchema": input_schema,
        "annotations": {
            "title": name.replace("_", " ").title(),
            "readOnlyHint": read_only,
            "destructiveHint": destructive,
            "idempotentHint": idempotent,
            "openWorldHint": False,
        },
    }


item_properties_schema = object_schema(
    {
        key: {
            "type": (
                "boolean"
                if key in ITEM_BOOLEAN_PROPERTIES
                else "integer"
                if key in ITEM_INTEGER_PROPERTIES
                else "number"
            )
        }
        for key in sorted(ITEM_PROPERTY_KEYS)
    }
)

render_settings_schema = object_schema(
    {
        "TargetDir": {"type": "string", "minLength": 1},
        "CustomName": {"type": "string", "minLength": 1},
        "SelectAllFrames": {"type": "boolean"},
        "MarkIn": {"type": "integer"},
        "MarkOut": {"type": "integer"},
        "ExportVideo": {"type": "boolean"},
        "ExportAudio": {"type": "boolean"},
        "FormatWidth": {"type": "integer", "minimum": 1},
        "FormatHeight": {"type": "integer", "minimum": 1},
        "FrameRate": {"type": "number", "minimum": 1},
        "VideoQuality": {"type": ["number", "string"]},
        "ExportSubtitle": {"type": "boolean"},
        "SubtitleFormat": {
            "type": "string",
            "enum": ["BurnIn", "EmbeddedCaptions", "SeparateFile"],
        },
        "NetworkOptimization": {"type": "boolean"},
        "ReplaceExistingFilesInPlace": {"type": "boolean"},
    }
)

clip_selector_schema = object_schema(
    {
        "media_id": {"type": "string", "minLength": 1},
        "name": {"type": "string", "minLength": 1},
        "start_frame": {"type": "number"},
        "end_frame": {"type": "number"},
        "media_type": {"type": "string", "enum": ["both", "video", "audio"]},
        "track_index": {"type": "integer", "minimum": 1},
        "record_frame": {"type": "number"},
    }
)
clip_selector_schema["anyOf"] = [
    {"required": ["media_id"]},
    {"required": ["name"]},
]

ui_batch_action_schema = object_schema(
    {
        "kind": {"type": "string", "enum": ["click", "type", "command", "wait"]},
        "x": {"type": "number", "minimum": 0},
        "y": {"type": "number", "minimum": 0},
        "double_click": {"type": "boolean", "default": False},
        "text": {"type": "string", "maxLength": 1000},
        "clear_first": {"type": "boolean", "default": False},
        "command": {"type": "string", "enum": sorted(UI_BATCH_COMMANDS)},
        "repeat": {"type": "integer", "minimum": 1, "maximum": 10, "default": 1},
        "wait_ms": {"type": "integer", "minimum": 0, "maximum": 2000},
    },
    ["kind"],
)

subtitle_settings_schema = object_schema(
    {
        "language": {"type": "string", "enum": sorted(AUTO_CAPTION_LANGUAGES)},
        "preset": {"type": "string", "enum": sorted(AUTO_CAPTION_PRESETS)},
        "characters_per_line": {"type": "integer", "minimum": 1, "maximum": 60},
        "line_break": {"type": "string", "enum": sorted(AUTO_CAPTION_LINE_BREAKS)},
        "gap": {"type": "integer", "minimum": 0, "maximum": 10},
    }
)

three_number_schema = {
    "type": "array",
    "items": {"type": "number"},
    "minItems": 3,
    "maxItems": 3,
}

TOOLS = [
    tool(
        "resolve_status",
        "Check Resolve process, macOS GUI permissions, and native scripting connection without changing the project.",
        object_schema(),
        read_only=True,
        idempotent=True,
    ),
    tool(
        "resolve_ui_snapshot",
        "Activate DaVinci Resolve and return a Resolve-window screenshot plus a one-shot snapshot ID for guarded computer use.",
        object_schema(
            {
                "activate": {"type": "boolean", "default": True},
                "max_width": {
                    "type": "integer",
                    "minimum": 800,
                    "maximum": 2560,
                    "default": DEFAULT_SCREENSHOT_WIDTH,
                },
                "wait_ms": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": 10000,
                    "default": 500,
                },
            }
        ),
    ),
    tool(
        "resolve_ui_click",
        "Click a visible point in the latest Resolve screenshot and return a fresh after-screenshot.",
        object_schema(
            {
                "snapshot_id": {"type": "string", "minLength": 1},
                "x": {"type": "number", "minimum": 0},
                "y": {"type": "number", "minimum": 0},
                "double_click": {"type": "boolean", "default": False},
                "wait_ms": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": 10000,
                    "default": 500,
                },
            },
            ["snapshot_id", "x", "y"],
        ),
        destructive=True,
    ),
    tool(
        "resolve_ui_drag",
        "Drag between two visible points in the latest Resolve screenshot and return a fresh after-screenshot.",
        object_schema(
            {
                "snapshot_id": {"type": "string", "minLength": 1},
                "start_x": {"type": "number", "minimum": 0},
                "start_y": {"type": "number", "minimum": 0},
                "end_x": {"type": "number", "minimum": 0},
                "end_y": {"type": "number", "minimum": 0},
                "wait_ms": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": 10000,
                    "default": 500,
                },
            },
            ["snapshot_id", "start_x", "start_y", "end_x", "end_y"],
        ),
        destructive=True,
    ),
    tool(
        "resolve_ui_type",
        "Paste text into the currently focused Resolve control using the latest screenshot as a context guard.",
        object_schema(
            {
                "snapshot_id": {"type": "string", "minLength": 1},
                "text": {"type": "string", "maxLength": 1000},
                "clear_first": {"type": "boolean", "default": False},
                "wait_ms": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": 10000,
                    "default": 500,
                },
            },
            ["snapshot_id", "text"],
        ),
        destructive=True,
    ),
    tool(
        "resolve_ui_command",
        "Run one named Resolve editing command and return a fresh after-screenshot. Delete commands require confirm true.",
        object_schema(
            {
                "snapshot_id": {"type": "string", "minLength": 1},
                "command": {"type": "string", "enum": sorted(UI_COMMANDS)},
                "confirm": {"type": "boolean", "default": False},
                "wait_ms": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": 10000,
                    "default": 500,
                },
            },
            ["snapshot_id", "command"],
        ),
        destructive=True,
    ),
    tool(
        "resolve_ui_batch",
        "Run one initial Resolve click followed by a bounded sequence of text or allowlisted keyboard actions, then return one verified after-screenshot.",
        object_schema(
            {
                "snapshot_id": {"type": "string", "minLength": 1},
                "actions": {
                    "type": "array",
                    "items": ui_batch_action_schema,
                    "minItems": 1,
                    "maxItems": MAX_UI_BATCH_ACTIONS,
                },
                "step_wait_ms": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": 1000,
                    "default": 150,
                },
                "final_wait_ms": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": 5000,
                    "default": 500,
                },
            },
            ["snapshot_id", "actions"],
        ),
        destructive=True,
    ),
    tool(
        "resolve_snapshot",
        "Return a structured native snapshot of the current project, timelines, tracks, items, markers, and stable IDs.",
        object_schema(
            {
                "include_media_pool": {"type": "boolean", "default": True},
                "include_properties": {"type": "boolean", "default": False},
                "include_markers": {"type": "boolean", "default": True},
                "max_items": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 2000,
                    "default": 500,
                },
            }
        ),
        read_only=True,
        idempotent=True,
    ),
    tool(
        "resolve_project",
        "List, load, create, or save Resolve projects. Loading and creating require explicit context-switch confirmation.",
        object_schema(
            {
                "operation": {
                    "type": "string",
                    "enum": ["list", "load", "create", "save"],
                },
                "project_name": {"type": "string", "minLength": 1, "maxLength": 200},
                "media_location": {"type": "string", "minLength": 1},
                "confirm_context_switch": {"type": "boolean", "default": False},
            },
            ["operation"],
        ),
        destructive=True,
    ),
    tool(
        "resolve_import_media",
        "Import existing absolute file or folder paths into the current project's Media Pool.",
        object_schema(
            {
                "paths": {
                    "type": "array",
                    "items": {"type": "string", "minLength": 1},
                    "minItems": 1,
                    "maxItems": 50,
                },
                "target_bin": {"type": "string", "maxLength": 500},
                "create_bin": {"type": "boolean", "default": False},
            },
            ["paths"],
        ),
    ),
    tool(
        "resolve_timeline",
        "List, select, create, duplicate, or append Media Pool clips to Resolve timelines.",
        object_schema(
            {
                "operation": {
                    "type": "string",
                    "enum": ["list", "select", "create", "duplicate", "append"],
                },
                "timeline_id": {"type": "string", "minLength": 1},
                "timeline_name": {"type": "string", "minLength": 1, "maxLength": 200},
                "make_current": {"type": "boolean", "default": True},
                "clips": {
                    "type": "array",
                    "items": clip_selector_schema,
                    "minItems": 1,
                    "maxItems": 100,
                },
            },
            ["operation"],
        ),
        destructive=True,
    ),
    tool(
        "resolve_edit",
        "Run Studio-native timeline operations by stable ID: playhead, marks, track add/update, linking, compound/Fusion clips, known title/generator insertion, and auto captions.",
        object_schema(
            {
                "operation": {
                    "type": "string",
                    "enum": [
                        "set_playhead",
                        "set_marks",
                        "clear_marks",
                        "track_add",
                        "track_update",
                        "link_items",
                        "compound_clip",
                        "fusion_clip",
                        "insert_template",
                        "create_subtitles",
                    ],
                },
                "timecode": {"type": "string", "minLength": 1, "maxLength": 32},
                "mark_in": {"type": "number"},
                "mark_out": {"type": "number"},
                "mark_type": {
                    "type": "string",
                    "enum": ["all", "video", "audio"],
                    "default": "all",
                },
                "track_type": {
                    "type": "string",
                    "enum": ["video", "audio", "subtitle"],
                },
                "track_index": {"type": "integer", "minimum": 1},
                "track_subtype": {"type": "string", "minLength": 1, "maxLength": 64},
                "track_name": {"type": "string", "minLength": 1, "maxLength": 200},
                "enabled": {"type": "boolean"},
                "locked": {"type": "boolean"},
                "item_ids": {
                    "type": "array",
                    "items": {"type": "string", "minLength": 1},
                    "minItems": 1,
                    "maxItems": 100,
                    "uniqueItems": True,
                },
                "linked": {"type": "boolean"},
                "name": {"type": "string", "minLength": 1, "maxLength": 200},
                "insert_type": {"type": "string", "enum": sorted(INSERT_TEMPLATE_METHODS)},
                "template_name": {"type": "string", "minLength": 1, "maxLength": 300},
                "subtitle_settings": subtitle_settings_schema,
                "confirm": {"type": "boolean", "default": False},
                "expected_snapshot_hash": {
                    "type": "string",
                    "minLength": 64,
                    "maxLength": 64,
                },
            },
            ["operation"],
        ),
        destructive=True,
    ),
    tool(
        "resolve_color",
        "Inspect or apply constrained Studio-native grades to exact timeline items using color versions, CDL, LUT, DRX, node enablement, or grade copy.",
        object_schema(
            {
                "operation": {
                    "type": "string",
                    "enum": [
                        "inspect",
                        "set_lut",
                        "set_cdl",
                        "apply_drx",
                        "set_node_enabled",
                        "copy_grades",
                        "version_add",
                        "version_load",
                        "version_rename",
                    ],
                },
                "item_id": {"type": "string", "minLength": 1},
                "target_item_ids": {
                    "type": "array",
                    "items": {"type": "string", "minLength": 1},
                    "minItems": 1,
                    "maxItems": 100,
                    "uniqueItems": True,
                },
                "node_index": {"type": "integer", "minimum": 1},
                "lut_path": {"type": "string", "minLength": 1, "maxLength": 2000},
                "drx_path": {"type": "string", "minLength": 1, "maxLength": 2000},
                "grade_mode": {"type": "string", "enum": sorted(COLOR_GRADE_MODES)},
                "slope": three_number_schema,
                "offset": three_number_schema,
                "power": three_number_schema,
                "saturation": {"type": "number", "minimum": 0},
                "enabled": {"type": "boolean"},
                "version_name": {"type": "string", "minLength": 1, "maxLength": 200},
                "new_version_name": {"type": "string", "minLength": 1, "maxLength": 200},
                "version_type": {
                    "type": "string",
                    "enum": ["local", "remote"],
                    "default": "local",
                },
            },
            ["operation"],
        ),
        destructive=True,
    ),
    tool(
        "resolve_audio",
        "Inspect or run constrained Studio-native audio operations: exact track/item voice isolation and Media Pool auto-sync.",
        object_schema(
            {
                "operation": {
                    "type": "string",
                    "enum": [
                        "inspect",
                        "set_voice_isolation",
                        "auto_sync",
                    ],
                },
                "item_id": {"type": "string", "minLength": 1},
                "track_index": {"type": "integer", "minimum": 1},
                "enabled": {"type": "boolean"},
                "amount": {"type": "integer", "minimum": 0, "maximum": 100},
                "media_ids": {
                    "type": "array",
                    "items": {"type": "string", "minLength": 1},
                    "minItems": 2,
                    "maxItems": 100,
                    "uniqueItems": True,
                },
                "sync_mode": {"type": "string", "enum": ["waveform", "timecode"]},
                "channel": {
                    "anyOf": [
                        {"type": "integer", "enum": [-2, -1]},
                        {"type": "integer", "minimum": 1, "maximum": 64},
                    ]
                },
                "retain_embedded_audio": {"type": "boolean", "default": False},
                "retain_video_metadata": {"type": "boolean", "default": False},
                "confirm": {"type": "boolean", "default": False},
            },
            ["operation"],
        ),
        destructive=True,
    ),
    tool(
        "resolve_fusion",
        "Inspect and manage trusted Fusion compositions on an exact timeline item without arbitrary code or generic method dispatch.",
        object_schema(
            {
                "operation": {
                    "type": "string",
                    "enum": [
                        "inspect",
                        "add",
                        "import",
                        "export",
                        "load",
                        "rename",
                    ],
                },
                "item_id": {"type": "string", "minLength": 1},
                "comp_name": {"type": "string", "minLength": 1, "maxLength": 300},
                "new_name": {"type": "string", "minLength": 1, "maxLength": 300},
                "comp_index": {"type": "integer", "minimum": 1},
                "path": {"type": "string", "minLength": 1, "maxLength": 2000},
                "create_parent": {"type": "boolean", "default": False},
                "confirm_overwrite": {"type": "boolean", "default": False},
            },
            ["operation", "item_id"],
        ),
        destructive=True,
    ),
    tool(
        "resolve_update_items",
        "Update exact timeline items by stable ID using allowlisted Inspector properties, enabled state, name, or clip color.",
        object_schema(
            {
                "items": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 100,
                    "items": object_schema(
                        {
                            "item_id": {"type": "string", "minLength": 1},
                            "name": {"type": "string", "maxLength": 500},
                            "enabled": {"type": "boolean"},
                            "clip_color": {"type": "string", "enum": RESOLVE_COLORS},
                            "properties": item_properties_schema,
                        },
                        ["item_id"],
                    ),
                }
            },
            ["items"],
        ),
        destructive=True,
        idempotent=True,
    ),
    tool(
        "resolve_markers",
        "List, add, or delete timeline or timeline-item markers. Deletion requires explicit confirmation.",
        object_schema(
            {
                "operation": {"type": "string", "enum": ["list", "add", "delete"]},
                "target": {"type": "string", "enum": ["timeline", "item"], "default": "timeline"},
                "item_id": {"type": "string", "minLength": 1},
                "frame": {"type": "number", "minimum": 0},
                "color": {"type": "string", "enum": RESOLVE_COLORS},
                "name": {"type": "string", "maxLength": 500},
                "note": {"type": "string", "maxLength": 4000},
                "duration": {"type": "number", "minimum": 1},
                "custom_data": {"type": "string", "maxLength": 1000},
                "confirm": {"type": "boolean", "default": False},
            },
            ["operation"],
        ),
        destructive=True,
    ),
    tool(
        "resolve_delete_items",
        "Delete exact current-timeline items using stable IDs and a current snapshot hash. Requires confirm true.",
        object_schema(
            {
                "item_ids": {
                    "type": "array",
                    "items": {"type": "string", "minLength": 1},
                    "minItems": 1,
                    "maxItems": 100,
                    "uniqueItems": True,
                },
                "ripple": {"type": "boolean", "default": False},
                "confirm": {"type": "boolean"},
                "expected_snapshot_hash": {"type": "string", "minLength": 64, "maxLength": 64},
            },
            ["item_ids", "confirm", "expected_snapshot_hash"],
        ),
        destructive=True,
    ),
    tool(
        "resolve_export",
        "Export the current timeline to DRT, OTIO, FCPXML, FCP7 XML, EDL, AAF, or ALE with overwrite protection.",
        object_schema(
            {
                "path": {"type": "string", "minLength": 1},
                "format": {"type": "string", "enum": sorted(EXPORT_FORMATS)},
                "subtype": {"type": "string", "enum": sorted(EXPORT_SUBTYPES), "default": "none"},
                "create_parent": {"type": "boolean", "default": False},
                "confirm_overwrite": {"type": "boolean", "default": False},
            },
            ["path", "format"],
        ),
        destructive=True,
    ),
    tool(
        "resolve_render",
        "Preflight, queue, start, inspect, or stop Resolve render jobs. Starting requires confirm true.",
        object_schema(
            {
                "operation": {
                    "type": "string",
                    "enum": ["preflight", "queue", "start", "status", "stop"],
                },
                "preset": {"type": "string", "minLength": 1},
                "format": {"type": "string", "minLength": 1},
                "codec": {"type": "string", "minLength": 1},
                "settings": render_settings_schema,
                "job_ids": {
                    "type": "array",
                    "items": {"type": "string", "minLength": 1},
                    "minItems": 1,
                    "maxItems": 100,
                },
                "all_jobs": {"type": "boolean", "default": False},
                "create_output_dir": {"type": "boolean", "default": False},
                "confirm": {"type": "boolean", "default": False},
                "confirm_overwrite": {"type": "boolean", "default": False},
            },
            ["operation"],
        ),
        destructive=True,
    ),
]

TOOL_BY_NAME = {entry["name"]: entry for entry in TOOLS}
LAST_UI_SNAPSHOT: Optional[Dict[str, Any]] = None
INITIALIZE_RECEIVED = False
INITIALIZED = False


def log(message: str) -> None:
    print(f"[{SERVER_NAME}] {message}", file=sys.stderr, flush=True)


def clean_json(value: Any, depth: int = 0) -> Any:
    """Convert API values into bounded JSON-compatible primitives."""
    if depth > 12:
        return "<max-depth>"
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, bytes):
        return base64.b64encode(value).decode("ascii")
    if isinstance(value, dict):
        return {
            str(key): clean_json(item, depth + 1)
            for key, item in list(value.items())[:5000]
        }
    if isinstance(value, (list, tuple, set)):
        return [clean_json(item, depth + 1) for item in list(value)[:5000]]
    return f"<{value.__class__.__name__}>"


def run_process(
    command: Sequence[str],
    *,
    timeout: float = 20,
    input_text: Optional[str] = None,
    check: bool = True,
) -> subprocess.CompletedProcess:
    try:
        result = subprocess.run(
            list(command),
            input=input_text,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        raise ToolError(f"Required command was not found: {command[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise ToolError(f"Command timed out after {timeout:g} seconds: {command[0]}") from exc
    if len(result.stdout) > MAX_PROCESS_OUTPUT or len(result.stderr) > MAX_PROCESS_OUTPUT:
        raise ToolError(f"Command returned too much output: {command[0]}")
    if check and result.returncode != 0:
        message = result.stderr.strip() or result.stdout.strip() or "unknown error"
        raise ToolError(f"{Path(command[0]).name} failed: {message}")
    return result


def run_applescript(script: str, args: Optional[Sequence[str]] = None, timeout: float = 20) -> str:
    command = ["/usr/bin/osascript", "-e", script]
    if args:
        command.extend(["--", *[str(arg) for arg in args]])
    return run_process(command, timeout=timeout).stdout.strip()


def require_macos() -> None:
    if platform.system() != "Darwin":
        raise ToolError("Resolve GUI computer use is currently implemented for macOS only.")


def resolve_process_running() -> bool:
    result = run_process(
        ["/usr/bin/pgrep", "-x", "Resolve"],
        timeout=5,
        check=False,
    )
    return result.returncode == 0


def frontmost_application() -> Optional[str]:
    if platform.system() != "Darwin":
        return None
    try:
        return run_applescript(
            'tell application "System Events" to get name of first application process whose frontmost is true',
            timeout=5,
        )
    except ToolError:
        return None


def accessibility_enabled() -> Optional[bool]:
    if platform.system() != "Darwin":
        return None
    try:
        value = run_applescript(
            'tell application "System Events" to return UI elements enabled',
            timeout=5,
        ).lower()
        return value == "true"
    except ToolError:
        return False


def resolve_pid() -> int:
    result = run_process(["/usr/bin/pgrep", "-x", "Resolve"], timeout=5)
    values = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    if not values:
        raise ToolError("DaVinci Resolve is not running.")
    try:
        return int(values[0])
    except ValueError as exc:
        raise ToolError("Could not determine the Resolve process ID.") from exc


def resolve_window_inventory() -> List[Dict[str, Any]]:
    require_macos()
    core_graphics = ctypes.CDLL(
        "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"
    )
    core_foundation = ctypes.CDLL(
        "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
    )
    core_graphics.CGWindowListCopyWindowInfo.argtypes = [
        ctypes.c_uint32,
        ctypes.c_uint32,
    ]
    core_graphics.CGWindowListCopyWindowInfo.restype = ctypes.c_void_p
    core_foundation.CFPropertyListCreateData.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_long,
        ctypes.c_ulong,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    core_foundation.CFPropertyListCreateData.restype = ctypes.c_void_p
    core_foundation.CFDataGetLength.argtypes = [ctypes.c_void_p]
    core_foundation.CFDataGetLength.restype = ctypes.c_long
    core_foundation.CFDataGetBytePtr.argtypes = [ctypes.c_void_p]
    core_foundation.CFDataGetBytePtr.restype = ctypes.POINTER(ctypes.c_ubyte)
    core_foundation.CFRelease.argtypes = [ctypes.c_void_p]
    core_foundation.CFRelease.restype = None

    window_list = core_graphics.CGWindowListCopyWindowInfo(1 | 16, 0)
    if not window_list:
        raise ToolError("CoreGraphics could not enumerate on-screen windows.")
    error = ctypes.c_void_p()
    property_data = None
    try:
        property_data = core_foundation.CFPropertyListCreateData(
            None,
            window_list,
            100,
            0,
            ctypes.byref(error),
        )
        if not property_data:
            raise ToolError("CoreGraphics window metadata could not be serialized.")
        length = core_foundation.CFDataGetLength(property_data)
        pointer = core_foundation.CFDataGetBytePtr(property_data)
        raw = ctypes.string_at(pointer, length)
        windows = plistlib.loads(raw)
    finally:
        if property_data:
            core_foundation.CFRelease(property_data)
        core_foundation.CFRelease(window_list)
        if error:
            core_foundation.CFRelease(error)

    target_pid = resolve_pid()
    inventory = []
    for window in windows:
        bounds = window.get("kCGWindowBounds") or {}
        if (
            window.get("kCGWindowOwnerPID") == target_pid
            and window.get("kCGWindowLayer", 0) == 0
            and float(window.get("kCGWindowAlpha", 1)) > 0
            and float(bounds.get("Width", 0)) >= 100
            and float(bounds.get("Height", 0)) >= 100
        ):
            inventory.append({
                "window_id": int(window["kCGWindowNumber"]),
                "owner_pid": int(window["kCGWindowOwnerPID"]),
                "owner_name": window.get("kCGWindowOwnerName", "DaVinci Resolve"),
                "window_name": window.get("kCGWindowName", ""),
                "x": float(bounds["X"]),
                "y": float(bounds["Y"]),
                "width": float(bounds["Width"]),
                "height": float(bounds["Height"]),
            })
    return inventory


def resolve_window_context() -> Dict[str, Any]:
    inventory = resolve_window_inventory()
    if inventory:
        return inventory[0]
    raise ToolError("No on-screen Resolve window was found.")


def focus_resolve(*, launch: bool = True) -> None:
    require_macos()
    if not resolve_process_running():
        if not launch:
            raise ToolError("DaVinci Resolve is not running.")
        app_path = Path("/Applications/DaVinci Resolve/DaVinci Resolve.app")
        if app_path.exists():
            run_process(["/usr/bin/open", str(app_path)], timeout=10)
        else:
            run_process(["/usr/bin/open", "-a", "DaVinci Resolve"], timeout=10)
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline and not resolve_process_running():
            time.sleep(0.25)
        if not resolve_process_running():
            raise ToolError("DaVinci Resolve did not start within 25 seconds.")
    script = """
tell application "System Events"
  if not (exists process "Resolve") then error "Resolve process is unavailable."
  tell process "Resolve" to set frontmost to true
end tell
"""
    run_applescript(script, timeout=10)


def png_dimensions(data: bytes) -> Tuple[int, int]:
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ToolError("Screen capture did not produce a valid PNG image.")
    width, height = struct.unpack(">II", data[16:24])
    return int(width), int(height)


def capture_window_png(window_id: int) -> bytes:
    with tempfile.TemporaryDirectory(prefix="codex-resolve-window-") as folder:
        path = Path(folder) / "resolve-window.png"
        run_process(
            [
                "/usr/sbin/screencapture",
                "-x",
                "-o",
                "-l",
                str(window_id),
                str(path),
            ],
            timeout=20,
        )
        try:
            data = path.read_bytes()
        except OSError as exc:
            raise ToolError("macOS did not capture the Resolve window.") from exc
    png_dimensions(data)
    return data


def resize_png(data: bytes, max_width: int) -> bytes:
    width, _ = png_dimensions(data)
    if width <= max_width:
        return data
    with tempfile.TemporaryDirectory(prefix="codex-resolve-resize-") as folder:
        raw_path = Path(folder) / "source.png"
        scaled_path = Path(folder) / "scaled.png"
        raw_path.write_bytes(data)
        run_process(
            [
                "/usr/bin/sips",
                "-Z",
                str(max_width),
                str(raw_path),
                "--out",
                str(scaled_path),
            ],
            timeout=30,
        )
        try:
            scaled = scaled_path.read_bytes()
        except OSError as exc:
            raise ToolError("macOS could not resize the Resolve screenshot.") from exc
    png_dimensions(scaled)
    return scaled


def bmp_visual_signature(data: bytes, sample_step: int = VISUAL_SAMPLE_STEP) -> Dict[str, Any]:
    """Return a small sampled BGR signature from an uncompressed 24/32-bit BMP."""
    if len(data) < 54 or data[:2] != b"BM":
        raise ToolError("macOS produced an invalid visual-guard bitmap.")
    pixel_offset = struct.unpack_from("<I", data, 10)[0]
    width = struct.unpack_from("<i", data, 18)[0]
    signed_height = struct.unpack_from("<i", data, 22)[0]
    bits_per_pixel = struct.unpack_from("<H", data, 28)[0]
    compression = struct.unpack_from("<I", data, 30)[0]
    if width <= 0 or signed_height == 0 or bits_per_pixel not in (24, 32):
        raise ToolError("The visual-guard bitmap has unsupported dimensions or pixel depth.")
    if compression not in (0, 3):
        raise ToolError("The visual-guard bitmap uses unsupported compression.")
    height = abs(signed_height)
    top_down = signed_height < 0
    bytes_per_pixel = bits_per_pixel // 8
    row_stride = ((width * bits_per_pixel + 31) // 32) * 4
    required_size = pixel_offset + row_stride * height
    if required_size > len(data):
        raise ToolError("The visual-guard bitmap is truncated.")
    step = int(max(1, sample_step))
    samples = bytearray()
    for y in range(0, height, step):
        source_y = y if top_down else height - 1 - y
        row_start = pixel_offset + source_y * row_stride
        for x in range(0, width, step):
            pixel_start = row_start + x * bytes_per_pixel
            samples.extend(data[pixel_start : pixel_start + 3])
    return {
        "width": width,
        "height": height,
        "step": step,
        "samples": bytes(samples),
    }


def png_visual_signature(data: bytes) -> Dict[str, Any]:
    """Convert the captured PNG itself to a sampled signature using macOS sips."""
    png_dimensions(data)
    with tempfile.TemporaryDirectory(prefix="codex-resolve-visual-") as folder:
        source_path = Path(folder) / "source.png"
        bitmap_path = Path(folder) / "source.bmp"
        source_path.write_bytes(data)
        run_process(
            [
                "/usr/bin/sips",
                "-s",
                "format",
                "bmp",
                str(source_path),
                "--out",
                str(bitmap_path),
            ],
            timeout=30,
        )
        try:
            bitmap = bitmap_path.read_bytes()
        except OSError as exc:
            raise ToolError("macOS could not create the visual-guard bitmap.") from exc
    return bmp_visual_signature(bitmap)


def visual_signature_change_ratio(left: Dict[str, Any], right: Dict[str, Any]) -> float:
    for key in ("width", "height", "step"):
        if left.get(key) != right.get(key):
            return 1.0
    left_samples = left.get("samples")
    right_samples = right.get("samples")
    if not isinstance(left_samples, bytes) or not isinstance(right_samples, bytes):
        return 1.0
    if len(left_samples) != len(right_samples) or len(left_samples) % 3:
        return 1.0
    sample_count = len(left_samples) // 3
    if sample_count == 0:
        return 1.0
    changed = 0
    for index in range(0, len(left_samples), 3):
        if any(
            abs(left_samples[index + channel] - right_samples[index + channel])
            > VISUAL_CHANNEL_DELTA
            for channel in range(3)
        ):
            changed += 1
    return changed / sample_count


def capture_ui_snapshot(
    *,
    activate: bool = True,
    max_width: int = DEFAULT_SCREENSHOT_WIDTH,
    wait_ms: int = 500,
    expected_window_id: Optional[int] = None,
) -> Tuple[Dict[str, Any], str]:
    global LAST_UI_SNAPSHOT
    require_macos()
    max_width = int(max(800, min(2560, max_width)))
    wait_ms = int(max(0, min(10000, wait_ms)))
    if activate:
        focus_resolve(launch=True)
    elif not resolve_process_running():
        raise ToolError("DaVinci Resolve is not running.")
    if wait_ms:
        time.sleep(wait_ms / 1000)
    if frontmost_application() != "Resolve":
        raise ToolError(
            "DaVinci Resolve is not frontmost, so the plugin refused to capture any window."
        )
    window = resolve_window_context()
    if expected_window_id is not None and int(window["window_id"]) != int(expected_window_id):
        raise ToolError("A different Resolve window became frontmost before capture.")
    raw_data = capture_window_png(int(window["window_id"]))
    if frontmost_application() != "Resolve":
        raise ToolError("Resolve lost focus during capture; the screenshot was discarded.")
    post_window = resolve_window_context()
    if not same_window(window, post_window):
        raise ToolError("The frontmost Resolve window changed during capture.")
    image_data = resize_png(raw_data, max_width)
    image_width, image_height = png_dimensions(image_data)
    snapshot_id = str(uuid.uuid4())
    metadata = {
        "snapshot_id": snapshot_id,
        "created_at_unix": time.time(),
        "resolve_running": resolve_process_running(),
        "frontmost_app": frontmost_application(),
        "window": clean_json(window),
        "image_width": image_width,
        "image_height": image_height,
        "coordinate_space": "Resolve window image pixels, origin at top-left",
        "max_width": max_width,
        "visual_guard": {
            "mode": "sampled-pixels",
            "sample_step": VISUAL_SAMPLE_STEP,
            "max_change_ratio": MAX_VISUAL_CHANGE_RATIO,
        },
    }
    LAST_UI_SNAPSHOT = dict(metadata)
    LAST_UI_SNAPSHOT["_raw_sha256"] = hashlib.sha256(raw_data).hexdigest()
    try:
        LAST_UI_SNAPSHOT["_visual_signature"] = png_visual_signature(raw_data)
    except ToolError:
        LAST_UI_SNAPSHOT["_visual_signature"] = None
    encoded = base64.b64encode(image_data).decode("ascii")
    return metadata, encoded


def same_window(left: Dict[str, Any], right: Dict[str, Any]) -> bool:
    if int(left.get("window_id", -1)) != int(right.get("window_id", -2)):
        return False
    for key in ("x", "y", "width", "height"):
        if abs(float(left.get(key, 0)) - float(right.get(key, 0))) > 1:
            return False
    return True


def validate_snapshot_point(snapshot: Dict[str, Any], x: float, y: float) -> None:
    if (
        x < 0
        or y < 0
        or x >= snapshot["image_width"]
        or y >= snapshot["image_height"]
    ):
        raise ToolError(
            f"Coordinates must stay within 0..{snapshot['image_width'] - 1} by "
            f"0..{snapshot['image_height'] - 1}."
        )


def consume_ui_snapshot(
    snapshot_id: str,
    points: Optional[Sequence[Tuple[float, float]]] = None,
) -> Dict[str, Any]:
    global LAST_UI_SNAPSHOT
    snapshot = LAST_UI_SNAPSHOT
    if snapshot is None:
        raise ToolError("Take resolve_ui_snapshot before sending a GUI action.")
    if snapshot_id != snapshot["snapshot_id"]:
        raise ToolError("That screenshot is no longer current. Take a fresh resolve_ui_snapshot.")
    age = time.time() - float(snapshot["created_at_unix"])
    if age > MAX_SNAPSHOT_AGE_SECONDS:
        LAST_UI_SNAPSHOT = None
        raise ToolError("That screenshot expired. Take a fresh resolve_ui_snapshot.")
    if not resolve_process_running():
        LAST_UI_SNAPSHOT = None
        raise ToolError("DaVinci Resolve is no longer running.")
    if frontmost_application() != "Resolve":
        LAST_UI_SNAPSHOT = None
        raise ToolError("Resolve lost focus after the screenshot. Take a fresh snapshot.")
    current_window = resolve_window_context()
    if not same_window(snapshot["window"], current_window):
        LAST_UI_SNAPSHOT = None
        raise ToolError("The Resolve window moved, resized, or changed. Take a fresh snapshot.")
    current_data = capture_window_png(int(current_window["window_id"]))
    current_hash = hashlib.sha256(current_data).hexdigest()
    visual_signature = snapshot.get("_visual_signature")
    if isinstance(visual_signature, dict):
        try:
            current_signature = png_visual_signature(current_data)
            change_ratio = visual_signature_change_ratio(visual_signature, current_signature)
        except ToolError:
            change_ratio = 1.0
        visual_changed = change_ratio > MAX_VISUAL_CHANGE_RATIO
    else:
        visual_changed = current_hash != snapshot.get("_raw_sha256")
    if visual_changed:
        LAST_UI_SNAPSHOT = None
        raise ToolError(
            "The visible Resolve window changed after the screenshot. Take a fresh snapshot "
            "before acting."
        )
    for x, y in points or []:
        validate_snapshot_point(snapshot, float(x), float(y))
    LAST_UI_SNAPSHOT = None
    return snapshot


def snapshot_to_screen(snapshot: Dict[str, Any], x: float, y: float) -> Tuple[int, int]:
    window = snapshot["window"]
    screen_x = round(
        float(window["x"])
        + (float(x) / snapshot["image_width"]) * float(window["width"])
    )
    screen_y = round(
        float(window["y"])
        + (float(y) / snapshot["image_height"]) * float(window["height"])
    )
    return screen_x, screen_y


def native_ui_helper_binary() -> Path:
    """Compile the fixed-operation CoreGraphics helper into a per-user temp cache."""
    require_macos()
    try:
        source_data = NATIVE_UI_HELPER_SOURCE.read_bytes()
    except OSError as exc:
        raise ToolError(
            f"Native pointer helper source is unavailable: {NATIVE_UI_HELPER_SOURCE}"
        ) from exc
    digest = hashlib.sha256(source_data).hexdigest()[:20]
    cache_dir = Path(tempfile.gettempdir()) / f"{SERVER_NAME}-native-ui-{os.getuid()}"
    try:
        cache_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(cache_dir, 0o700)
    except OSError as exc:
        raise ToolError("Could not prepare the native pointer helper cache.") from exc
    binary = cache_dir / f"resolve-ui-input-{digest}"
    if binary.is_file() and os.access(binary, os.X_OK):
        return binary
    temporary_binary = cache_dir / (
        f".{binary.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
    )
    try:
        run_process(
            [
                "/usr/bin/swiftc",
                "-O",
                "-framework",
                "AppKit",
                "-framework",
                "CoreGraphics",
                str(NATIVE_UI_HELPER_SOURCE),
                "-o",
                str(temporary_binary),
            ],
            timeout=90,
        )
        os.chmod(temporary_binary, 0o700)
        os.replace(temporary_binary, binary)
    except OSError as exc:
        raise ToolError("Could not install the compiled native pointer helper.") from exc
    finally:
        with contextlib.suppress(OSError):
            temporary_binary.unlink()
    return binary


def run_native_ui_input(operation: str, coordinates: Sequence[int], *, click_count: int = 1) -> None:
    """Run one allowlisted pointer action; no generic command or script is accepted."""
    if operation == "click":
        if len(coordinates) != 2 or click_count not in (1, 2):
            raise ToolError("Native click requires two coordinates and click count 1 or 2.")
        arguments = ["click", *[str(int(value)) for value in coordinates], str(click_count)]
    elif operation == "drag":
        if len(coordinates) != 4:
            raise ToolError("Native drag requires exactly four coordinates.")
        arguments = ["drag", *[str(int(value)) for value in coordinates]]
    else:
        raise ToolError("Native pointer operation must be click or drag.")
    run_process([str(native_ui_helper_binary()), *arguments], timeout=15)


def perform_ui_click(x: int, y: int, *, double_click: bool = False) -> None:
    run_native_ui_input("click", [x, y], click_count=2 if double_click else 1)


def ui_click(arguments: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    snapshot = consume_ui_snapshot(
        str(arguments.get("snapshot_id", "")),
        [
            (
                float(arguments.get("x", -1)),
                float(arguments.get("y", -1)),
            )
        ],
    )
    x, y = snapshot_to_screen(snapshot, float(arguments["x"]), float(arguments["y"]))
    double_click = arguments.get("double_click", False)
    perform_ui_click(x, y, double_click=bool(double_click))
    return capture_ui_snapshot(
        activate=False,
        max_width=int(snapshot["max_width"]),
        wait_ms=int(arguments.get("wait_ms", 500)),
    )


def ui_drag(arguments: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    snapshot = consume_ui_snapshot(
        str(arguments.get("snapshot_id", "")),
        [
            (
                float(arguments.get("start_x", -1)),
                float(arguments.get("start_y", -1)),
            ),
            (
                float(arguments.get("end_x", -1)),
                float(arguments.get("end_y", -1)),
            ),
        ],
    )
    start_x, start_y = snapshot_to_screen(
        snapshot,
        float(arguments["start_x"]),
        float(arguments["start_y"]),
    )
    end_x, end_y = snapshot_to_screen(
        snapshot,
        float(arguments["end_x"]),
        float(arguments["end_y"]),
    )
    run_native_ui_input("drag", [start_x, start_y, end_x, end_y])
    return capture_ui_snapshot(
        activate=False,
        max_width=int(snapshot["max_width"]),
        wait_ms=int(arguments.get("wait_ms", 500)),
    )


def ui_type(arguments: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    text_value = arguments.get("text")
    if not isinstance(text_value, str):
        raise ToolError("text must be a string.")
    if len(text_value) > 1000:
        raise ToolError("text must be 1000 characters or fewer.")
    clear_first = arguments.get("clear_first", False)
    snapshot = consume_ui_snapshot(str(arguments.get("snapshot_id", "")))
    perform_ui_type(text_value, clear_first=bool(clear_first))
    return capture_ui_snapshot(
        activate=False,
        max_width=int(snapshot["max_width"]),
        wait_ms=int(arguments.get("wait_ms", 500)),
    )


def perform_ui_type(text_value: str, *, clear_first: bool = False) -> None:
    script = """
on run argv
  set textValue to item 1 of argv
  set clearFirst to item 2 of argv is "true"
  tell application "System Events"
    if not (exists process "Resolve") then error "Resolve process is unavailable."
    tell process "Resolve"
      set frontmost to true
      if clearFirst then keystroke "a" using command down
      delay 0.1
      keystroke textValue
    end tell
  end tell
end run
"""
    run_applescript(script, [text_value, str(clear_first).lower()], timeout=20)


def ui_command(arguments: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    command_name = str(arguments.get("command", ""))
    if command_name not in UI_COMMANDS:
        raise ToolError(f"Unknown Resolve UI command: {command_name}")
    if command_name in DESTRUCTIVE_UI_COMMANDS and arguments.get("confirm") is not True:
        raise ToolError(f"{command_name} requires confirm true.")
    snapshot = consume_ui_snapshot(str(arguments.get("snapshot_id", "")))
    perform_ui_command(command_name)
    return capture_ui_snapshot(
        activate=False,
        max_width=int(snapshot["max_width"]),
        wait_ms=int(arguments.get("wait_ms", 500)),
    )


def perform_ui_command(command_name: str) -> None:
    if command_name not in UI_COMMANDS:
        raise ToolError(f"Unknown Resolve UI command: {command_name}")
    script = """
on run argv
  set commandName to item 1 of argv
  tell application "System Events"
    if not (exists process "Resolve") then error "Resolve process is unavailable."
    tell process "Resolve"
      set frontmost to true
      if commandName is "activate" then
      else if commandName is "save_project" then
        keystroke "s" using command down
      else if commandName is "undo" then
        keystroke "z" using command down
      else if commandName is "redo" then
        keystroke "z" using {command down, shift down}
      else if commandName is "play_pause" then
        keystroke space
      else if commandName is "stop" then
        keystroke "k"
      else if commandName is "mark_in" then
        keystroke "i"
      else if commandName is "mark_out" then
        keystroke "o"
      else if commandName is "add_marker" then
        keystroke "m"
      else if commandName is "blade_at_playhead" then
        keystroke "b" using command down
      else if commandName is "select_all" then
        keystroke "a" using command down
      else if commandName is "delete_selected" then
        key code 51
      else if commandName is "ripple_delete_selected" then
        key code 51 using shift down
      else if commandName is "escape" then
        key code 53
      else if commandName is "return" then
        key code 36
      else if commandName is "left" then
        key code 123
      else if commandName is "right" then
        key code 124
      else if commandName is "up" then
        key code 126
      else if commandName is "down" then
        key code 125
      end if
    end tell
  end tell
end run
"""
    run_applescript(script, [command_name], timeout=15)


def focused_ui_role() -> str:
    script = """
tell application "System Events"
  if not (exists process "Resolve") then error "Resolve process is unavailable."
  tell process "Resolve"
    set focusedElement to value of attribute "AXFocusedUIElement"
    return value of attribute "AXRole" of focusedElement
  end tell
end tell
"""
    return run_applescript(script, timeout=10).strip()


def validate_ui_batch_arguments(
    arguments: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], List[Tuple[float, float]]]:
    raw_actions = arguments.get("actions")
    if not isinstance(raw_actions, list) or not raw_actions:
        raise ToolError("actions must contain at least one batch action.")
    if len(raw_actions) > MAX_UI_BATCH_ACTIONS:
        raise ToolError(f"A Resolve UI batch can contain at most {MAX_UI_BATCH_ACTIONS} actions.")
    allowed_fields = {
        "click": {"kind", "x", "y", "double_click"},
        "type": {"kind", "text", "clear_first"},
        "command": {"kind", "command", "repeat"},
        "wait": {"kind", "wait_ms"},
    }
    actions: List[Dict[str, Any]] = []
    points: List[Tuple[float, float]] = []
    click_count = 0
    type_count = 0
    keypress_count = 0
    type_seen = False
    terminal_seen = False
    explicit_wait_ms = 0
    repeated_command_wait_ms = 0
    for index, raw_action in enumerate(raw_actions):
        if not isinstance(raw_action, dict):
            raise ToolError(f"Batch action {index} must be an object.")
        action = dict(raw_action)
        kind = str(action.get("kind", ""))
        if kind not in allowed_fields:
            raise ToolError(f"Unsupported batch action kind at index {index}: {kind}")
        unknown = sorted(set(action) - allowed_fields[kind])
        if unknown:
            raise ToolError(
                f"Batch action {index} has fields that do not apply to {kind}: "
                f"{', '.join(unknown)}."
            )
        if terminal_seen and kind != "wait":
            raise ToolError("A terminal batch command must be the last non-wait action.")
        if kind == "click":
            click_count += 1
            if click_count > 1 or index != 0:
                raise ToolError("A batch may contain one pointer click, and it must be first.")
            if "x" not in action or "y" not in action:
                raise ToolError("A click batch action requires x and y.")
            points.append((float(action["x"]), float(action["y"])))
        elif kind == "type":
            type_count += 1
            if type_count > 1:
                raise ToolError("A batch may contain at most one text-entry action.")
            if not isinstance(action.get("text"), str):
                raise ToolError("A type batch action requires text.")
            type_seen = True
        elif kind == "command":
            command_name = str(action.get("command", ""))
            if command_name not in UI_BATCH_COMMANDS:
                raise ToolError(f"Command {command_name} is not allowed in a UI batch.")
            repeat = int(action.get("repeat", 1))
            if repeat > 1 and command_name not in UI_BATCH_REPEATABLE_COMMANDS:
                raise ToolError("Only arrow-navigation commands may repeat inside a batch.")
            keypress_count += repeat
            if keypress_count > 20:
                raise ToolError("A batch may expand to at most 20 keyboard commands.")
            if type_seen and command_name not in UI_BATCH_TERMINAL_COMMANDS:
                raise ToolError("After typing, only one terminal command or waits may follow.")
            if command_name in UI_BATCH_TERMINAL_COMMANDS:
                terminal_seen = True
            repeated_command_wait_ms += max(0, repeat - 1) * int(
                arguments.get("step_wait_ms", 150)
            )
        else:
            if "wait_ms" not in action:
                raise ToolError("A wait batch action requires wait_ms.")
            explicit_wait_ms += int(action["wait_ms"])
        if type_seen and kind not in {"type", "command", "wait"}:
            raise ToolError("No pointer action may follow text entry in a batch.")
        actions.append(action)
    step_wait_ms = int(arguments.get("step_wait_ms", 150))
    final_wait_ms = int(arguments.get("final_wait_ms", 500))
    scheduled_wait_ms = (
        explicit_wait_ms
        + step_wait_ms * max(0, len(actions) - 1)
        + repeated_command_wait_ms
        + final_wait_ms
    )
    if scheduled_wait_ms > MAX_UI_BATCH_WAIT_MS:
        raise ToolError(
            f"The batch schedules {scheduled_wait_ms} ms of waiting; the limit is "
            f"{MAX_UI_BATCH_WAIT_MS} ms."
        )
    return actions, points


def ensure_ui_batch_context(
    baseline_window: Dict[str, Any], baseline_window_ids: Sequence[int]
) -> Dict[str, Any]:
    if not resolve_process_running():
        raise ToolError("Resolve stopped while the UI batch was running.")
    if frontmost_application() != "Resolve":
        raise ToolError("Resolve lost focus while the UI batch was running.")
    inventory = resolve_window_inventory()
    by_id = {int(window["window_id"]): window for window in inventory}
    baseline_id = int(baseline_window["window_id"])
    current = by_id.get(baseline_id)
    if current is None:
        raise ToolError("The Resolve window changed while the UI batch was running.")
    if not same_window(baseline_window, current):
        raise ToolError("The Resolve window moved or resized while the UI batch was running.")
    if not inventory or int(inventory[0]["window_id"]) != baseline_id:
        raise ToolError("A different Resolve window became frontmost during the UI batch.")
    if set(by_id) != {int(value) for value in baseline_window_ids}:
        raise ToolError("A Resolve dialog or additional window appeared during the UI batch.")
    return current


def ui_batch(arguments: Dict[str, Any]) -> Tuple[Dict[str, Any], str, bool]:
    actions, points = validate_ui_batch_arguments(arguments)
    snapshot = consume_ui_snapshot(str(arguments.get("snapshot_id", "")), points)
    baseline_window = dict(snapshot["window"])
    baseline_inventory = resolve_window_inventory()
    baseline_window_ids = [int(window["window_id"]) for window in baseline_inventory]
    if int(baseline_window["window_id"]) not in baseline_window_ids:
        raise ToolError("The referenced Resolve window is no longer available.")
    batch_id = str(uuid.uuid4())
    step_wait_ms = int(arguments.get("step_wait_ms", 150))
    completed_actions = 0
    completed_mutations = 0
    steps: List[Dict[str, Any]] = []
    stop_reason: Optional[str] = None
    active_step: Optional[Dict[str, Any]] = None
    try:
        for action_index, action in enumerate(actions):
            ensure_ui_batch_context(baseline_window, baseline_window_ids)
            kind = str(action["kind"])
            before_data = capture_window_png(int(baseline_window["window_id"]))
            before_hash = hashlib.sha256(before_data).hexdigest()
            mutation_count = 0
            step: Dict[str, Any] = {"action_index": action_index, "kind": kind}
            active_step = step
            if kind == "click":
                x, y = snapshot_to_screen(
                    snapshot,
                    float(action["x"]),
                    float(action["y"]),
                )
                perform_ui_click(x, y, double_click=bool(action.get("double_click", False)))
                mutation_count = 1
                completed_mutations += 1
            elif kind == "type":
                role = focused_ui_role()
                if role not in {"AXTextField", "AXTextArea", "AXComboBox"}:
                    raise ToolError(
                        "Resolve did not expose an editable focused control before text entry "
                        f"(focused role: {role or 'unknown'})."
                    )
                text_value = str(action["text"])
                perform_ui_type(text_value, clear_first=bool(action.get("clear_first", False)))
                mutation_count = 1
                completed_mutations += 1
                step["text_length"] = len(text_value)
                step["clear_first"] = bool(action.get("clear_first", False))
                step["focused_role"] = role
            elif kind == "command":
                command_name = str(action["command"])
                repeat = int(action.get("repeat", 1))
                step["command"] = command_name
                step["repeat"] = repeat
                for repeat_index in range(repeat):
                    if repeat_index:
                        ensure_ui_batch_context(baseline_window, baseline_window_ids)
                    perform_ui_command(command_name)
                    mutation_count += 1
                    completed_mutations += 1
                    if repeat_index + 1 < repeat and step_wait_ms:
                        time.sleep(step_wait_ms / 1000)
            else:
                wait_ms = int(action["wait_ms"])
                step["wait_ms"] = wait_ms
                if wait_ms:
                    time.sleep(wait_ms / 1000)
            if action_index + 1 < len(actions) and step_wait_ms and kind != "wait":
                time.sleep(step_wait_ms / 1000)
            ensure_ui_batch_context(baseline_window, baseline_window_ids)
            after_data = capture_window_png(int(baseline_window["window_id"]))
            after_hash = hashlib.sha256(after_data).hexdigest()
            step["mutation_count"] = mutation_count
            step["before_sha256"] = before_hash
            step["after_sha256"] = after_hash
            step["visual_changed"] = before_hash != after_hash
            steps.append(step)
            completed_actions += 1
            active_step = None
    except ToolError as exc:
        stop_reason = str(exc)
        if active_step is not None:
            active_step = dict(active_step)
            active_step["completed"] = False
            active_step["stop_reason"] = stop_reason
            active_step.setdefault("mutation_count", mutation_count)
            steps.append(active_step)
    final_wait_ms = int(arguments.get("final_wait_ms", 500))
    if final_wait_ms:
        time.sleep(final_wait_ms / 1000)
    is_error = stop_reason is not None
    try:
        if not is_error:
            ensure_ui_batch_context(baseline_window, baseline_window_ids)
        metadata, image_data = capture_ui_snapshot(
            activate=False,
            max_width=int(snapshot["max_width"]),
            wait_ms=0,
            expected_window_id=int(baseline_window["window_id"]),
        )
    except ToolError as exc:
        if stop_reason:
            raise ToolError(
                f"UI batch stopped after {completed_actions} actions: {stop_reason} "
                f"The final Resolve window could not be captured: {exc}"
            ) from exc
        raise
    metadata["batch"] = {
        "batch_id": batch_id,
        "source_snapshot_id": snapshot["snapshot_id"],
        "status": "stopped" if is_error else "completed",
        "attention_required": is_error,
        "completed_action_count": completed_actions,
        "completed_mutation_count": completed_mutations,
        "stopped_before_action": completed_actions if is_error else None,
        "stop_reason": stop_reason,
        "steps": steps,
    }
    return metadata, image_data, is_error


class ResolveBridge:
    def __init__(self) -> None:
        self.module: Any = None
        self.module_error: Optional[str] = None
        self.api_root: Optional[Path] = None
        self.library_path: Optional[Path] = None

    def _candidate_paths(self) -> Tuple[List[Path], List[Path]]:
        system = platform.system()
        api_roots: List[Path] = []
        libraries: List[Path] = []
        if os.environ.get("RESOLVE_SCRIPT_API"):
            api_roots.append(Path(os.environ["RESOLVE_SCRIPT_API"]))
        if os.environ.get("RESOLVE_SCRIPT_LIB"):
            libraries.append(Path(os.environ["RESOLVE_SCRIPT_LIB"]))
        if system == "Darwin":
            api_roots.append(
                Path(
                    "/Library/Application Support/Blackmagic Design/"
                    "DaVinci Resolve/Developer/Scripting"
                )
            )
            libraries.append(
                Path(
                    "/Applications/DaVinci Resolve/DaVinci Resolve.app/"
                    "Contents/Libraries/Fusion/fusionscript.so"
                )
            )
        elif system == "Windows":
            program_data = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData"))
            api_roots.append(
                program_data
                / "Blackmagic Design"
                / "DaVinci Resolve"
                / "Support"
                / "Developer"
                / "Scripting"
            )
            libraries.append(
                Path(
                    r"C:\Program Files\Blackmagic Design\DaVinci Resolve\fusionscript.dll"
                )
            )
        else:
            api_roots.extend(
                [
                    Path("/opt/resolve/Developer/Scripting"),
                    Path("/home/resolve/Developer/Scripting"),
                ]
            )
            libraries.extend(
                [
                    Path("/opt/resolve/libs/Fusion/fusionscript.so"),
                    Path("/home/resolve/libs/Fusion/fusionscript.so"),
                ]
            )
        return api_roots, libraries

    def load_module(self) -> Any:
        if self.module is not None:
            return self.module
        api_roots, libraries = self._candidate_paths()
        self.api_root = next((path for path in api_roots if path.exists()), api_roots[0] if api_roots else None)
        self.library_path = next(
            (path for path in libraries if path.exists()),
            libraries[0] if libraries else None,
        )
        if self.library_path and "RESOLVE_SCRIPT_LIB" not in os.environ:
            os.environ["RESOLVE_SCRIPT_LIB"] = str(self.library_path)
        if self.api_root:
            module_dir = self.api_root / "Modules"
            if str(module_dir) not in sys.path:
                sys.path.insert(0, str(module_dir))
        try:
            with contextlib.redirect_stdout(sys.stderr):
                self.module = importlib.import_module("DaVinciResolveScript")
            self.module_error = None
            return self.module
        except Exception as exc:
            self.module_error = f"{exc.__class__.__name__}: {exc}"
            raise ToolError(
                "The DaVinci Resolve scripting module could not be loaded. "
                f"Checked API root: {self.api_root}. Error: {self.module_error}"
            ) from exc

    def connect(self) -> Any:
        module = self.load_module()
        try:
            with contextlib.redirect_stdout(sys.stderr):
                resolve = module.scriptapp("Resolve")
        except Exception as exc:
            raise ToolError(f"Resolve scripting connection failed: {exc}") from exc
        if not resolve:
            raise ToolError(
                "The Resolve SDK is installed, but the running app did not accept an external "
                "scripting connection. Use GUI tools, or enable Local external scripting in a "
                "supported Resolve edition and restart Resolve."
            )
        return resolve

    def diagnostic(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "module_loaded": False,
            "connected": False,
            "api_root": None,
            "library_path": None,
        }
        try:
            self.load_module()
            payload["module_loaded"] = True
        except ToolError as exc:
            payload["error"] = str(exc)
            payload["api_root"] = str(self.api_root) if self.api_root else None
            payload["library_path"] = str(self.library_path) if self.library_path else None
            return payload
        payload["api_root"] = str(self.api_root) if self.api_root else None
        payload["library_path"] = str(self.library_path) if self.library_path else None
        try:
            resolve = self.connect()
        except ToolError as exc:
            payload["error"] = str(exc)
            return payload
        payload["connected"] = True
        payload["product"] = best_effort(resolve, "GetProductName")
        payload["version"] = clean_json(best_effort(resolve, "GetVersion"))
        payload["version_string"] = best_effort(resolve, "GetVersionString")
        payload["page"] = best_effort(resolve, "GetCurrentPage")
        manager = best_effort(resolve, "GetProjectManager")
        project = best_effort(manager, "GetCurrentProject") if manager else None
        payload["project"] = project_summary(project) if project else None
        timeline = best_effort(project, "GetCurrentTimeline") if project else None
        payload["timeline"] = timeline_identity(timeline) if timeline else None
        return payload


BRIDGE = ResolveBridge()


def best_effort(obj: Any, method: str, *args: Any, default: Any = None) -> Any:
    if obj is None:
        return default
    try:
        function = getattr(obj, method)
        return function(*args)
    except Exception:
        return default


def require_call(obj: Any, method: str, *args: Any) -> Any:
    if obj is None:
        raise ToolError(f"Cannot call {method}: required Resolve context is missing.")
    try:
        function = getattr(obj, method)
    except Exception as exc:
        raise ToolError(f"Resolve object does not expose {method}.") from exc
    try:
        result = function(*args)
    except Exception as exc:
        raise ToolError(f"Resolve {method} failed: {exc}") from exc
    return result


def require_success(result: Any, operation: str) -> Any:
    if result is False or result is None:
        raise ToolError(f"Resolve rejected {operation}.")
    return result


def native_context(require_project: bool = True, require_timeline: bool = False) -> Tuple[Any, Any, Any, Any]:
    resolve = BRIDGE.connect()
    manager = require_call(resolve, "GetProjectManager")
    project = require_call(manager, "GetCurrentProject")
    if require_project and not project:
        raise ToolError("No Resolve project is currently open.")
    timeline = require_call(project, "GetCurrentTimeline") if project else None
    if require_timeline and not timeline:
        raise ToolError("No Resolve timeline is currently selected.")
    return resolve, manager, project, timeline


def project_summary(project: Any) -> Dict[str, Any]:
    return {
        "id": best_effort(project, "GetUniqueId"),
        "name": best_effort(project, "GetName"),
        "timeline_count": best_effort(project, "GetTimelineCount", default=0),
    }


def timeline_identity(timeline: Any) -> Dict[str, Any]:
    return {
        "id": best_effort(timeline, "GetUniqueId"),
        "name": best_effort(timeline, "GetName"),
        "start_frame": best_effort(timeline, "GetStartFrame"),
        "end_frame": best_effort(timeline, "GetEndFrame"),
        "start_timecode": best_effort(timeline, "GetStartTimecode"),
        "current_timecode": best_effort(timeline, "GetCurrentTimecode"),
    }


def marker_list(target: Any) -> List[Dict[str, Any]]:
    raw = best_effort(target, "GetMarkers", default={}) or {}
    if not isinstance(raw, dict):
        return []
    markers: List[Dict[str, Any]] = []
    for frame, details in raw.items():
        entry = {"frame": float(frame)}
        if isinstance(details, dict):
            entry.update(clean_json(details))
        markers.append(entry)
    markers.sort(key=lambda marker: marker["frame"])
    return markers


def item_frame_value(item: Any, method: str) -> Any:
    value = best_effort(item, method, True)
    if value is None:
        value = best_effort(item, method)
    return value


def timeline_item_summary(
    item: Any,
    track_type: str,
    track_index: int,
    *,
    include_properties: bool = False,
    include_markers: bool = True,
) -> Dict[str, Any]:
    media_item = best_effort(item, "GetMediaPoolItem")
    linked_items = best_effort(item, "GetLinkedItems", default=[]) or []
    linked_item_ids = [
        item_id
        for linked in linked_items
        if (item_id := best_effort(linked, "GetUniqueId"))
    ]
    start = item_frame_value(item, "GetStart")
    end = item_frame_value(item, "GetEnd")
    duration = item_frame_value(item, "GetDuration")
    payload: Dict[str, Any] = {
        "id": best_effort(item, "GetUniqueId"),
        "name": best_effort(item, "GetName"),
        "track_type": track_type,
        "track_index": track_index,
        "start": start,
        "end": end,
        "duration": duration,
        "source_start": best_effort(item, "GetSourceStartFrame"),
        "source_end": best_effort(item, "GetSourceEndFrame"),
        "source_start_time": best_effort(item, "GetSourceStartTime"),
        "source_end_time": best_effort(item, "GetSourceEndTime"),
        "left_handle": item_frame_value(item, "GetLeftOffset"),
        "right_handle": item_frame_value(item, "GetRightOffset"),
        "enabled": best_effort(item, "GetClipEnabled"),
        "clip_color": best_effort(item, "GetClipColor"),
        "flags": clean_json(best_effort(item, "GetFlagList", default=[]) or []),
        "linked_item_ids": linked_item_ids,
        "fusion_comp_count": best_effort(item, "GetFusionCompCount", default=0),
        "fusion_comp_names": clean_json(
            best_effort(item, "GetFusionCompNameList", default=[]) or []
        ),
        "current_color_version": clean_json(
            best_effort(item, "GetCurrentVersion", default={}) or {}
        ),
        "media_pool_item_id": best_effort(media_item, "GetMediaId") if media_item else None,
    }
    if include_properties:
        payload["properties"] = clean_json(best_effort(item, "GetProperty", default={}) or {})
    if include_markers:
        payload["markers"] = marker_list(item)
    return payload


def iter_timeline_items(timeline: Any) -> Iterable[Tuple[Any, str, int]]:
    for track_type in ("video", "audio", "subtitle"):
        track_count = int(best_effort(timeline, "GetTrackCount", track_type, default=0) or 0)
        for track_index in range(1, track_count + 1):
            items = best_effort(
                timeline,
                "GetItemListInTrack",
                track_type,
                track_index,
                default=[],
            ) or []
            for item in items:
                yield item, track_type, track_index


def timeline_tracks(
    timeline: Any,
    *,
    include_properties: bool,
    include_markers: bool,
    max_items: int,
) -> Tuple[List[Dict[str, Any]], int, bool]:
    tracks: List[Dict[str, Any]] = []
    emitted = 0
    total = 0
    for track_type in ("video", "audio", "subtitle"):
        track_count = int(best_effort(timeline, "GetTrackCount", track_type, default=0) or 0)
        for track_index in range(1, track_count + 1):
            raw_items = best_effort(
                timeline,
                "GetItemListInTrack",
                track_type,
                track_index,
                default=[],
            ) or []
            total += len(raw_items)
            items: List[Dict[str, Any]] = []
            for item in raw_items:
                if emitted >= max_items:
                    continue
                items.append(
                    timeline_item_summary(
                        item,
                        track_type,
                        track_index,
                        include_properties=include_properties,
                        include_markers=include_markers,
                    )
                )
                emitted += 1
            tracks.append(
                {
                    "type": track_type,
                    "index": track_index,
                    "name": best_effort(timeline, "GetTrackName", track_type, track_index),
                    "subtype": (
                        best_effort(timeline, "GetTrackSubType", track_type, track_index)
                        if track_type == "audio"
                        else None
                    ),
                    "enabled": best_effort(
                        timeline,
                        "GetIsTrackEnabled",
                        track_type,
                        track_index,
                    ),
                    "locked": best_effort(
                        timeline,
                        "GetIsTrackLocked",
                        track_type,
                        track_index,
                    ),
                    "items": items,
                    "item_count": len(raw_items),
                }
            )
    return tracks, total, emitted < total


def media_item_summary(item: Any) -> Dict[str, Any]:
    properties = best_effort(item, "GetClipProperty", default={}) or {}
    return {
        "media_id": best_effort(item, "GetMediaId"),
        "unique_id": best_effort(item, "GetUniqueId"),
        "name": best_effort(item, "GetName"),
        "file_path": properties.get("File Path") if isinstance(properties, dict) else None,
        "duration": properties.get("Duration") if isinstance(properties, dict) else None,
        "type": properties.get("Type") if isinstance(properties, dict) else None,
    }


def media_pool_tree(root: Any, max_items: int) -> Tuple[Dict[str, Any], int, bool]:
    emitted = 0
    total = 0

    def visit(folder: Any, depth: int = 0) -> Dict[str, Any]:
        nonlocal emitted, total
        clips = best_effort(folder, "GetClipList", default=[]) or []
        total += len(clips)
        clip_entries: List[Dict[str, Any]] = []
        for clip in clips:
            if emitted >= max_items:
                continue
            clip_entries.append(media_item_summary(clip))
            emitted += 1
        children = best_effort(folder, "GetSubFolderList", default=[]) or []
        return {
            "id": best_effort(folder, "GetUniqueId"),
            "name": best_effort(folder, "GetName"),
            "clips": clip_entries,
            "clip_count": len(clips),
            "folders": [visit(child, depth + 1) for child in children] if depth < 32 else [],
        }

    tree = visit(root)
    return tree, total, emitted < total


def timeline_item_state_signature(item: Any, track_type: str, track_index: int) -> Dict[str, Any]:
    media_item = best_effort(item, "GetMediaPoolItem")
    return {
        "id": best_effort(item, "GetUniqueId"),
        "track_type": track_type,
        "track_index": track_index,
        "start": item_frame_value(item, "GetStart"),
        "end": item_frame_value(item, "GetEnd"),
        "source_start": best_effort(item, "GetSourceStartFrame"),
        "source_end": best_effort(item, "GetSourceEndFrame"),
        "name": best_effort(item, "GetName"),
        "enabled": best_effort(item, "GetClipEnabled"),
        "clip_color": best_effort(item, "GetClipColor"),
        "properties": clean_json(best_effort(item, "GetProperty", default={}) or {}),
        "markers": marker_list(item),
        "flags": clean_json(best_effort(item, "GetFlagList", default=[]) or []),
        "media_pool_item_id": best_effort(media_item, "GetMediaId") if media_item else None,
        "fusion_comp_names": clean_json(
            best_effort(item, "GetFusionCompNameList", default=[]) or []
        ),
    }


def timeline_signature(project: Any, timeline: Any) -> Dict[str, Any]:
    tracks = []
    items = []
    for track_type in ("video", "audio", "subtitle"):
        track_count = int(best_effort(timeline, "GetTrackCount", track_type, default=0) or 0)
        for track_index in range(1, track_count + 1):
            tracks.append(
                {
                    "type": track_type,
                    "index": track_index,
                    "name": best_effort(timeline, "GetTrackName", track_type, track_index),
                    "subtype": (
                        best_effort(timeline, "GetTrackSubType", track_type, track_index)
                        if track_type == "audio"
                        else None
                    ),
                    "enabled": best_effort(
                        timeline, "GetIsTrackEnabled", track_type, track_index
                    ),
                    "locked": best_effort(
                        timeline, "GetIsTrackLocked", track_type, track_index
                    ),
                }
            )
            for item in (
                best_effort(
                    timeline,
                    "GetItemListInTrack",
                    track_type,
                    track_index,
                    default=[],
                )
                or []
            ):
                items.append(timeline_item_state_signature(item, track_type, track_index))
    return {
        "project_id": best_effort(project, "GetUniqueId"),
        "timeline_id": best_effort(timeline, "GetUniqueId"),
        "tracks": tracks,
        "items": items,
        "markers": marker_list(timeline),
    }


def snapshot_hash(project: Any, timeline: Any) -> str:
    signature = timeline_signature(project, timeline)
    encoded = json.dumps(clean_json(signature), sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def native_snapshot(arguments: Dict[str, Any]) -> Dict[str, Any]:
    resolve, manager, project, timeline = native_context(require_project=True)
    include_media_pool = arguments.get("include_media_pool", True)
    include_properties = arguments.get("include_properties", False)
    include_markers = arguments.get("include_markers", True)
    max_items = int(arguments.get("max_items", 500))
    max_items = max(1, min(2000, max_items))

    timelines = []
    timeline_count = int(best_effort(project, "GetTimelineCount", default=0) or 0)
    current_id = best_effort(timeline, "GetUniqueId") if timeline else None
    for index in range(1, timeline_count + 1):
        candidate = best_effort(project, "GetTimelineByIndex", index)
        if candidate:
            identity = timeline_identity(candidate)
            identity["index"] = index
            identity["current"] = identity.get("id") == current_id
            timelines.append(identity)

    payload: Dict[str, Any] = {
        "product": best_effort(resolve, "GetProductName"),
        "version": clean_json(best_effort(resolve, "GetVersion")),
        "version_string": best_effort(resolve, "GetVersionString"),
        "page": best_effort(resolve, "GetCurrentPage"),
        "database": clean_json(best_effort(manager, "GetCurrentDatabase")),
        "project": project_summary(project),
        "timelines": timelines,
        "current_timeline": None,
    }
    if timeline:
        tracks, total_items, truncated = timeline_tracks(
            timeline,
            include_properties=include_properties,
            include_markers=include_markers,
            max_items=max_items,
        )
        current = timeline_identity(timeline)
        current["tracks"] = tracks
        current["item_count"] = total_items
        current["items_truncated"] = truncated
        if include_markers:
            current["markers"] = marker_list(timeline)
        payload["current_timeline"] = current
        payload["snapshot_hash"] = snapshot_hash(project, timeline)
    else:
        payload["snapshot_hash"] = None

    if include_media_pool:
        media_pool = require_call(project, "GetMediaPool")
        root = require_call(media_pool, "GetRootFolder")
        tree, total, truncated = media_pool_tree(root, max_items)
        payload["media_pool"] = {
            "root": tree,
            "clip_count": total,
            "clips_truncated": truncated,
        }
    return clean_json(payload)


def list_timelines(project: Any) -> List[Tuple[Any, Dict[str, Any]]]:
    result: List[Tuple[Any, Dict[str, Any]]] = []
    count = int(best_effort(project, "GetTimelineCount", default=0) or 0)
    current = best_effort(project, "GetCurrentTimeline")
    current_id = best_effort(current, "GetUniqueId") if current else None
    for index in range(1, count + 1):
        timeline = best_effort(project, "GetTimelineByIndex", index)
        if not timeline:
            continue
        identity = timeline_identity(timeline)
        identity["index"] = index
        identity["current"] = identity.get("id") == current_id
        result.append((timeline, identity))
    return result


def find_timeline(
    project: Any,
    *,
    timeline_id: Optional[str] = None,
    timeline_name: Optional[str] = None,
) -> Any:
    matches = []
    for timeline, identity in list_timelines(project):
        if timeline_id and identity.get("id") == timeline_id:
            matches.append(timeline)
        elif not timeline_id and timeline_name and identity.get("name") == timeline_name:
            matches.append(timeline)
    if not matches:
        selector = timeline_id or timeline_name or "<missing selector>"
        raise ToolError(f"No timeline matched {selector}.")
    if len(matches) > 1:
        raise ToolError("Timeline name is ambiguous; use timeline_id.")
    return matches[0]


def iter_media_items(folder: Any) -> Iterable[Any]:
    for clip in best_effort(folder, "GetClipList", default=[]) or []:
        yield clip
    for child in best_effort(folder, "GetSubFolderList", default=[]) or []:
        yield from iter_media_items(child)


def find_media_item(
    media_pool: Any,
    *,
    media_id: Optional[str] = None,
    name: Optional[str] = None,
) -> Any:
    root = require_call(media_pool, "GetRootFolder")
    matches = []
    for item in iter_media_items(root):
        if media_id and best_effort(item, "GetMediaId") == media_id:
            matches.append(item)
        elif not media_id and name and best_effort(item, "GetName") == name:
            matches.append(item)
    if not matches:
        selector = media_id or name or "<missing selector>"
        raise ToolError(f"No Media Pool item matched {selector}.")
    if len(matches) > 1:
        raise ToolError("Media Pool name is ambiguous; use media_id.")
    return matches[0]


def find_timeline_item(timeline: Any, item_id: str) -> Tuple[Any, str, int]:
    matches = [
        (item, track_type, track_index)
        for item, track_type, track_index in iter_timeline_items(timeline)
        if best_effort(item, "GetUniqueId") == item_id
    ]
    if not matches:
        raise ToolError(f"No current-timeline item matched ID {item_id}.")
    if len(matches) > 1:
        raise ToolError(f"Timeline item ID {item_id} was unexpectedly ambiguous.")
    return matches[0]


def find_or_create_bin(media_pool: Any, path_text: str, create_bin: bool) -> Any:
    root = require_call(media_pool, "GetRootFolder")
    parts = [part for part in path_text.replace("\\", "/").split("/") if part]
    root_name = best_effort(root, "GetName")
    if parts and parts[0] == root_name:
        parts = parts[1:]
    current = root
    for part in parts:
        matches = [
            child
            for child in (best_effort(current, "GetSubFolderList", default=[]) or [])
            if best_effort(child, "GetName") == part
        ]
        if len(matches) > 1:
            raise ToolError(f"Media Pool bin path is ambiguous at {part}.")
        if matches:
            current = matches[0]
            continue
        if not create_bin:
            raise ToolError(f"Media Pool bin does not exist: {path_text}")
        created = require_call(media_pool, "AddSubFolder", current, part)
        current = require_success(created, f"creating Media Pool bin {part}")
    return current


def native_project(arguments: Dict[str, Any]) -> Dict[str, Any]:
    operation = str(arguments.get("operation", ""))
    resolve = BRIDGE.connect()
    manager = require_call(resolve, "GetProjectManager")
    if operation == "list":
        current = best_effort(manager, "GetCurrentProject")
        return clean_json(
            {
                "folder": best_effort(manager, "GetCurrentFolder"),
                "projects": best_effort(manager, "GetProjectListInCurrentFolder", default=[]) or [],
                "current_project": project_summary(current) if current else None,
            }
        )
    if operation in {"load", "create"} and arguments.get("confirm_context_switch") is not True:
        raise ToolError(f"{operation} requires confirm_context_switch true.")
    project_name = arguments.get("project_name")
    if operation in {"load", "create"} and not isinstance(project_name, str):
        raise ToolError("project_name is required.")
    if operation == "load":
        project = require_success(
            require_call(manager, "LoadProject", project_name),
            f"loading project {project_name}",
        )
        return {"operation": operation, "project": project_summary(project)}
    if operation == "create":
        media_location = arguments.get("media_location")
        if media_location is not None:
            media_path = Path(str(media_location)).expanduser()
            if not media_path.is_absolute():
                raise ToolError("media_location must be an absolute path.")
            media_path.mkdir(parents=True, exist_ok=True)
            project = require_call(manager, "CreateProject", project_name, str(media_path))
        else:
            project = require_call(manager, "CreateProject", project_name)
        require_success(project, f"creating project {project_name}")
        return {"operation": operation, "project": project_summary(project)}
    if operation == "save":
        project = best_effort(manager, "GetCurrentProject")
        if not project:
            raise ToolError("No Resolve project is currently open.")
        require_success(require_call(manager, "SaveProject"), "saving the current project")
        return {"operation": operation, "project": project_summary(project), "saved": True}
    raise ToolError(f"Unsupported project operation: {operation}")


def native_import_media(arguments: Dict[str, Any]) -> Dict[str, Any]:
    _, _, project, _ = native_context(require_project=True)
    raw_paths = arguments.get("paths")
    if not isinstance(raw_paths, list) or not raw_paths:
        raise ToolError("paths must contain at least one absolute file or folder path.")
    paths: List[str] = []
    for raw_path in raw_paths:
        path = Path(str(raw_path)).expanduser()
        if not path.is_absolute():
            raise ToolError(f"Import path must be absolute: {raw_path}")
        if not path.exists():
            raise ToolError(f"Import path does not exist: {path}")
        paths.append(str(path.resolve()))
    media_pool = require_call(project, "GetMediaPool")
    previous_folder = best_effort(media_pool, "GetCurrentFolder")
    target_bin = arguments.get("target_bin")
    if target_bin:
        target_folder = find_or_create_bin(
            media_pool,
            str(target_bin),
            arguments.get("create_bin", False),
        )
        require_success(
            require_call(media_pool, "SetCurrentFolder", target_folder),
            f"selecting Media Pool bin {target_bin}",
        )
    try:
        imported = require_call(media_pool, "ImportMedia", paths)
        if not imported:
            raise ToolError("Resolve imported no media for the requested paths.")
        summaries = [media_item_summary(item) for item in imported]
    finally:
        if previous_folder:
            best_effort(media_pool, "SetCurrentFolder", previous_folder)
    return {
        "requested_paths": paths,
        "imported_count": len(summaries),
        "items": summaries,
    }


def native_timeline(arguments: Dict[str, Any]) -> Dict[str, Any]:
    operation = str(arguments.get("operation", ""))
    _, _, project, current_timeline = native_context(require_project=True)
    if operation == "list":
        return {"timelines": [identity for _, identity in list_timelines(project)]}
    media_pool = require_call(project, "GetMediaPool")
    if operation == "select":
        timeline = find_timeline(
            project,
            timeline_id=arguments.get("timeline_id"),
            timeline_name=arguments.get("timeline_name"),
        )
        require_success(
            require_call(project, "SetCurrentTimeline", timeline),
            "selecting the timeline",
        )
        return {"operation": operation, "timeline": timeline_identity(timeline)}
    if operation == "create":
        name = arguments.get("timeline_name")
        if not isinstance(name, str) or not name:
            raise ToolError("timeline_name is required.")
        timeline = require_success(
            require_call(media_pool, "CreateEmptyTimeline", name),
            f"creating timeline {name}",
        )
        if arguments.get("make_current", True):
            require_success(
                require_call(project, "SetCurrentTimeline", timeline),
                "making the new timeline current",
            )
        return {"operation": operation, "timeline": timeline_identity(timeline)}
    if operation == "duplicate":
        source = current_timeline
        if arguments.get("timeline_id"):
            source = find_timeline(project, timeline_id=arguments.get("timeline_id"))
        if not source:
            raise ToolError("No timeline is available to duplicate.")
        new_name = arguments.get("timeline_name")
        if new_name == best_effort(source, "GetName"):
            new_name = None
        timeline = (
            require_call(source, "DuplicateTimeline", new_name)
            if new_name
            else require_call(source, "DuplicateTimeline")
        )
        require_success(timeline, "duplicating the timeline")
        if arguments.get("make_current", True):
            require_success(
                require_call(project, "SetCurrentTimeline", timeline),
                "making the duplicate timeline current",
            )
        return {"operation": operation, "timeline": timeline_identity(timeline)}
    if operation == "append":
        timeline = current_timeline
        if arguments.get("timeline_id") or arguments.get("timeline_name"):
            timeline = find_timeline(
                project,
                timeline_id=arguments.get("timeline_id"),
                timeline_name=(
                    arguments.get("timeline_name")
                    if not arguments.get("timeline_id")
                    else None
                ),
            )
            require_success(
                require_call(project, "SetCurrentTimeline", timeline),
                "selecting the append target timeline",
            )
        if not timeline:
            raise ToolError("No current timeline is available.")
        raw_clips = arguments.get("clips")
        if not isinstance(raw_clips, list) or not raw_clips:
            raise ToolError("clips must contain at least one Media Pool selector.")
        clip_infos = []
        for selector in raw_clips:
            if not isinstance(selector, dict):
                raise ToolError("Each clip selector must be an object.")
            media_item = find_media_item(
                media_pool,
                media_id=selector.get("media_id"),
                name=selector.get("name") if not selector.get("media_id") else None,
            )
            info: Dict[str, Any] = {"mediaPoolItem": media_item}
            for source_key, api_key in (
                ("start_frame", "startFrame"),
                ("end_frame", "endFrame"),
                ("track_index", "trackIndex"),
                ("record_frame", "recordFrame"),
            ):
                if source_key in selector:
                    info[api_key] = selector[source_key]
            media_type = selector.get("media_type", "both")
            if media_type == "video":
                info["mediaType"] = 1
            elif media_type == "audio":
                info["mediaType"] = 2
            clip_infos.append(info)
        appended = require_call(media_pool, "AppendToTimeline", clip_infos)
        if not appended:
            raise ToolError("Resolve appended no clips to the timeline.")
        summaries = []
        for item in appended:
            track = best_effort(item, "GetTrackTypeAndIndex", default=[]) or []
            track_type = track[0] if len(track) > 0 else "unknown"
            track_index = int(track[1]) if len(track) > 1 else 0
            summaries.append(
                timeline_item_summary(
                    item,
                    track_type,
                    track_index,
                    include_properties=False,
                    include_markers=True,
                )
            )
        return {
            "operation": operation,
            "timeline": timeline_identity(timeline),
            "appended_count": len(summaries),
            "items": summaries,
        }
    raise ToolError(f"Unsupported timeline operation: {operation}")


def require_timeline_precondition(
    arguments: Dict[str, Any],
    project: Any,
    timeline: Any,
    operation: str,
    *,
    require_confirmation: bool = True,
) -> str:
    if require_confirmation and arguments.get("confirm") is not True:
        raise ToolError(f"{operation} requires confirm true.")
    current_hash = snapshot_hash(project, timeline)
    if arguments.get("expected_snapshot_hash") != current_hash:
        raise ToolError(
            "The timeline changed since the referenced snapshot. Take a fresh resolve_snapshot "
            f"before {operation}."
        )
    return current_hash


def track_summary(timeline: Any, track_type: str, track_index: int) -> Dict[str, Any]:
    track_count = int(best_effort(timeline, "GetTrackCount", track_type, default=0) or 0)
    if track_index < 1 or track_index > track_count:
        raise ToolError(
            f"{track_type} track {track_index} does not exist; current count is {track_count}."
        )
    return {
        "type": track_type,
        "index": track_index,
        "name": best_effort(timeline, "GetTrackName", track_type, track_index),
        "subtype": (
            best_effort(timeline, "GetTrackSubType", track_type, track_index)
            if track_type == "audio"
            else None
        ),
        "enabled": best_effort(timeline, "GetIsTrackEnabled", track_type, track_index),
        "locked": best_effort(timeline, "GetIsTrackLocked", track_type, track_index),
        "item_count": len(
            best_effort(
                timeline,
                "GetItemListInTrack",
                track_type,
                track_index,
                default=[],
            )
            or []
        ),
    }


def exact_timeline_items(
    timeline: Any, item_ids: Any, *, field_name: str = "item_ids"
) -> List[Tuple[Any, str, int]]:
    if not isinstance(item_ids, list) or not item_ids:
        raise ToolError(f"{field_name} must contain at least one exact timeline item ID.")
    return [find_timeline_item(timeline, str(item_id)) for item_id in item_ids]


def native_edit(arguments: Dict[str, Any]) -> Dict[str, Any]:
    operation = str(arguments.get("operation", ""))
    if operation == "create_subtitles":
        if arguments.get("confirm") is not True:
            raise ToolError(f"{operation.replace('_', ' ')} requires confirm true.")
    resolve, _, project, timeline = native_context(require_project=True, require_timeline=True)
    if operation == "set_playhead":
        timecode = arguments.get("timecode")
        if not isinstance(timecode, str) or not timecode:
            raise ToolError("timecode is required to set the playhead.")
        require_success(
            require_call(timeline, "SetCurrentTimecode", timecode),
            f"setting the playhead to {timecode}",
        )
        return {
            "operation": operation,
            "requested_timecode": timecode,
            "current_timecode": best_effort(timeline, "GetCurrentTimecode"),
            "timeline": timeline_identity(timeline),
        }
    if operation == "set_marks":
        if "mark_in" not in arguments or "mark_out" not in arguments:
            raise ToolError("mark_in and mark_out are required to set timeline marks.")
        mark_in = float(arguments["mark_in"])
        mark_out = float(arguments["mark_out"])
        if mark_out < mark_in:
            raise ToolError("mark_out must be greater than or equal to mark_in.")
        mark_type = str(arguments.get("mark_type", "all"))
        require_success(
            require_call(timeline, "SetMarkInOut", mark_in, mark_out, mark_type),
            "setting timeline marks",
        )
        return {
            "operation": operation,
            "mark_type": mark_type,
            "marks": clean_json(best_effort(timeline, "GetMarkInOut", default={}) or {}),
        }
    if operation == "clear_marks":
        mark_type = str(arguments.get("mark_type", "all"))
        require_success(
            require_call(timeline, "ClearMarkInOut", mark_type),
            "clearing timeline marks",
        )
        return {
            "operation": operation,
            "mark_type": mark_type,
            "marks": clean_json(best_effort(timeline, "GetMarkInOut", default={}) or {}),
        }
    if operation == "track_add":
        track_type = arguments.get("track_type")
        if track_type not in {"video", "audio", "subtitle"}:
            raise ToolError("track_type is required to add a track.")
        if "track_name" in arguments:
            raise ToolError(
                "track_add accepts one mutation only. Add the track first, then name it with "
                "track_update and a fresh snapshot hash."
            )
        previous_count = int(
            best_effort(timeline, "GetTrackCount", track_type, default=0) or 0
        )
        requested_index = arguments.get("track_index")
        if requested_index is not None:
            requested_index = int(requested_index)
            if previous_count == 0 or requested_index > previous_count:
                raise ToolError(
                    f"track_index must be between 1 and the current {track_type} track count "
                    f"({previous_count}); omit it to append."
                )
        options: Dict[str, Any] = {}
        if track_type == "audio":
            options["audioType"] = str(arguments.get("track_subtype", "mono"))
        if requested_index is not None:
            options["index"] = requested_index
        result = (
            require_call(timeline, "AddTrack", track_type, options)
            if options
            else require_call(timeline, "AddTrack", track_type)
        )
        require_success(result, f"adding a {track_type} track")
        current_count = int(
            best_effort(timeline, "GetTrackCount", track_type, default=0) or 0
        )
        if current_count != previous_count + 1:
            raise ToolError(
                f"Resolve reported success adding the track, but the count changed from "
                f"{previous_count} to {current_count}. Inspect the timeline before retrying."
            )
        track_index = requested_index if requested_index is not None else current_count
        return {"operation": operation, "track": track_summary(timeline, track_type, track_index)}
    if operation == "track_update":
        require_timeline_precondition(
            arguments,
            project,
            timeline,
            "updating a track",
            require_confirmation=False,
        )
        track_type = arguments.get("track_type")
        track_index = arguments.get("track_index")
        if track_type not in {"video", "audio", "subtitle"} or not isinstance(track_index, int):
            raise ToolError("track_type and track_index are required to update a track.")
        track_summary(timeline, track_type, track_index)
        requested = [key for key in ("track_name", "enabled", "locked") if key in arguments]
        if len(requested) != 1:
            raise ToolError(
                "track_update requires exactly one of track_name, enabled, or locked. "
                "Take a fresh snapshot between track mutations."
            )
        if "track_name" in arguments:
            require_success(
                require_call(
                    timeline,
                    "SetTrackName",
                    track_type,
                    track_index,
                    arguments["track_name"],
                ),
                "renaming the track",
            )
        if "enabled" in arguments:
            require_success(
                require_call(
                    timeline,
                    "SetTrackEnable",
                    track_type,
                    track_index,
                    arguments["enabled"],
                ),
                "changing track enabled state",
            )
        if "locked" in arguments:
            require_success(
                require_call(
                    timeline,
                    "SetTrackLock",
                    track_type,
                    track_index,
                    arguments["locked"],
                ),
                "changing track lock state",
            )
        return {"operation": operation, "track": track_summary(timeline, track_type, track_index)}
    if operation == "link_items":
        resolved = exact_timeline_items(timeline, arguments.get("item_ids"))
        if not isinstance(arguments.get("linked"), bool):
            raise ToolError("linked is required for link_items.")
        items = [entry[0] for entry in resolved]
        require_success(
            require_call(timeline, "SetClipsLinked", items, arguments["linked"]),
            "changing timeline item linking",
        )
        return {
            "operation": operation,
            "linked": arguments["linked"],
            "items": [
                timeline_item_summary(item, track_type, track_index)
                for item, track_type, track_index in resolved
            ],
            "snapshot_hash": snapshot_hash(project, timeline),
        }
    if operation in {"compound_clip", "fusion_clip"}:
        resolved = exact_timeline_items(timeline, arguments.get("item_ids"))
        items = [entry[0] for entry in resolved]
        if operation == "compound_clip":
            clip_info = {"name": arguments["name"]} if arguments.get("name") else None
            created = (
                require_call(timeline, "CreateCompoundClip", items, clip_info)
                if clip_info
                else require_call(timeline, "CreateCompoundClip", items)
            )
        else:
            created = require_call(timeline, "CreateFusionClip", items)
        require_success(created, f"creating a {operation.replace('_', ' ')}")
        track = best_effort(created, "GetTrackTypeAndIndex", default=[]) or []
        track_type = str(track[0]) if len(track) > 0 else "video"
        track_index = int(track[1]) if len(track) > 1 else 1
        return {
            "operation": operation,
            "created_item": timeline_item_summary(created, track_type, track_index),
            "source_item_ids": list(arguments["item_ids"]),
            "snapshot_hash": snapshot_hash(project, timeline),
        }
    if operation == "insert_template":
        insert_type = arguments.get("insert_type")
        if insert_type not in INSERT_TEMPLATE_METHODS:
            raise ToolError("insert_type is required to insert a title or generator.")
        method = INSERT_TEMPLATE_METHODS[str(insert_type)]
        template_name = arguments.get("template_name")
        if insert_type != "fusion_composition" and (
            not isinstance(template_name, str) or not template_name
        ):
            raise ToolError("template_name is required for this insert_type.")
        requested_timecode = arguments.get("timecode")
        previous_timecode = best_effort(timeline, "GetCurrentTimecode")
        if arguments.get("timecode"):
            require_success(
                require_call(timeline, "SetCurrentTimecode", arguments["timecode"]),
                "positioning the playhead before template insertion",
            )
        try:
            if insert_type == "fusion_composition":
                created = require_call(timeline, method)
            else:
                created = require_call(timeline, method, template_name)
            require_success(created, f"inserting {insert_type}")
        except ToolError as exc:
            restored = False
            if requested_timecode and previous_timecode:
                restored = bool(
                    best_effort(timeline, "SetCurrentTimecode", previous_timecode, default=False)
                )
            restore_note = (
                "The previous playhead timecode was restored."
                if restored
                else "Verify the playhead before retrying."
            )
            raise ToolError(f"{exc} {restore_note}") from exc
        track = best_effort(created, "GetTrackTypeAndIndex", default=[]) or []
        track_type = str(track[0]) if len(track) > 0 else "video"
        track_index = int(track[1]) if len(track) > 1 else 1
        return {
            "operation": operation,
            "insert_type": insert_type,
            "created_item": timeline_item_summary(created, track_type, track_index),
            "snapshot_hash": snapshot_hash(project, timeline),
        }
    if operation == "create_subtitles":
        require_timeline_precondition(arguments, project, timeline, "creating subtitles")
        raw_settings = arguments.get("subtitle_settings", {})
        if not isinstance(raw_settings, dict):
            raise ToolError("subtitle_settings must be an object.")
        settings: Dict[Any, Any] = {}
        if "language" in raw_settings:
            settings[resolve_constant(resolve, "SUBTITLE_LANGUAGE")] = resolve_constant(
                resolve, AUTO_CAPTION_LANGUAGES[str(raw_settings["language"])]
            )
        if "preset" in raw_settings:
            settings[resolve_constant(resolve, "SUBTITLE_CAPTION_PRESET")] = resolve_constant(
                resolve, AUTO_CAPTION_PRESETS[str(raw_settings["preset"])]
            )
        if "characters_per_line" in raw_settings:
            settings[resolve_constant(resolve, "SUBTITLE_CHARS_PER_LINE")] = int(
                raw_settings["characters_per_line"]
            )
        if "line_break" in raw_settings:
            settings[resolve_constant(resolve, "SUBTITLE_LINE_BREAK")] = resolve_constant(
                resolve, AUTO_CAPTION_LINE_BREAKS[str(raw_settings["line_break"])]
            )
        if "gap" in raw_settings:
            settings[resolve_constant(resolve, "SUBTITLE_GAP")] = int(raw_settings["gap"])
        require_success(
            require_call(timeline, "CreateSubtitlesFromAudio", settings),
            "creating subtitles from timeline audio",
        )
        return {
            "operation": operation,
            "subtitle_track_count": best_effort(
                timeline, "GetTrackCount", "subtitle", default=0
            ),
            "snapshot_hash": snapshot_hash(project, timeline),
        }
    raise ToolError(f"Unsupported edit operation: {operation}")


def color_graph_summary(graph: Any) -> Dict[str, Any]:
    node_count = int(best_effort(graph, "GetNumNodes", default=0) or 0)
    nodes = []
    for node_index in range(1, node_count + 1):
        nodes.append(
            {
                "index": node_index,
                "label": best_effort(graph, "GetNodeLabel", node_index),
                "lut": best_effort(graph, "GetLUT", node_index),
                "tools": clean_json(
                    best_effort(graph, "GetToolsInNode", node_index, default=[]) or []
                ),
                "cache_mode": clean_json(
                    best_effort(graph, "GetNodeCacheMode", node_index)
                ),
            }
        )
    return {"node_count": node_count, "nodes": nodes}


def require_color_node(graph: Any, node_index: Any) -> int:
    if not isinstance(node_index, int):
        raise ToolError("node_index is required for this color operation.")
    node_count = int(best_effort(graph, "GetNumNodes", default=0) or 0)
    if node_index < 1 or node_index > node_count:
        raise ToolError(f"Color node {node_index} does not exist; current count is {node_count}.")
    return node_index


def color_item_state(item: Any, track_type: str, track_index: int) -> Dict[str, Any]:
    graph = require_call(item, "GetNodeGraph")
    return {
        "item": timeline_item_summary(item, track_type, track_index),
        "current_version": clean_json(best_effort(item, "GetCurrentVersion", default={}) or {}),
        "local_versions": clean_json(
            best_effort(item, "GetVersionNameList", 0, default=[]) or []
        ),
        "remote_versions": clean_json(
            best_effort(item, "GetVersionNameList", 1, default=[]) or []
        ),
        "graph": color_graph_summary(graph),
    }


def native_color(arguments: Dict[str, Any]) -> Dict[str, Any]:
    operation = str(arguments.get("operation", ""))
    _, _, project, timeline = native_context(require_project=True, require_timeline=True)
    item_id = arguments.get("item_id")
    if not isinstance(item_id, str) or not item_id:
        raise ToolError("item_id is required for color operations.")
    item, track_type, track_index = find_timeline_item(timeline, item_id)
    if track_type != "video":
        raise ToolError("Color operations require a video timeline item.")
    if operation == "inspect":
        return {"operation": operation, **color_item_state(item, track_type, track_index)}
    graph = require_call(item, "GetNodeGraph")
    if operation == "set_lut":
        node_index = require_color_node(graph, arguments.get("node_index"))
        lut_path = arguments.get("lut_path")
        if not isinstance(lut_path, str) or not lut_path:
            raise ToolError("lut_path is required to set a LUT.")
        expanded = Path(lut_path).expanduser()
        if expanded.is_absolute():
            if not expanded.is_file():
                raise ToolError(f"LUT file does not exist: {expanded}")
            lut_path = str(expanded.resolve())
        require_success(
            require_call(graph, "SetLUT", node_index, lut_path),
            f"setting LUT on node {node_index}",
        )
    elif operation == "set_cdl":
        node_index = require_color_node(graph, arguments.get("node_index"))
        required = ("slope", "offset", "power", "saturation")
        missing = [key for key in required if key not in arguments]
        if missing:
            raise ToolError(f"set_cdl requires: {', '.join(required)}.")
        cdl = {
            "NodeIndex": str(node_index),
            "Slope": " ".join(str(value) for value in arguments["slope"]),
            "Offset": " ".join(str(value) for value in arguments["offset"]),
            "Power": " ".join(str(value) for value in arguments["power"]),
            "Saturation": str(arguments["saturation"]),
        }
        require_success(require_call(item, "SetCDL", cdl), "setting the clip CDL")
    elif operation == "apply_drx":
        drx_path = Path(str(arguments.get("drx_path", ""))).expanduser()
        if not drx_path.is_absolute() or not drx_path.is_file():
            raise ToolError("drx_path must be an existing absolute .drx file.")
        if drx_path.suffix.lower() != ".drx":
            raise ToolError("drx_path must end in .drx.")
        grade_mode = str(arguments.get("grade_mode", "no_keyframes"))
        require_success(
            require_call(
                graph,
                "ApplyGradeFromDRX",
                str(drx_path.resolve()),
                COLOR_GRADE_MODES[grade_mode],
            ),
            "applying the DRX grade",
        )
    elif operation == "set_node_enabled":
        node_index = require_color_node(graph, arguments.get("node_index"))
        if not isinstance(arguments.get("enabled"), bool):
            raise ToolError("enabled is required to change a color node state.")
        require_success(
            require_call(graph, "SetNodeEnabled", node_index, arguments["enabled"]),
            "changing color node enabled state",
        )
    elif operation == "copy_grades":
        targets = exact_timeline_items(
            timeline,
            arguments.get("target_item_ids"),
            field_name="target_item_ids",
        )
        if any(best_effort(target[0], "GetUniqueId") == item_id for target in targets):
            raise ToolError("target_item_ids must not include the source item_id.")
        require_success(
            require_call(item, "CopyGrades", [target[0] for target in targets]),
            "copying the source grade",
        )
        return {
            "operation": operation,
            "source_item_id": item_id,
            "target_items": [
                color_item_state(target, target_type, target_index)
                for target, target_type, target_index in targets
            ],
            "snapshot_hash": snapshot_hash(project, timeline),
        }
    elif operation.startswith("version_"):
        version_type_name = str(arguments.get("version_type", "local"))
        version_type = 0 if version_type_name == "local" else 1
        version_name = arguments.get("version_name")
        if not isinstance(version_name, str) or not version_name:
            raise ToolError("version_name is required for color-version operations.")
        if operation == "version_add":
            require_success(
                require_call(item, "AddVersion", version_name, version_type),
                "adding the color version",
            )
        elif operation == "version_load":
            require_success(
                require_call(item, "LoadVersionByName", version_name, version_type),
                "loading the color version",
            )
        elif operation == "version_rename":
            new_name = arguments.get("new_version_name")
            if not isinstance(new_name, str) or not new_name:
                raise ToolError("new_version_name is required to rename a color version.")
            require_success(
                require_call(
                    item,
                    "RenameVersionByName",
                    version_name,
                    new_name,
                    version_type,
                ),
                "renaming the color version",
            )
        else:
            raise ToolError(f"Unsupported color operation: {operation}")
    else:
        raise ToolError(f"Unsupported color operation: {operation}")
    return {
        "operation": operation,
        **color_item_state(item, track_type, track_index),
        "snapshot_hash": snapshot_hash(project, timeline),
    }


def resolve_constant(resolve: Any, name: str) -> Any:
    try:
        return getattr(resolve, name)
    except Exception as exc:
        raise ToolError(f"This Resolve build does not expose the required constant {name}.") from exc


def native_audio(arguments: Dict[str, Any]) -> Dict[str, Any]:
    operation = str(arguments.get("operation", ""))
    if operation == "auto_sync":
        if arguments.get("confirm") is not True:
            raise ToolError(f"{operation.replace('_', ' ')} requires confirm true.")
    resolve, _, project, timeline = native_context(
        require_project=True,
        require_timeline=operation != "auto_sync",
    )
    presets = clean_json(best_effort(resolve, "GetFairlightPresets", default=[]) or [])
    if operation == "inspect":
        audio_tracks = []
        track_count = int(best_effort(timeline, "GetTrackCount", "audio", default=0) or 0)
        for track_index in range(1, track_count + 1):
            entry = track_summary(timeline, "audio", track_index)
            entry["voice_isolation"] = clean_json(
                best_effort(timeline, "GetVoiceIsolationState", track_index, default={}) or {}
            )
            audio_tracks.append(entry)
        payload: Dict[str, Any] = {
            "operation": operation,
            "page": best_effort(resolve, "GetCurrentPage"),
            "fairlight_presets": presets,
            "tracks": audio_tracks,
        }
        if arguments.get("item_id"):
            item, track_type, track_index = find_timeline_item(timeline, arguments["item_id"])
            payload["item"] = timeline_item_summary(item, track_type, track_index)
            payload["item_voice_isolation"] = clean_json(
                best_effort(item, "GetVoiceIsolationState", default={}) or {}
            )
            payload["source_audio_mapping"] = best_effort(
                item, "GetSourceAudioChannelMapping"
            )
        return payload
    if operation == "set_voice_isolation":
        if not isinstance(arguments.get("enabled"), bool) or not isinstance(
            arguments.get("amount"), int
        ):
            raise ToolError("enabled and amount are required for voice isolation.")
        has_item = isinstance(arguments.get("item_id"), str)
        has_track = isinstance(arguments.get("track_index"), int)
        if has_item == has_track:
            raise ToolError("Specify exactly one of item_id or track_index.")
        state = {"isEnabled": arguments["enabled"], "amount": arguments["amount"]}
        if has_item:
            item, track_type, track_index = find_timeline_item(timeline, arguments["item_id"])
            require_success(
                require_call(item, "SetVoiceIsolationState", state),
                "setting timeline item voice isolation",
            )
            return {
                "operation": operation,
                "item": timeline_item_summary(item, track_type, track_index),
                "voice_isolation": clean_json(
                    best_effort(item, "GetVoiceIsolationState", default={}) or {}
                ),
                "snapshot_hash": snapshot_hash(project, timeline),
            }
        track_index = int(arguments["track_index"])
        track_summary(timeline, "audio", track_index)
        require_success(
            require_call(timeline, "SetVoiceIsolationState", track_index, state),
            "setting audio track voice isolation",
        )
        return {
            "operation": operation,
            "track": track_summary(timeline, "audio", track_index),
            "voice_isolation": clean_json(
                best_effort(timeline, "GetVoiceIsolationState", track_index, default={}) or {}
            ),
            "snapshot_hash": snapshot_hash(project, timeline),
        }
    if operation == "auto_sync":
        if arguments.get("confirm") is not True:
            raise ToolError("Auto-syncing Media Pool audio requires confirm true.")
        media_ids = arguments.get("media_ids")
        if not isinstance(media_ids, list) or len(media_ids) < 2:
            raise ToolError("media_ids must contain at least two exact Media Pool IDs.")
        media_pool = require_call(project, "GetMediaPool")
        media_items = [find_media_item(media_pool, media_id=value) for value in media_ids]
        media_types = []
        for media_item in media_items:
            properties = best_effort(media_item, "GetClipProperty", default={}) or {}
            media_type = properties.get("Type") if isinstance(properties, dict) else None
            media_types.append(str(media_type or "").lower())
        has_video = any("video" in media_type for media_type in media_types)
        has_audio_clip = any(
            "audio" in media_type and "video" not in media_type
            for media_type in media_types
        )
        if not has_video or not has_audio_clip:
            raise ToolError(
                "auto_sync requires at least one video Media Pool item and one separate audio item."
            )
        sync_mode = str(arguments.get("sync_mode", "timecode"))
        settings = {
            resolve_constant(resolve, "AUDIO_SYNC_MODE"): resolve_constant(
                resolve,
                "AUDIO_SYNC_WAVEFORM" if sync_mode == "waveform" else "AUDIO_SYNC_TIMECODE",
            ),
            resolve_constant(resolve, "AUDIO_SYNC_RETAIN_EMBEDDED_AUDIO"): bool(
                arguments.get("retain_embedded_audio", False)
            ),
            resolve_constant(resolve, "AUDIO_SYNC_RETAIN_VIDEO_METADATA"): bool(
                arguments.get("retain_video_metadata", False)
            ),
        }
        if "channel" in arguments:
            channel = int(arguments["channel"])
            if channel == 0 or channel < -2:
                raise ToolError("channel must be -2 (mix), -1 (automatic), or a positive offset.")
            if channel == -1:
                channel = resolve_constant(resolve, "AUDIO_SYNC_CHANNEL_AUTOMATIC")
            elif channel == -2:
                channel = resolve_constant(resolve, "AUDIO_SYNC_CHANNEL_MIX")
            settings[resolve_constant(resolve, "AUDIO_SYNC_CHANNEL_NUMBER")] = channel
        require_success(
            require_call(media_pool, "AutoSyncAudio", media_items, settings),
            "auto-syncing Media Pool audio",
        )
        return {
            "operation": operation,
            "media_ids": list(media_ids),
            "sync_mode": sync_mode,
        }
    raise ToolError(f"Unsupported audio operation: {operation}")


def fusion_item_state(item: Any, track_type: str, track_index: int) -> Dict[str, Any]:
    return {
        "item": timeline_item_summary(item, track_type, track_index),
        "comp_count": int(best_effort(item, "GetFusionCompCount", default=0) or 0),
        "comp_names": clean_json(
            best_effort(item, "GetFusionCompNameList", default=[]) or []
        ),
    }


def native_fusion(arguments: Dict[str, Any]) -> Dict[str, Any]:
    operation = str(arguments.get("operation", ""))
    _, _, project, timeline = native_context(require_project=True, require_timeline=True)
    item_id = arguments.get("item_id")
    if not isinstance(item_id, str) or not item_id:
        raise ToolError("item_id is required for Fusion operations.")
    item, track_type, track_index = find_timeline_item(timeline, item_id)
    if operation == "inspect":
        return {"operation": operation, **fusion_item_state(item, track_type, track_index)}
    if operation == "add":
        require_success(require_call(item, "AddFusionComp"), "adding a Fusion composition")
    elif operation == "import":
        path = Path(str(arguments.get("path", ""))).expanduser()
        if not path.is_absolute() or not path.is_file():
            raise ToolError("path must be an existing absolute Fusion composition file.")
        require_success(
            require_call(item, "ImportFusionComp", str(path.resolve())),
            "importing the Fusion composition",
        )
    elif operation == "export":
        path = Path(str(arguments.get("path", ""))).expanduser()
        if not path.is_absolute():
            raise ToolError("Fusion export path must be absolute.")
        path = path.resolve()
        comp_index = arguments.get("comp_index")
        if not isinstance(comp_index, int):
            raise ToolError("comp_index is required to export a Fusion composition.")
        comp_count = int(best_effort(item, "GetFusionCompCount", default=0) or 0)
        if comp_index < 1 or comp_index > comp_count:
            raise ToolError(f"Fusion composition {comp_index} does not exist; count is {comp_count}.")
        if path.exists() and arguments.get("confirm_overwrite") is not True:
            raise ToolError(f"Fusion export path already exists: {path}")
        created_directories: List[Path] = []
        if not path.parent.exists():
            if arguments.get("create_parent") is not True:
                raise ToolError(f"Fusion export parent directory does not exist: {path.parent}")
            cursor = path.parent
            while not cursor.exists():
                created_directories.append(cursor)
                cursor = cursor.parent
            path.parent.mkdir(parents=True, exist_ok=True)
        try:
            require_success(
                require_call(item, "ExportFusionComp", str(path), comp_index),
                "exporting the Fusion composition",
            )
        except ToolError:
            for directory in created_directories:
                try:
                    directory.rmdir()
                except OSError:
                    pass
            raise
        return {
            "operation": operation,
            "path": str(path),
            "exists": path.exists(),
            **fusion_item_state(item, track_type, track_index),
        }
    elif operation == "load":
        comp_name = arguments.get("comp_name")
        if not isinstance(comp_name, str) or not comp_name:
            raise ToolError("comp_name is required to load a Fusion composition.")
        require_success(
            require_call(item, "LoadFusionCompByName", comp_name),
            "loading the Fusion composition",
        )
    elif operation == "rename":
        comp_name = arguments.get("comp_name")
        new_name = arguments.get("new_name")
        if not isinstance(comp_name, str) or not isinstance(new_name, str):
            raise ToolError("comp_name and new_name are required to rename a composition.")
        require_success(
            require_call(item, "RenameFusionCompByName", comp_name, new_name),
            "renaming the Fusion composition",
        )
    else:
        raise ToolError(f"Unsupported Fusion operation: {operation}")
    return {
        "operation": operation,
        **fusion_item_state(item, track_type, track_index),
        "snapshot_hash": snapshot_hash(project, timeline),
    }


def native_update_items(arguments: Dict[str, Any]) -> Dict[str, Any]:
    _, _, project, timeline = native_context(require_project=True, require_timeline=True)
    raw_items = arguments.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        raise ToolError("items must contain at least one item update.")
    prepared = []
    for update in raw_items:
        if not isinstance(update, dict) or not isinstance(update.get("item_id"), str):
            raise ToolError("Each update requires item_id.")
        item, track_type, track_index = find_timeline_item(timeline, update["item_id"])
        properties = update.get("properties", {})
        if not isinstance(properties, dict):
            raise ToolError("properties must be an object.")
        unknown = sorted(set(properties) - ITEM_PROPERTY_KEYS)
        if unknown:
            raise ToolError(f"Unsupported Inspector properties: {', '.join(unknown)}")
        prepared.append((update, item, track_type, track_index, properties))

    updated = []
    applied_steps: List[str] = []
    try:
        for update, item, track_type, track_index, properties in prepared:
            item_id = update["item_id"]
            if "name" in update:
                require_success(
                    require_call(item, "SetName", update["name"]),
                    "renaming timeline item",
                )
                applied_steps.append(f"{item_id}:name")
            if "enabled" in update:
                require_success(
                    require_call(item, "SetClipEnabled", update["enabled"]),
                    "changing timeline item enabled state",
                )
                applied_steps.append(f"{item_id}:enabled")
            if "clip_color" in update:
                require_success(
                    require_call(item, "SetClipColor", update["clip_color"]),
                    "changing timeline item color",
                )
                applied_steps.append(f"{item_id}:clip_color")
            for key, value in properties.items():
                require_success(
                    require_call(item, "SetProperty", key, value),
                    f"setting {key} on timeline item",
                )
                applied_steps.append(f"{item_id}:{key}")
            updated.append(
                timeline_item_summary(
                    item,
                    track_type,
                    track_index,
                    include_properties=bool(properties),
                    include_markers=True,
                )
            )
    except ToolError as exc:
        post_hash = snapshot_hash(project, timeline)
        raise ToolError(
            f"{exc} Partial changes before failure: {applied_steps or ['none']}. "
            f"Current snapshot hash: {post_hash}."
        ) from exc
    return {"updated_count": len(updated), "items": updated}


def marker_target(timeline: Any, arguments: Dict[str, Any]) -> Any:
    target_type = arguments.get("target", "timeline")
    if target_type == "timeline":
        return timeline
    item_id = arguments.get("item_id")
    if not isinstance(item_id, str):
        raise ToolError("item_id is required when target is item.")
    item, _, _ = find_timeline_item(timeline, item_id)
    return item


def native_markers(arguments: Dict[str, Any]) -> Dict[str, Any]:
    _, _, _, timeline = native_context(require_project=True, require_timeline=True)
    target = marker_target(timeline, arguments)
    operation = str(arguments.get("operation", ""))
    if operation == "list":
        return {"target": arguments.get("target", "timeline"), "markers": marker_list(target)}
    if operation == "add":
        if "frame" not in arguments:
            raise ToolError("frame is required to add a marker.")
        color = arguments.get("color", "Blue")
        if color not in RESOLVE_COLORS:
            raise ToolError(f"Unsupported marker color: {color}")
        custom_data = arguments.get("custom_data") or f"codex:{uuid.uuid4()}"
        existing = best_effort(target, "GetMarkerByCustomData", custom_data, default={}) or {}
        if existing:
            return {
                "operation": operation,
                "idempotent": True,
                "custom_data": custom_data,
                "existing": clean_json(existing),
                "markers": marker_list(target),
            }
        result = require_call(
            target,
            "AddMarker",
            float(arguments["frame"]),
            color,
            str(arguments.get("name", "")),
            str(arguments.get("note", "")),
            float(arguments.get("duration", 1)),
            str(custom_data),
        )
        require_success(result, "adding the marker")
        return {
            "operation": operation,
            "custom_data": custom_data,
            "markers": marker_list(target),
        }
    if operation == "delete":
        if arguments.get("confirm") is not True:
            raise ToolError("Marker deletion requires confirm true.")
        if arguments.get("custom_data"):
            result = require_call(target, "DeleteMarkerByCustomData", arguments["custom_data"])
        elif "frame" in arguments:
            result = require_call(target, "DeleteMarkerAtFrame", float(arguments["frame"]))
        else:
            raise ToolError("Delete requires custom_data or frame.")
        require_success(result, "deleting the marker")
        return {"operation": operation, "markers": marker_list(target)}
    raise ToolError(f"Unsupported marker operation: {operation}")


def native_delete_items(arguments: Dict[str, Any]) -> Dict[str, Any]:
    if arguments.get("confirm") is not True:
        raise ToolError("Timeline item deletion requires confirm true.")
    _, _, project, timeline = native_context(require_project=True, require_timeline=True)
    current_hash = snapshot_hash(project, timeline)
    if arguments.get("expected_snapshot_hash") != current_hash:
        raise ToolError(
            "The timeline changed since the referenced snapshot. Take a fresh resolve_snapshot "
            "and reconsider the deletion."
        )
    item_ids = arguments.get("item_ids")
    if not isinstance(item_ids, list) or not item_ids:
        raise ToolError("item_ids must contain at least one exact item ID.")
    resolved = [find_timeline_item(timeline, str(item_id))[0] for item_id in item_ids]
    require_success(
        require_call(timeline, "DeleteClips", resolved, arguments.get("ripple", False)),
        "deleting timeline items",
    )
    return {
        "deleted_item_ids": list(item_ids),
        "ripple": arguments.get("ripple", False),
        "snapshot_hash": snapshot_hash(project, timeline),
    }


def native_export(arguments: Dict[str, Any]) -> Dict[str, Any]:
    resolve, _, _, timeline = native_context(require_project=True, require_timeline=True)
    path = Path(str(arguments.get("path", ""))).expanduser()
    if not path.is_absolute():
        raise ToolError("Export path must be absolute.")
    path = path.resolve()
    if path.exists() and arguments.get("confirm_overwrite") is not True:
        raise ToolError(f"Export target already exists: {path}. Set confirm_overwrite true.")
    if not path.parent.exists():
        if arguments.get("create_parent") is not True:
            raise ToolError(f"Export parent directory does not exist: {path.parent}")
        path.parent.mkdir(parents=True, exist_ok=True)
    format_name = str(arguments.get("format", ""))
    format_constant = EXPORT_FORMATS.get(format_name)
    if not format_constant:
        raise ToolError(f"Unsupported export format: {format_name}")
    subtype_name = str(arguments.get("subtype", "none"))
    subtype_constant = EXPORT_SUBTYPES.get(subtype_name)
    if not subtype_constant:
        raise ToolError(f"Unsupported export subtype: {subtype_name}")
    if format_name == "aaf" and subtype_name not in {"aaf-new", "aaf-existing"}:
        raise ToolError("AAF export requires subtype aaf-new or aaf-existing.")
    if format_name == "edl" and subtype_name not in {
        "none",
        "cdl",
        "sdl",
        "missing-clips",
    }:
        raise ToolError("EDL export subtype is invalid.")
    if format_name not in {"aaf", "edl"} and subtype_name != "none":
        raise ToolError(f"{format_name} export requires subtype none.")
    export_type = getattr(resolve, format_constant, None)
    export_subtype = getattr(resolve, subtype_constant, None)
    if export_type is None or export_subtype is None:
        raise ToolError("This Resolve version does not expose the requested export constant.")
    require_success(
        require_call(timeline, "Export", str(path), export_type, export_subtype),
        f"exporting timeline to {path}",
    )
    return {
        "path": str(path),
        "format": format_name,
        "subtype": subtype_name,
        "exists": path.exists(),
    }


def render_jobs(project: Any) -> List[Dict[str, Any]]:
    jobs = best_effort(project, "GetRenderJobList", default=[]) or []
    result = []
    for job in jobs:
        clean_job = clean_json(job)
        job_id = None
        if isinstance(job, dict):
            job_id = job.get("JobId") or job.get("JobID")
        status = best_effort(project, "GetRenderJobStatus", job_id) if job_id else None
        result.append({"job": clean_job, "status": clean_json(status)})
    return result


def native_render(arguments: Dict[str, Any]) -> Dict[str, Any]:
    _, _, project, timeline = native_context(require_project=True, require_timeline=True)
    operation = str(arguments.get("operation", ""))
    if operation == "preflight":
        formats = best_effort(project, "GetRenderFormats", default={}) or {}
        current = best_effort(project, "GetCurrentRenderFormatAndCodec", default={}) or {}
        return clean_json(
            {
                "timeline": timeline_identity(timeline),
                "presets": best_effort(project, "GetRenderPresetList", default=[]) or [],
                "formats": formats,
                "current_format_codec": current,
                "rendering": bool(best_effort(project, "IsRenderingInProgress", default=False)),
                "jobs": render_jobs(project),
            }
        )
    if operation == "queue":
        preset = arguments.get("preset")
        if preset:
            require_success(
                require_call(project, "LoadRenderPreset", preset),
                f"loading render preset {preset}",
            )
        format_name = arguments.get("format")
        codec = arguments.get("codec")
        if (format_name is None) != (codec is None):
            raise ToolError("format and codec must be supplied together.")
        if format_name and codec:
            require_success(
                require_call(project, "SetCurrentRenderFormatAndCodec", format_name, codec),
                "setting render format and codec",
            )
        settings = arguments.get("settings", {})
        if not isinstance(settings, dict):
            raise ToolError("settings must be an object.")
        unknown = sorted(set(settings) - RENDER_SETTING_KEYS)
        if unknown:
            raise ToolError(f"Unsupported render settings: {', '.join(unknown)}")
        if settings.get("ReplaceExistingFilesInPlace") is True and arguments.get("confirm_overwrite") is not True:
            raise ToolError("ReplaceExistingFilesInPlace requires confirm_overwrite true.")
        # Resolve 21 rejects ReplaceExistingFilesInPlace on some presets even
        # when the value is false.  Preserve the user's explicit value, but do
        # not synthesize the optional setting when it was omitted.
        if settings.get("TargetDir"):
            target_dir = Path(str(settings["TargetDir"])).expanduser()
            if not target_dir.is_absolute():
                raise ToolError("Render TargetDir must be absolute.")
            if not target_dir.exists():
                if arguments.get("create_output_dir") is not True:
                    raise ToolError(f"Render TargetDir does not exist: {target_dir}")
                target_dir.mkdir(parents=True, exist_ok=True)
            settings["TargetDir"] = str(target_dir.resolve())
        if settings:
            require_success(
                require_call(project, "SetRenderSettings", settings),
                "setting render options",
            )
        job_id = require_success(require_call(project, "AddRenderJob"), "queuing the render job")
        return {"operation": operation, "job_id": str(job_id), "jobs": render_jobs(project)}
    if operation == "start":
        if arguments.get("confirm") is not True:
            raise ToolError("Starting rendering requires confirm true.")
        job_ids = arguments.get("job_ids")
        if job_ids is not None:
            result = require_call(project, "StartRendering", list(job_ids), False)
        elif arguments.get("all_jobs") is True:
            result = require_call(project, "StartRendering", False)
            job_ids = []
        else:
            raise ToolError("Specify non-empty job_ids or set all_jobs true.")
        require_success(result, "starting render jobs")
        return {
            "operation": operation,
            "started": True,
            "job_ids": job_ids,
            "rendering": bool(best_effort(project, "IsRenderingInProgress", default=False)),
        }
    if operation == "status":
        return {
            "operation": operation,
            "rendering": bool(best_effort(project, "IsRenderingInProgress", default=False)),
            "jobs": render_jobs(project),
        }
    if operation == "stop":
        require_call(project, "StopRendering")
        return {
            "operation": operation,
            "rendering": bool(best_effort(project, "IsRenderingInProgress", default=False)),
            "jobs": render_jobs(project),
        }
    raise ToolError(f"Unsupported render operation: {operation}")


def resolve_app_metadata() -> Dict[str, Any]:
    if platform.system() != "Darwin":
        return {}
    info_path = Path(
        "/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/Info.plist"
    )
    if not info_path.is_file():
        return {"installed": False}
    try:
        with info_path.open("rb") as handle:
            payload = plistlib.load(handle)
    except Exception as exc:
        return {"installed": True, "metadata_error": str(exc)}
    return {
        "installed": True,
        "name": payload.get("CFBundleDisplayName") or payload.get("CFBundleName"),
        "version": payload.get("CFBundleShortVersionString"),
        "build": payload.get("CFBundleVersion"),
        "path": str(info_path.parent.parent.parent),
    }


def resolve_status() -> Dict[str, Any]:
    gui: Dict[str, Any] = {
        "platform": platform.system(),
        "resolve_running": resolve_process_running() if platform.system() == "Darwin" else None,
        "frontmost_app": frontmost_application(),
        "accessibility_enabled": accessibility_enabled(),
        "screen_capture": "checked when resolve_ui_snapshot runs",
        "app": resolve_app_metadata(),
    }
    native = BRIDGE.diagnostic()
    if native.get("connected"):
        recommended_mode = "native"
    elif platform.system() == "Darwin":
        recommended_mode = "gui"
    else:
        recommended_mode = "unavailable"
    return {
        "gui": gui,
        "native": native,
        "recommended_mode": recommended_mode,
        "capability_route": {
            "native_first": [
                "project and timeline inventory",
                "media placement and whole-item operations",
                "track and playhead control",
                "Inspector transforms",
                "CDL, LUT, DRX, grade copy, and color versions",
                "Fusion composition lifecycle",
                "voice isolation, audio auto-sync, captions, export, and render",
            ],
            "gui_fallback": [
                "trim, slip, slide, roll, move, and blade edits",
                "transitions and retime speed curves",
                "primary grading, qualifiers, windows, and tracking",
                "Fairlight mixer, fades, routing, EQ, dynamics, and effect controls",
                "manual subtitle timing, text, and styling",
            ],
        },
        "notes": (
            "Prefer Studio-native tools whenever connected. Use resolve_ui_snapshot and the "
            "bounded resolve_ui_batch only for documented API gaps; native connection does not "
            "make every Resolve UI control scriptable."
        ),
    }


def text_tool_result(data: Any, *, is_error: bool = False) -> Dict[str, Any]:
    cleaned = clean_json(data)
    return {
        "content": [
            {
                "type": "text",
                "text": json.dumps(
                    cleaned,
                    indent=2,
                    ensure_ascii=False,
                    allow_nan=False,
                ),
            }
        ],
        "structuredContent": cleaned,
        "isError": is_error,
    }


def image_tool_result(
    metadata: Dict[str, Any], image_data: str, *, is_error: bool = False
) -> Dict[str, Any]:
    cleaned = clean_json(metadata)
    return {
        "content": [
            {
                "type": "text",
                "text": json.dumps(
                    cleaned,
                    indent=2,
                    ensure_ascii=False,
                    allow_nan=False,
                ),
            },
            {
                "type": "image",
                "data": image_data,
                "mimeType": "image/png",
            },
        ],
        "structuredContent": cleaned,
        "isError": is_error,
    }


def handle_tool(name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    if name not in TOOL_BY_NAME:
        raise ToolError(f"Unknown tool: {name}")
    if not isinstance(arguments, dict):
        raise ToolError("Tool arguments must be an object.")
    if name == "resolve_status":
        return text_tool_result(resolve_status())
    if name == "resolve_ui_snapshot":
        metadata, image_data = capture_ui_snapshot(
            activate=arguments.get("activate", True),
            max_width=int(arguments.get("max_width", DEFAULT_SCREENSHOT_WIDTH)),
            wait_ms=int(arguments.get("wait_ms", 500)),
        )
        return image_tool_result(metadata, image_data)
    if name == "resolve_ui_click":
        metadata, image_data = ui_click(arguments)
        return image_tool_result(metadata, image_data)
    if name == "resolve_ui_drag":
        metadata, image_data = ui_drag(arguments)
        return image_tool_result(metadata, image_data)
    if name == "resolve_ui_type":
        metadata, image_data = ui_type(arguments)
        return image_tool_result(metadata, image_data)
    if name == "resolve_ui_command":
        metadata, image_data = ui_command(arguments)
        return image_tool_result(metadata, image_data)
    if name == "resolve_ui_batch":
        metadata, image_data, is_error = ui_batch(arguments)
        return image_tool_result(metadata, image_data, is_error=is_error)
    if name == "resolve_snapshot":
        return text_tool_result(native_snapshot(arguments))
    if name == "resolve_project":
        return text_tool_result(native_project(arguments))
    if name == "resolve_import_media":
        return text_tool_result(native_import_media(arguments))
    if name == "resolve_timeline":
        return text_tool_result(native_timeline(arguments))
    if name == "resolve_edit":
        return text_tool_result(native_edit(arguments))
    if name == "resolve_color":
        return text_tool_result(native_color(arguments))
    if name == "resolve_audio":
        return text_tool_result(native_audio(arguments))
    if name == "resolve_fusion":
        return text_tool_result(native_fusion(arguments))
    if name == "resolve_update_items":
        return text_tool_result(native_update_items(arguments))
    if name == "resolve_markers":
        return text_tool_result(native_markers(arguments))
    if name == "resolve_delete_items":
        return text_tool_result(native_delete_items(arguments))
    if name == "resolve_export":
        return text_tool_result(native_export(arguments))
    if name == "resolve_render":
        return text_tool_result(native_render(arguments))
    raise ToolError(f"Tool is not implemented: {name}")


def send(message: Dict[str, Any]) -> None:
    sys.stdout.write(
        json.dumps(
            clean_json(message),
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n"
    )
    sys.stdout.flush()


def send_result(request_id: Any, result: Any) -> None:
    send({"jsonrpc": "2.0", "id": request_id, "result": result})


def send_error(request_id: Any, code: int, message: str, data: Any = None) -> None:
    error: Dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error["data"] = clean_json(data)
    send({"jsonrpc": "2.0", "id": request_id, "error": error})


def valid_request_id(value: Any) -> bool:
    return isinstance(value, (str, int)) and not isinstance(value, bool)


def dispatch(message: Dict[str, Any]) -> None:
    global INITIALIZE_RECEIVED, INITIALIZED
    if message.get("jsonrpc") != "2.0":
        send_error(None, -32600, "Invalid Request: jsonrpc must be 2.0.")
        return
    method = message.get("method")
    if not isinstance(method, str) or not method:
        send_error(None, -32600, "Invalid Request: method must be a string.")
        return
    is_notification = "id" not in message
    if is_notification:
        if method == "notifications/initialized" and INITIALIZE_RECEIVED:
            INITIALIZED = True
        return
    request_id = message.get("id")
    if not valid_request_id(request_id):
        send_error(None, -32600, "Invalid Request: id must be a string or integer.")
        return
    if method == "initialize":
        if INITIALIZE_RECEIVED:
            send_error(request_id, -32600, "Initialize may only be sent once.")
            return
        params = message.get("params")
        if not isinstance(params, dict):
            send_error(request_id, -32602, "initialize params must be an object.")
            return
        requested = params.get("protocolVersion")
        capabilities = params.get("capabilities")
        client_info = params.get("clientInfo")
        if not isinstance(requested, str):
            send_error(request_id, -32602, "initialize requires protocolVersion.")
            return
        if not isinstance(capabilities, dict):
            send_error(request_id, -32602, "initialize requires capabilities object.")
            return
        if (
            not isinstance(client_info, dict)
            or not isinstance(client_info.get("name"), str)
            or not isinstance(client_info.get("version"), str)
        ):
            send_error(
                request_id,
                -32602,
                "initialize requires clientInfo with name and version.",
            )
            return
        negotiated = requested if requested in SUPPORTED_PROTOCOLS else LATEST_PROTOCOL
        INITIALIZE_RECEIVED = True
        send_result(
            request_id,
            {
                "protocolVersion": negotiated,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                "instructions": (
                    "Operate only DaVinci Resolve. Take a status or snapshot before edits, "
                    "and verify every mutation with the returned postcondition."
                ),
            },
        )
        return
    if method == "ping":
        send_result(request_id, {})
        return
    if not INITIALIZED:
        send_error(request_id, -32002, "Server is not initialized.")
        return
    if method == "tools/list":
        send_result(request_id, {"tools": TOOLS})
        return
    if method == "tools/call":
        params = message.get("params")
        if not isinstance(params, dict) or not isinstance(params.get("name"), str):
            send_error(request_id, -32602, "tools/call requires a tool name and arguments object.")
            return
        tool_name = params["name"]
        if tool_name not in TOOL_BY_NAME:
            send_error(request_id, -32602, f"Unknown tool: {tool_name}")
            return
        arguments = params.get("arguments", {})
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            send_error(request_id, -32602, "Tool arguments must be an object.")
            return
        try:
            validate_schema(arguments, TOOL_BY_NAME[tool_name]["inputSchema"])
        except InvalidParams as exc:
            send_error(request_id, -32602, str(exc))
            return
        try:
            result = handle_tool(tool_name, arguments)
        except ToolError as exc:
            result = text_tool_result({"error": str(exc), "tool": tool_name}, is_error=True)
        except Exception as exc:
            log(f"Unhandled tool error in {tool_name}: {traceback.format_exc()}")
            result = text_tool_result(
                {
                    "error": f"Unexpected {exc.__class__.__name__}: {exc}",
                    "tool": tool_name,
                },
                is_error=True,
            )
        send_result(request_id, result)
        return
    if method == "resources/list":
        send_result(request_id, {"resources": []})
        return
    if method == "prompts/list":
        send_result(request_id, {"prompts": []})
        return
    send_error(request_id, -32601, f"Method not found: {method}")


def main() -> None:
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            message = json.loads(
                line,
                parse_constant=lambda value: (_ for _ in ()).throw(
                    ValueError(f"invalid JSON constant: {value}")
                ),
            )
        except (json.JSONDecodeError, ValueError) as exc:
            send_error(None, -32700, "Parse error", {"detail": str(exc)})
            continue
        if not isinstance(message, dict):
            send_error(None, -32600, "Invalid Request")
            continue
        try:
            dispatch(message)
        except BrokenPipeError:
            return
        except Exception as exc:
            log(f"Dispatch failure: {traceback.format_exc()}")
            if "id" in message:
                send_error(message.get("id"), -32603, f"Internal error: {exc}")


if __name__ == "__main__":
    main()
