---
name: davinci-resolve-editor
description: Edit and control DaVinci Resolve from plain English through Studio-native scripting plus guarded macOS computer use for API gaps. Use when Codex needs to inspect an open Resolve project; assemble, cut, trim, move, grade, mix, caption, or review a timeline; manage Fusion compositions; import media; or prepare and run exports and renders.
---

# DaVinci Resolve Editor

Use the bundled MCP tools as a hybrid Resolve control plane. Prefer Studio-native scripting for exact, stable-ID operations. Use guarded computer use only when Blackmagic's documented API does not expose the requested control.

## Start every session

1. Call `resolve_status`.
2. Call `resolve_snapshot` and identify the exact project, current timeline, page, snapshot hash, tracks, and item IDs.
3. Classify each requested action:
   - Use native tools for structured operations the status capability route supports.
   - Use checkpointed UI control for documented gaps.
   - Combine both when native scripting can position or verify an otherwise UI-only gesture.
4. State any consequential action immediately before performing it.
5. Save before a substantial edit. Duplicate the timeline before risky or multi-step editorial work unless the user already chose a safety copy.

Do not treat `native.connected: true` as unlimited automation. Resolve Studio exposes external scripting, but its published API still omits general trim, move, transition, primary-grade, Fairlight-mixer, and manual-caption controls.

## Studio-native tools

Re-resolve native objects by stable ID on every call. Native proxies become stale after project, timeline, or page changes.

- Use `resolve_project` to list, load, create, or save projects.
- Use `resolve_snapshot` before and after edit groups. Use its item IDs and `snapshot_hash` as preconditions.
- Use `resolve_import_media` for absolute local paths and Media Pool bins.
- Use `resolve_timeline` to list, select, create, duplicate, or place clips with explicit source ranges, track index, and record frame. Describe this as placement, not insert/overwrite semantics.
- Use `resolve_edit` for playhead timecode, timeline marks, track add/update, linking, compound/Fusion clips, known titles or generators, and auto captions.
- Use `resolve_update_items` for names, enabled state, clip colors, transforms, crop, opacity, composite mode, and retime-processing algorithms. Do not describe `RetimeProcess` as clip speed.
- Use `resolve_color` for graph inspection, color versions, CDL, LUT, DRX, node enablement, and grade copy. Destructive grade/version removal is intentionally not exposed because Resolve cannot fully fingerprint hidden grade state.
- Use `resolve_audio` for audio-state inspection, voice isolation, and exact Media Pool auto-sync. Place audio deterministically through `resolve_timeline` with media type, track index, and record frame.
- Use `resolve_fusion` for trusted composition add/import/export/load/rename. Never expose arbitrary Python, Lua, Fusion evaluation, or generic method dispatch.
- Use `resolve_markers`, `resolve_delete_items`, `resolve_export`, and `resolve_render` for review, exact deletion, interchange, and delivery.

Prevalidate every stable ID, path, and requested setting before a batch mutation. Check every Resolve return value and inspect the native post-state; a truthy response alone is not enough.

Use the exact public field names from each tool schema. For the core safety-edit sequence, use these canonical shapes:

```text
resolve_project({"operation": "save"})
resolve_timeline({"operation": "duplicate", "timeline_id": SOURCE_ID,
                  "timeline_name": COPY_NAME, "make_current": true})
resolve_edit({"operation": "set_playhead", "timecode": "01:00:03:12"})
resolve_ui_command({"snapshot_id": UI_ID, "command": "blade_at_playhead"})
resolve_delete_items({"item_ids": ITEM_IDS, "ripple": true, "confirm": true,
                      "expected_snapshot_hash": HASH})
resolve_color({"operation": "version_add", "item_id": ITEM_ID,
               "version_name": "LOOK_v1", "version_type": "local"})
resolve_audio({"operation": "set_voice_isolation", "track_index": 1,
               "enabled": true, "amount": 40})
resolve_edit({"operation": "create_subtitles",
              "subtitle_settings": {"language": "english"},
              "confirm": true, "expected_snapshot_hash": HASH})
```

`resolve_delete_items` always targets the current timeline; select the intended safety copy first and verify it with `resolve_snapshot`. Do not invent `action`, `project_id`, `name`, `snapshot_hash`, or a timeline selector where the schema instead exposes `operation`, `timeline_name`, `expected_snapshot_hash`, or current-timeline scope. No named page-switch command exists. Change pages with a visible `resolve_ui_click` checkpoint when needed.

Fairlight presets apply to the whole current timeline, and Resolve cannot read back enough hidden mixer state for a reliable stale-state guard, so preset application is intentionally not exposed. Use exact track/item voice isolation for targeted dialogue work and guarded Fairlight UI on a safety duplicate for EQ, dynamics, fades, mixer settings, or presets.

## Hybrid editing for API gaps

Use native scripting to establish deterministic context, then one guarded UI gesture, then native scripting to verify the result. Examples:

- For an exact blade, set the playhead with `resolve_edit`, take `resolve_ui_snapshot`, issue the named blade command once, then compare item boundaries and IDs with a fresh `resolve_snapshot`.
- For a trim, transition, speed curve, primary grade, effect control, mixer adjustment, or caption text edit, navigate with visible UI checkpoints and verify all structured properties the native API can observe.
- Never approximate an unsupported trim or move by deleting and re-appending a clip. That can lose effects, links, grades, transitions, audio work, and object identity.

## Computer-use rules

Use the observe-act-observe loop for uncertain state:

1. Call `resolve_ui_snapshot` with activation enabled.
2. Inspect the Resolve-only image and coordinate metadata.
3. Call one of `resolve_ui_click`, `resolve_ui_drag`, `resolve_ui_type`, or `resolve_ui_command` with the current one-shot `snapshot_id`.
4. Inspect the returned image and take a native snapshot when the action changed timeline content.

Use `resolve_ui_batch` only when every remaining action is already determined from the initial screenshot. It permits one initial click followed by bounded text entry, arrow navigation, or one terminal command. Do not use it for multiple click targets, drags, blades, deletes, context menus, dialogs, page layouts that may reflow, or any step whose next action depends on intermediate visual interpretation. A stopped batch may have partially acted; inspect its final image and never replay it automatically.

The visual guard tolerates only a tiny sampled-pixel change such as a blinking caret. It still binds every action to the same Resolve PID, window ID, bounds, focus, and short-lived screenshot.

## Safety and verification

- Require explicit confirmation immediately before deletion, ripple deletion, auto-captioning, audio auto-sync, render start, overwrite, project switching, or any destructive UI fallback.
- Require the current `snapshot_hash` wherever the tool schema requests it. Refresh the snapshot after any timeline mutation.
- Stop if the project, timeline, page, selection, playhead, dialog, or visible layout differs from the expected state.
- Preserve source media. Never overwrite media or exports unless the user names the target and confirms overwrite.
- Poll render status through completion; never infer success from queueing or start.
- Do not request passwords or license keys through UI typing, control another application with Resolve tools, or expose Resolve screenshots outside the active task.
- Read `references/resolve-control.md` when planning unsupported edit, grade, audio, Fusion, caption, or delivery operations.
