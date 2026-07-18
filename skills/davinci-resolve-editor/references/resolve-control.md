# Resolve control reference

## Control architecture

Use three layers in this order:

1. Studio-native scripting for deterministic project, timeline, media, grade-template, Fusion-composition, audio-preparation, caption-generation, and delivery operations.
2. Native-plus-UI hybrid control when scripting can establish or verify context around one UI-only gesture.
3. Guarded computer use for controls that the documented API cannot address.

Keep the MCP surface bounded. Do not expose arbitrary Resolve, Fusion, Python, Lua, shell, AppleScript, keycode, or method-dispatch payloads.

## Installed macOS defaults

- API root: `/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting`
- Module folder: `/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting/Modules`
- Native library: `/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/Libraries/Fusion/fusionscript.so`
- Official local reference: `README.txt` and `CHANGELOG.txt` under the API root

Set Resolve Preferences external scripting to Local. Restart Resolve when the SDK loads but `native.connected` remains false. Do not copy the SDK example loader: it may print to standard output and break MCP framing.

For GUI mode, grant the host process macOS Accessibility and Screen Recording permissions. The host may appear as Codex, ChatGPT, Terminal, or Python.

## Native capability map

Use native scripting for:

- Stable discovery of projects, timelines, tracks, timeline items, source/timeline boundaries, trim handles, markers, links, Fusion comps, color versions, and Media Pool items.
- Timeline creation and duplication; exact media placement with source range, media type, track index, and record frame.
- Track add/name/enable/lock, playhead timecode, marks, clip linking, compound clips, Fusion clips, titles, generators, and Fusion-composition insertion.
- Whole-item ripple or non-ripple deletion, Inspector transforms/crop/opacity/composite settings, flags, markers, and clip enabled state.
- CDL, LUT, DRX, grade copy, color versions, limited color-node inspection/enabling, gallery stills, and color groups.
- Fusion composition lifecycle and, in a future constrained tool, Fusion node graphs through explicit allowlists.
- Audio track state, voice isolation, exact audio placement, Media Pool auto-sync, transcription, speech generation, and auto-caption creation where installed features permit.
- Timeline interchange, render settings, queueing, status, and export.

Do not claim native support for:

- Existing-item trim, move, slip, slide, roll, blade/split, insert, overwrite, ripple overwrite, replace, gap removal, transitions, or multicam switching.
- Clip speed percentage, reverse, freeze frame, speed points, or speed ramps. `RetimeProcess` and `MotionEstimation` only choose interpolation algorithms.
- Standard-title text/style controls, manual subtitle creation/text/timing/style, or direct SRT/VTT operations.
- Primary/HDR wheels, offset/temperature, curves, qualifiers, Power Windows, tracking, granular color keyframes, color-node topology, or arbitrary Resolve FX parameters.
- Clip/track gain, fades, pan, mixer faders, EQ, dynamics, buses, routing, automation, ADR, or Fairlight-effect parameters.

Return to guarded UI control for those gaps. Never silently emulate them with delete-and-reappend.

## Stable IDs and preconditions

Treat timeline, track, node, and collection indices as 1-based. Re-resolve all native proxies by `GetUniqueId()` on each call.

Use `resolve_snapshot` before and after mutation. Its `snapshot_hash` covers current project/timeline identity, tracks, items, and markers. Require the exact hash for destructive operations that request it. If the hash differs, stop and reconsider the edit.

Resolve provides no general transaction or undo API. Save first and duplicate or export the timeline before high-risk batches.

## Color strategy

Use `resolve_color` for deterministic template-style grading:

- Inspect node count, labels, LUTs, contained tool names, cache modes, and color versions.
- Apply CDL values to an existing node.
- Apply a discovered LUT or trusted DRX file.
- Copy a source grade to exact target item IDs.
- Enable or disable a known node and manage color versions.

Use the Color-page UI for creative primary grading, node construction, qualifiers, windows, tracking, curves, and effect tuning. Prefer a trusted DRX when a repeatable look can be authored once and applied many times.

## Fusion strategy

Use `resolve_fusion` only for trusted composition lifecycle operations. Imported composition paths must be existing absolute files; exports must be absolute and overwrite-protected.

When adding constrained Fusion graph editing later, wrap mutation groups in Fusion `Composition.Lock()`/`Unlock()` and `StartUndo()`/`EndUndo()`. Allowlist tool registry IDs, input IDs, value types, and graph connections. Do not expose general Fusion evaluation.

## Audio and captions

Use voice isolation by exact audio track or timeline item. Do not expose `InsertAudioToCurrentTrackAtPlayhead`: the SDK depends on an unverifiable selected Fairlight track. Place audio through `resolve_timeline` with an exact Media Pool ID, audio media type, track index, and record frame. Do not expose whole-timeline Fairlight preset application because Resolve cannot read back enough mixer state for a reliable destructive precondition; use guarded UI only on a safety duplicate.

Auto-sync changes Media Pool items; require exact media IDs and confirmation. Auto captions add subtitle content; require a current timeline snapshot and confirmation. Use UI checkpoints to clean caption text, timing, and styling.

## Guarded UI and batches

Every UI snapshot is Resolve-window-only and bound to the Resolve PID, window ID, bounds, frontmost focus, short expiry, and a sampled visual signature. The signature tolerates only a tiny ratio of changed pixels so a blinking caret or meter does not invalidate an otherwise stable screenshot.

Use `resolve_ui_batch` for one initial click followed by a decision-complete sequence such as:

- Click a search field, type a value, then press Return.
- Focus a list, navigate with bounded arrow repeats, then press Return.
- Focus an existing text field, select all, type once, then confirm.

Limit batches to six actions, one initial click, one text action, twenty expanded keyboard commands, and eight seconds of scheduled waits. Exclude drag, right-click, arbitrary keys, undo/redo, blade, marker creation, delete, ripple delete, multiple pointer targets, menus, and dialogs. Recheck focus and window inventory between actions. Treat a stopped batch as partially applied and never replay it automatically.

Use single-step observe-act-observe for all uncertain or destructive UI operations. After a UI timeline mutation, compare a fresh native snapshot to the intended postcondition.
