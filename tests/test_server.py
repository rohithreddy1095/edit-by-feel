from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import select
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock


PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SERVER_PATH = PLUGIN_ROOT / "mcp" / "server.py"


def load_server_module():
    spec = importlib.util.spec_from_file_location("davinci_resolve_mcp", SERVER_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class SchemaAndSafetyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = load_server_module()

    def setUp(self):
        self.server.LAST_UI_SNAPSHOT = None

    def test_tool_names_are_unique_and_expected(self):
        names = [tool["name"] for tool in self.server.TOOLS]
        self.assertEqual(len(names), len(set(names)))
        for expected in (
            "resolve_status",
            "resolve_ui_snapshot",
            "resolve_ui_batch",
            "resolve_ui_drag",
            "resolve_snapshot",
            "resolve_edit",
            "resolve_color",
            "resolve_audio",
            "resolve_fusion",
            "resolve_delete_items",
            "resolve_render",
        ):
            self.assertIn(expected, names)

    def test_timeline_tool_is_marked_destructive(self):
        annotations = self.server.TOOL_BY_NAME["resolve_timeline"]["annotations"]
        self.assertIs(annotations["destructiveHint"], True)

    def test_all_top_level_input_schemas_are_closed_objects(self):
        for entry in self.server.TOOLS:
            schema = entry["inputSchema"]
            self.assertEqual(schema["type"], "object", entry["name"])
            self.assertIs(schema["additionalProperties"], False, entry["name"])

    def test_schema_rejects_string_boolean_and_unknown_field(self):
        schema = self.server.TOOL_BY_NAME["resolve_ui_snapshot"]["inputSchema"]
        with self.assertRaises(self.server.InvalidParams):
            self.server.validate_schema({"activate": "false"}, schema)
        with self.assertRaises(self.server.InvalidParams):
            self.server.validate_schema({"surprise": True}, schema)

    def test_coordinate_mapping_uses_window_origin_and_bounds(self):
        snapshot = {
            "image_width": 1600,
            "image_height": 1000,
            "window": {"x": 200, "y": 50, "width": 3200, "height": 2000},
        }
        self.assertEqual(self.server.snapshot_to_screen(snapshot, 400, 250), (1000, 550))

    def test_boundary_coordinate_is_rejected(self):
        snapshot = {"image_width": 1600, "image_height": 1000}
        self.server.validate_snapshot_point(snapshot, 1599, 999)
        with self.assertRaises(self.server.ToolError):
            self.server.validate_snapshot_point(snapshot, 1600, 999)

    def test_snapshot_is_window_bound_visual_and_one_shot(self):
        raw = b"stable-png-bytes"
        window = {
            "window_id": 7,
            "owner_pid": 99,
            "x": 100,
            "y": 200,
            "width": 800,
            "height": 600,
        }
        snapshot = {
            "snapshot_id": "one-shot",
            "created_at_unix": time.time(),
            "image_width": 800,
            "image_height": 600,
            "window": window,
            "_raw_sha256": hashlib.sha256(raw).hexdigest(),
        }
        self.server.LAST_UI_SNAPSHOT = snapshot
        with mock.patch.object(
            self.server, "resolve_process_running", return_value=True
        ), mock.patch.object(
            self.server, "frontmost_application", return_value="Resolve"
        ), mock.patch.object(
            self.server, "resolve_window_context", return_value=dict(window)
        ), mock.patch.object(
            self.server, "capture_window_png", return_value=raw
        ):
            consumed = self.server.consume_ui_snapshot("one-shot", [(10, 20)])
            self.assertEqual(consumed["snapshot_id"], "one-shot")
            self.assertIsNone(self.server.LAST_UI_SNAPSHOT)
            with self.assertRaises(self.server.ToolError):
                self.server.consume_ui_snapshot("one-shot")

    def test_snapshot_rejects_visual_change(self):
        window = {
            "window_id": 7,
            "owner_pid": 99,
            "x": 0,
            "y": 0,
            "width": 800,
            "height": 600,
        }
        self.server.LAST_UI_SNAPSHOT = {
            "snapshot_id": "stale",
            "created_at_unix": time.time(),
            "image_width": 800,
            "image_height": 600,
            "window": window,
            "_raw_sha256": hashlib.sha256(b"before").hexdigest(),
        }
        with mock.patch.object(
            self.server, "resolve_process_running", return_value=True
        ), mock.patch.object(
            self.server, "frontmost_application", return_value="Resolve"
        ), mock.patch.object(
            self.server, "resolve_window_context", return_value=dict(window)
        ), mock.patch.object(
            self.server, "capture_window_png", return_value=b"after"
        ):
            with self.assertRaises(self.server.ToolError):
                self.server.consume_ui_snapshot("stale")
        self.assertIsNone(self.server.LAST_UI_SNAPSHOT)

    def test_sampled_visual_guard_tolerates_tiny_change_and_rejects_layout_change(self):
        base = {
            "width": 16,
            "height": 16,
            "step": 8,
            "samples": bytes([0, 0, 0] * 1000),
        }
        tiny = dict(base)
        tiny_samples = bytearray(base["samples"])
        tiny_samples[0:3] = bytes([255, 255, 255])
        tiny["samples"] = bytes(tiny_samples)
        large = dict(base)
        large_samples = bytearray(base["samples"])
        for index in range(0, 30, 3):
            large_samples[index : index + 3] = bytes([255, 255, 255])
        large["samples"] = bytes(large_samples)
        self.assertLessEqual(
            self.server.visual_signature_change_ratio(base, tiny),
            self.server.MAX_VISUAL_CHANGE_RATIO,
        )
        self.assertGreater(
            self.server.visual_signature_change_ratio(base, large),
            self.server.MAX_VISUAL_CHANGE_RATIO,
        )

    def test_ui_batch_semantics_are_validated_before_snapshot_consumption(self):
        self.server.LAST_UI_SNAPSHOT = {"snapshot_id": "still-present"}
        invalid_batches = [
            {
                "actions": [
                    {"kind": "click", "x": 1, "y": 1},
                    {"kind": "click", "x": 2, "y": 2},
                ]
            },
            {
                "actions": [
                    {"kind": "type", "text": "a"},
                    {"kind": "command", "command": "left"},
                ]
            },
            {
                "actions": [
                    {"kind": "command", "command": "return"},
                    {"kind": "command", "command": "left"},
                ]
            },
            {"actions": [{"kind": "command", "command": "save_project", "repeat": 2}]},
        ]
        for arguments in invalid_batches:
            with self.subTest(arguments=arguments), self.assertRaises(self.server.ToolError):
                self.server.validate_ui_batch_arguments(arguments)
        self.assertEqual(self.server.LAST_UI_SNAPSHOT["snapshot_id"], "still-present")

    def test_ui_batch_accepts_one_click_type_and_terminal_command(self):
        actions, points = self.server.validate_ui_batch_arguments(
            {
                "actions": [
                    {"kind": "click", "x": 10, "y": 20},
                    {"kind": "type", "text": "sample-title", "clear_first": True},
                    {"kind": "command", "command": "return"},
                ]
            }
        )
        self.assertEqual(len(actions), 3)
        self.assertEqual(points, [(10.0, 20.0)])

    def test_ui_batch_schema_rejects_drag_and_unknown_fields(self):
        schema = self.server.TOOL_BY_NAME["resolve_ui_batch"]["inputSchema"]
        with self.assertRaises(self.server.InvalidParams):
            self.server.validate_schema(
                {
                    "snapshot_id": "x",
                    "actions": [{"kind": "drag"}],
                },
                schema,
            )
        with self.assertRaises(self.server.InvalidParams):
            self.server.validate_schema(
                {
                    "snapshot_id": "x",
                    "actions": [{"kind": "wait", "wait_ms": 1, "surprise": True}],
                },
                schema,
            )

    def test_clean_json_normalizes_non_finite_and_proxy(self):
        class NativeProxy:
            pass

        self.assertIsNone(self.server.clean_json(math.nan))
        self.assertIsNone(self.server.clean_json(math.inf))
        self.assertEqual(self.server.clean_json(NativeProxy()), "<NativeProxy>")

    def test_run_process_decodes_utf8_output_independent_of_locale(self):
        payload = "sample — trailer v0.5".encode("utf-8")
        command = [
            sys.executable,
            "-c",
            f"import os; os.write(1, bytes.fromhex('{payload.hex()}'))",
        ]
        with mock.patch("locale.getencoding", return_value="ascii", create=True):
            result = self.server.run_process(command)
        self.assertEqual(result.stdout, payload.decode("utf-8"))

    def test_run_process_replaces_malformed_utf8_output(self):
        payload = b"tool-output-\xff"
        command = [
            sys.executable,
            "-c",
            f"import os; os.write(2, bytes.fromhex('{payload.hex()}'))",
        ]
        result = self.server.run_process(command, check=False)
        self.assertEqual(result.stderr, "tool-output-\ufffd")

    def test_native_pointer_runner_allows_only_bounded_click_and_drag(self):
        helper = Path("/tmp/resolve-ui-input-test")
        with mock.patch.object(
            self.server, "native_ui_helper_binary", return_value=helper
        ), mock.patch.object(self.server, "run_process") as run_process:
            self.server.run_native_ui_input("click", [101, 202], click_count=2)
            self.server.run_native_ui_input("drag", [1, 2, 3, 4])
        self.assertEqual(
            run_process.call_args_list,
            [
                mock.call(
                    [str(helper), "click", "101", "202", "2"], timeout=15
                ),
                mock.call(
                    [str(helper), "drag", "1", "2", "3", "4"], timeout=15
                ),
            ],
        )
        with mock.patch.object(self.server, "native_ui_helper_binary") as helper_lookup:
            for operation, coordinates, click_count in (
                ("type", [1, 2], 1),
                ("click", [1], 1),
                ("click", [1, 2], 3),
                ("drag", [1, 2, 3], 1),
            ):
                with self.subTest(operation=operation), self.assertRaises(
                    self.server.ToolError
                ):
                    self.server.run_native_ui_input(
                        operation, coordinates, click_count=click_count
                    )
            helper_lookup.assert_not_called()

    def test_ui_click_keeps_snapshot_mapping_and_uses_native_double_click(self):
        snapshot = {
            "snapshot_id": "guarded",
            "image_width": 800,
            "image_height": 600,
            "window": {"x": 100, "y": 50, "width": 1600, "height": 1200},
            "max_width": 800,
        }
        after = ({"snapshot_id": "after"}, "png")
        with mock.patch.object(
            self.server, "consume_ui_snapshot", return_value=snapshot
        ) as consume, mock.patch.object(
            self.server, "perform_ui_click"
        ) as perform, mock.patch.object(
            self.server, "capture_ui_snapshot", return_value=after
        ) as capture:
            result = self.server.ui_click(
                {
                    "snapshot_id": "guarded",
                    "x": 400,
                    "y": 300,
                    "double_click": True,
                    "wait_ms": 725,
                }
            )
        consume.assert_called_once_with("guarded", [(400.0, 300.0)])
        perform.assert_called_once_with(900, 650, double_click=True)
        capture.assert_called_once_with(activate=False, max_width=800, wait_ms=725)
        self.assertEqual(result, after)

    def test_ui_drag_keeps_two_point_guard_and_coordinate_mapping(self):
        snapshot = {
            "snapshot_id": "guarded",
            "image_width": 800,
            "image_height": 600,
            "window": {"x": 100, "y": 50, "width": 1600, "height": 1200},
            "max_width": 800,
        }
        after = ({"snapshot_id": "after"}, "png")
        with mock.patch.object(
            self.server, "consume_ui_snapshot", return_value=snapshot
        ) as consume, mock.patch.object(
            self.server, "run_native_ui_input"
        ) as perform, mock.patch.object(
            self.server, "capture_ui_snapshot", return_value=after
        ) as capture:
            result = self.server.ui_drag(
                {
                    "snapshot_id": "guarded",
                    "start_x": 80,
                    "start_y": 60,
                    "end_x": 720,
                    "end_y": 540,
                    "wait_ms": 900,
                }
            )
        consume.assert_called_once_with(
            "guarded", [(80.0, 60.0), (720.0, 540.0)]
        )
        perform.assert_called_once_with("drag", [260, 170, 1540, 1130])
        capture.assert_called_once_with(activate=False, max_width=800, wait_ms=900)
        self.assertEqual(result, after)

    def test_delete_requires_literal_confirmation_before_native_connection(self):
        with self.assertRaises(self.server.ToolError):
            self.server.native_delete_items(
                {
                    "confirm": False,
                    "item_ids": ["x"],
                    "expected_snapshot_hash": "0" * 64,
                }
            )

    def test_high_risk_studio_operations_require_confirmation_before_connecting(self):
        with mock.patch.object(self.server, "native_context") as context:
            for function, arguments in (
                (self.server.native_edit, {"operation": "create_subtitles"}),
                (self.server.native_audio, {"operation": "auto_sync"}),
            ):
                with self.subTest(function=function.__name__), self.assertRaises(
                    self.server.ToolError
                ):
                    function(arguments)
            context.assert_not_called()

    def test_unfingerprintable_destructive_operations_are_not_exposed(self):
        edit_operations = self.server.TOOL_BY_NAME["resolve_edit"]["inputSchema"][
            "properties"
        ]["operation"]["enum"]
        audio_operations = self.server.TOOL_BY_NAME["resolve_audio"]["inputSchema"][
            "properties"
        ]["operation"]["enum"]
        fusion_operations = self.server.TOOL_BY_NAME["resolve_fusion"]["inputSchema"][
            "properties"
        ]["operation"]["enum"]
        self.assertNotIn("track_delete", edit_operations)
        self.assertNotIn("detect_scene_cuts", edit_operations)
        self.assertNotIn("apply_fairlight_preset", audio_operations)
        self.assertNotIn("delete", fusion_operations)

    def test_removed_destructive_color_operations_are_not_in_schema(self):
        operations = self.server.TOOL_BY_NAME["resolve_color"]["inputSchema"][
            "properties"
        ]["operation"]["enum"]
        self.assertNotIn("reset_grades", operations)
        self.assertNotIn("version_delete", operations)

    def test_ui_batch_wait_budget_counts_repeated_commands(self):
        with self.assertRaises(self.server.ToolError):
            self.server.validate_ui_batch_arguments(
                {
                    "actions": [
                        {"kind": "command", "command": "left", "repeat": 10},
                        {"kind": "command", "command": "right", "repeat": 10},
                    ],
                    "step_wait_ms": 1000,
                    "final_wait_ms": 5000,
                }
            )

    def test_ui_batch_requires_bound_window_to_remain_frontmost(self):
        baseline = {
            "window_id": 7,
            "owner_pid": 99,
            "x": 0,
            "y": 0,
            "width": 800,
            "height": 600,
        }
        other = dict(baseline, window_id=8)
        with mock.patch.object(
            self.server, "resolve_process_running", return_value=True
        ), mock.patch.object(
            self.server, "frontmost_application", return_value="Resolve"
        ), mock.patch.object(
            self.server, "resolve_window_inventory", return_value=[other, baseline]
        ):
            with self.assertRaises(self.server.ToolError):
                self.server.ensure_ui_batch_context(baseline, [7, 8])

    def test_track_add_rejects_out_of_range_index_before_mutation(self):
        class FakeTimeline:
            def __init__(self):
                self.add_calls = 0

            def GetTrackCount(self, _track_type):
                return 2

            def AddTrack(self, *_args):
                self.add_calls += 1
                return True

        timeline = FakeTimeline()
        with mock.patch.object(
            self.server,
            "native_context",
            return_value=(object(), object(), object(), timeline),
        ):
            with self.assertRaises(self.server.ToolError):
                self.server.native_edit(
                    {
                        "operation": "track_add",
                        "track_type": "video",
                        "track_index": 99,
                    }
                )
        self.assertEqual(timeline.add_calls, 0)

    def test_track_update_is_one_hash_guarded_mutation(self):
        class FakeTimeline:
            def __init__(self):
                self.calls = []

            def GetTrackCount(self, _track_type):
                return 1

            def GetTrackName(self, *_args):
                return "V1"

            def GetIsTrackEnabled(self, *_args):
                return True

            def GetIsTrackLocked(self, *_args):
                return False

            def GetItemListInTrack(self, *_args):
                return []

            def SetTrackName(self, *_args):
                self.calls.append("name")
                return True

            def SetTrackEnable(self, *_args):
                self.calls.append("enabled")
                return True

        timeline = FakeTimeline()
        with mock.patch.object(
            self.server,
            "native_context",
            return_value=(object(), object(), object(), timeline),
        ), mock.patch.object(
            self.server,
            "snapshot_hash",
            return_value="d" * 64,
        ):
            with self.assertRaises(self.server.ToolError):
                self.server.native_edit(
                    {
                        "operation": "track_update",
                        "track_type": "video",
                        "track_index": 1,
                        "track_name": "Picture",
                        "enabled": False,
                        "expected_snapshot_hash": "d" * 64,
                    }
                )
        self.assertEqual(timeline.calls, [])

    def test_insert_template_validates_name_before_moving_playhead(self):
        class FakeTimeline:
            def __init__(self):
                self.timecode_calls = []

            def GetCurrentTimecode(self):
                return "01:00:00:00"

            def SetCurrentTimecode(self, value):
                self.timecode_calls.append(value)
                return True

        timeline = FakeTimeline()
        with mock.patch.object(
            self.server,
            "native_context",
            return_value=(object(), object(), object(), timeline),
        ):
            with self.assertRaises(self.server.ToolError):
                self.server.native_edit(
                    {
                        "operation": "insert_template",
                        "insert_type": "title",
                        "timecode": "01:00:10:00",
                    }
                )
        self.assertEqual(timeline.timecode_calls, [])

    def test_fusion_export_validates_index_before_creating_parent(self):
        class FakeItem:
            def GetFusionCompCount(self):
                return 1

        with tempfile.TemporaryDirectory() as folder:
            parent = Path(folder) / "new" / "nested"
            path = parent / "clip.comp"
            with mock.patch.object(
                self.server,
                "native_context",
                return_value=(object(), object(), object(), object()),
            ), mock.patch.object(
                self.server,
                "find_timeline_item",
                return_value=(FakeItem(), "video", 1),
            ):
                with self.assertRaises(self.server.ToolError):
                    self.server.native_fusion(
                        {
                            "operation": "export",
                            "item_id": "item",
                            "path": str(path),
                            "comp_index": 2,
                            "create_parent": True,
                        }
                    )
            self.assertFalse(parent.exists())

    def test_audio_schema_rejects_channel_zero_and_selected_track_insertion(self):
        schema = self.server.TOOL_BY_NAME["resolve_audio"]["inputSchema"]
        with self.assertRaises(self.server.InvalidParams):
            self.server.validate_schema(
                {"operation": "auto_sync", "channel": 0},
                schema,
            )
        operations = schema["properties"]["operation"]["enum"]
        self.assertNotIn("insert_audio_at_playhead", operations)

    def test_snapshot_hash_covers_track_and_fusion_state(self):
        class FakeProject:
            def GetUniqueId(self):
                return "project"

        class FakeItem:
            def __init__(self):
                self.comps = []

            def GetUniqueId(self):
                return "item"

            def GetName(self):
                return "clip"

            def GetFusionCompNameList(self):
                return list(self.comps)

            def GetProperty(self):
                return {}

        class FakeTimeline:
            def __init__(self, item):
                self.track_name = "Video 1"
                self.item = item

            def GetUniqueId(self):
                return "timeline"

            def GetTrackCount(self, track_type):
                return 1 if track_type == "video" else 0

            def GetTrackName(self, *_args):
                return self.track_name

            def GetIsTrackEnabled(self, *_args):
                return True

            def GetIsTrackLocked(self, *_args):
                return False

            def GetItemListInTrack(self, track_type, _index):
                return [self.item] if track_type == "video" else []

            def GetMarkers(self):
                return {}

        item = FakeItem()
        timeline = FakeTimeline(item)
        project = FakeProject()
        baseline = self.server.snapshot_hash(project, timeline)
        timeline.track_name = "Picture"
        renamed = self.server.snapshot_hash(project, timeline)
        timeline.track_name = "Video 1"
        item.comps = ["Composition 1"]
        with_fusion = self.server.snapshot_hash(project, timeline)
        self.assertNotEqual(baseline, renamed)
        self.assertNotEqual(baseline, with_fusion)

    def test_update_batch_prevalidates_every_item_before_mutating(self):
        class FakeItem:
            def __init__(self):
                self.rename_calls = 0

            def SetName(self, _name):
                self.rename_calls += 1
                return True

        first_item = FakeItem()
        with mock.patch.object(
            self.server,
            "native_context",
            return_value=(object(), object(), object(), object()),
        ), mock.patch.object(
            self.server,
            "find_timeline_item",
            side_effect=[
                (first_item, "video", 1),
                self.server.ToolError("missing second item"),
            ],
        ):
            with self.assertRaises(self.server.ToolError):
                self.server.native_update_items(
                    {
                        "items": [
                            {"item_id": "first", "name": "new"},
                            {"item_id": "missing", "name": "new"},
                        ]
                    }
                )
        self.assertEqual(first_item.rename_calls, 0)

    def test_native_edit_sets_exact_playhead_timecode(self):
        class FakeTimeline:
            def __init__(self):
                self.current = "01:00:00:00"

            def SetCurrentTimecode(self, value):
                self.current = value
                return True

            def GetCurrentTimecode(self):
                return self.current

            def GetUniqueId(self):
                return "timeline"

            def GetName(self):
                return "cut"

            def GetStartFrame(self):
                return 0

            def GetEndFrame(self):
                return 100

            def GetStartTimecode(self):
                return "01:00:00:00"

        timeline = FakeTimeline()
        with mock.patch.object(
            self.server,
            "native_context",
            return_value=(object(), object(), object(), timeline),
        ):
            result = self.server.native_edit(
                {"operation": "set_playhead", "timecode": "01:00:03:12"}
            )
        self.assertEqual(timeline.current, "01:00:03:12")
        self.assertEqual(result["current_timecode"], "01:00:03:12")

    def test_native_color_converts_cdl_arrays_to_resolve_map(self):
        class FakeGraph:
            def GetNumNodes(self):
                return 1

            def GetNodeLabel(self, _index):
                return "Primary"

            def GetLUT(self, _index):
                return ""

            def GetToolsInNode(self, _index):
                return []

            def GetNodeCacheMode(self, _index):
                return -1

        class FakeItem:
            def __init__(self):
                self.cdl = None

            def GetNodeGraph(self):
                return FakeGraph()

            def SetCDL(self, value):
                self.cdl = value
                return True

            def GetUniqueId(self):
                return "item"

            def GetName(self):
                return "clip"

            def GetCurrentVersion(self):
                return {"versionName": "Version 1", "versionType": 0}

            def GetVersionNameList(self, _version_type):
                return ["Version 1"]

        item = FakeItem()
        with mock.patch.object(
            self.server,
            "native_context",
            return_value=(object(), object(), object(), object()),
        ), mock.patch.object(
            self.server,
            "find_timeline_item",
            return_value=(item, "video", 1),
        ), mock.patch.object(
            self.server,
            "snapshot_hash",
            return_value="a" * 64,
        ):
            result = self.server.native_color(
                {
                    "operation": "set_cdl",
                    "item_id": "item",
                    "node_index": 1,
                    "slope": [1.1, 1.0, 0.9],
                    "offset": [0.01, 0.0, -0.01],
                    "power": [1.0, 1.0, 1.0],
                    "saturation": 0.95,
                }
            )
        self.assertEqual(item.cdl["NodeIndex"], "1")
        self.assertEqual(item.cdl["Slope"], "1.1 1.0 0.9")
        self.assertEqual(result["snapshot_hash"], "a" * 64)

    def test_native_audio_sets_track_voice_isolation(self):
        class FakeTimeline:
            def __init__(self):
                self.state = {"isEnabled": False, "amount": 0}

            def GetTrackCount(self, track_type):
                return 1 if track_type == "audio" else 0

            def GetTrackName(self, *_args):
                return "Dialogue"

            def GetTrackSubType(self, *_args):
                return "stereo"

            def GetIsTrackEnabled(self, *_args):
                return True

            def GetIsTrackLocked(self, *_args):
                return False

            def GetItemListInTrack(self, *_args):
                return []

            def SetVoiceIsolationState(self, _index, state):
                self.state = dict(state)
                return True

            def GetVoiceIsolationState(self, _index):
                return dict(self.state)

        class FakeResolve:
            def GetFairlightPresets(self):
                return []

        timeline = FakeTimeline()
        with mock.patch.object(
            self.server,
            "native_context",
            return_value=(FakeResolve(), object(), object(), timeline),
        ), mock.patch.object(
            self.server,
            "snapshot_hash",
            return_value="b" * 64,
        ):
            result = self.server.native_audio(
                {
                    "operation": "set_voice_isolation",
                    "track_index": 1,
                    "enabled": True,
                    "amount": 65,
                }
            )
        self.assertEqual(timeline.state, {"isEnabled": True, "amount": 65})
        self.assertEqual(result["voice_isolation"]["amount"], 65)

    def test_native_fusion_add_uses_bounded_composition_method(self):
        class FakeItem:
            def __init__(self):
                self.count = 0

            def AddFusionComp(self):
                self.count += 1
                return object()

            def GetFusionCompCount(self):
                return self.count

            def GetFusionCompNameList(self):
                return ["Composition 1"] if self.count else []

            def GetUniqueId(self):
                return "item"

            def GetName(self):
                return "clip"

        item = FakeItem()
        with mock.patch.object(
            self.server,
            "native_context",
            return_value=(object(), object(), object(), object()),
        ), mock.patch.object(
            self.server,
            "find_timeline_item",
            return_value=(item, "video", 1),
        ), mock.patch.object(
            self.server,
            "snapshot_hash",
            return_value="c" * 64,
        ):
            result = self.server.native_fusion({"operation": "add", "item_id": "item"})
        self.assertEqual(item.count, 1)
        self.assertEqual(result["comp_names"], ["Composition 1"])

    def test_render_requires_explicit_job_scope(self):
        class FakeTimeline:
            pass

        class FakeProject:
            def __init__(self):
                self.started = []

            def StartRendering(self, *args):
                self.started.append(args)
                return True

            def IsRenderingInProgress(self):
                return True

        project = FakeProject()
        context = (object(), object(), project, FakeTimeline())
        with mock.patch.object(self.server, "native_context", return_value=context):
            with self.assertRaises(self.server.ToolError):
                self.server.native_render({"operation": "start", "confirm": True})
            result = self.server.native_render(
                {"operation": "start", "confirm": True, "all_jobs": True}
            )
        self.assertTrue(result["started"])
        self.assertEqual(project.started, [(False,)])

    def test_render_schema_rejects_empty_job_ids(self):
        schema = self.server.TOOL_BY_NAME["resolve_render"]["inputSchema"]
        with self.assertRaises(self.server.InvalidParams):
            self.server.validate_schema(
                {
                    "operation": "start",
                    "confirm": True,
                    "job_ids": [],
                },
                schema,
            )

    def test_render_queue_does_not_synthesize_replace_existing_setting(self):
        class FakeTimeline:
            def GetUniqueId(self):
                return "timeline"

            def GetName(self):
                return "Timeline"

            def GetStartFrame(self):
                return 0

            def GetEndFrame(self):
                return 10

            def GetStartTimecode(self):
                return "01:00:00:00"

            def GetCurrentTimecode(self):
                return "01:00:00:00"

        class FakeProject:
            def __init__(self):
                self.settings = None

            def LoadRenderPreset(self, _preset):
                return True

            def SetCurrentRenderFormatAndCodec(self, _format, _codec):
                return True

            def SetRenderSettings(self, settings):
                self.settings = dict(settings)
                return True

            def AddRenderJob(self):
                return "job"

            def GetRenderJobList(self):
                return []

        project = FakeProject()
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(
            self.server,
            "native_context",
            return_value=(object(), object(), project, FakeTimeline()),
        ):
            self.server.native_render(
                {
                    "operation": "queue",
                    "preset": "H.264 Master",
                    "format": "mp4",
                    "codec": "H264",
                    "settings": {
                        "TargetDir": folder,
                        "CustomName": "output",
                        "SelectAllFrames": True,
                    },
                }
            )
        self.assertNotIn("ReplaceExistingFilesInPlace", project.settings)

    def test_aaf_export_requires_aaf_subtype(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(
            self.server,
            "native_context",
            return_value=(object(), object(), object(), object()),
        ):
            with self.assertRaises(self.server.ToolError):
                self.server.native_export(
                    {
                        "path": str(Path(folder) / "timeline.aaf"),
                        "format": "aaf",
                        "subtype": "none",
                    }
                )


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.process = subprocess.Popen(
            [sys.executable, str(SERVER_PATH)],
            cwd=PLUGIN_ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
        )
        self.initialized = self.request(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {},
                    "clientInfo": {"name": "unit-test", "version": "1.0"},
                },
            }
        )
        self.notify(
            {
                "jsonrpc": "2.0",
                "method": "notifications/initialized",
                "params": {},
            }
        )

    def tearDown(self):
        if self.process.poll() is None:
            self.process.terminate()
        try:
            self.process.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.communicate(timeout=5)

    def send(self, payload):
        assert self.process.stdin is not None
        self.process.stdin.write(json.dumps(payload) + "\n")
        self.process.stdin.flush()

    def request(self, payload, timeout=10):
        self.send(payload)
        assert self.process.stdout is not None
        ready, _, _ = select.select([self.process.stdout], [], [], timeout)
        self.assertTrue(ready, "MCP server did not respond before timeout")
        line = self.process.stdout.readline()
        self.assertTrue(line, "MCP server exited before responding")
        return json.loads(line)

    def notify(self, payload):
        self.send(payload)
        assert self.process.stdout is not None
        ready, _, _ = select.select([self.process.stdout], [], [], 0.15)
        self.assertFalse(ready, "MCP server responded to a notification")

    def test_initialize_ping_and_tools(self):
        self.assertEqual(self.initialized["result"]["protocolVersion"], "2025-11-25")
        self.assertEqual(
            self.initialized["result"]["serverInfo"]["name"],
            "davinci-resolve",
        )
        ping = self.request({"jsonrpc": "2.0", "id": 2, "method": "ping"})
        self.assertEqual(ping["result"], {})
        tools = self.request({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
        self.assertGreaterEqual(len(tools["result"]["tools"]), 10)

    def test_status_is_a_normal_tool_result(self):
        response = self.request(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "resolve_status", "arguments": {}},
            },
            timeout=20,
        )
        result = response["result"]
        self.assertFalse(result["isError"])
        self.assertIn("native", result["structuredContent"])
        self.assertIn("gui", result["structuredContent"])

    def test_unknown_method_and_tool_are_protocol_errors(self):
        response = self.request(
            {"jsonrpc": "2.0", "id": 5, "method": "unknown/method"}
        )
        self.assertEqual(response["error"]["code"], -32601)
        response = self.request(
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {"name": "not_a_tool", "arguments": {}},
            }
        )
        self.assertEqual(response["error"]["code"], -32602)

    def test_invalid_argument_type_is_protocol_error(self):
        response = self.request(
            {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {
                    "name": "resolve_ui_snapshot",
                    "arguments": {"activate": "false"},
                },
            }
        )
        self.assertEqual(response["error"]["code"], -32602)

    def test_duplicate_initialize_and_invalid_version_are_rejected(self):
        duplicate = self.request(
            {
                "jsonrpc": "2.0",
                "id": 8,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {},
                    "clientInfo": {"name": "unit-test", "version": "1.0"},
                },
            }
        )
        self.assertEqual(duplicate["error"]["code"], -32600)
        invalid = self.request(
            {"jsonrpc": "1.0", "id": 9, "method": "ping"}
        )
        self.assertEqual(invalid["error"]["code"], -32600)


if __name__ == "__main__":
    unittest.main()
