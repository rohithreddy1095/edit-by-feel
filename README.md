<p align="center">
  <img src="assets/logo.svg" width="520" alt="Edit by Feel">
</p>

# Edit by Feel

**Plain-English, verified video editing inside DaVinci Resolve Studio 21.**

[![MIT License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![DaVinci Resolve Studio 21](https://img.shields.io/badge/Resolve%20Studio-21-23304A)](#requirements)
[![macOS](https://img.shields.io/badge/guarded%20UI-macOS-111111)](#supported-platforms)

Edit by Feel is a Codex plugin that translates creative direction such as
“let this valley breathe,” “match these two skies,” or “make this feel like one
continuous flight” into bounded, reversible operations in a real Resolve
project. Codex running GPT-5.6 Sol reasons about the intent; the plugin uses
Resolve's native scripting interface first and guarded computer control only
where the published API has a genuine gap.

The human remains the director. Measurements nominate; playback and taste
decide.

> Built for the OpenAI Build Week Developer Tools track. The first proof was a
> 64.064-second drone film made from footage captured in Phyang, Ladakh.

## Why this is different

Most desktop automation either exposes a dangerously broad code executor or
clicks screenshots without a stable understanding of the project. Edit by Feel
combines two narrower control paths:

1. **Studio-native scripting** for stable project, timeline, track, clip, grade,
   audio, Fusion, marker, export, and render operations.
2. **Guarded macOS computer use** for controls Resolve does not expose, with a
   Resolve-only screenshot, a short-lived one-shot ID, one bounded gesture, and
   a fresh observation afterward.

The MCP server exposes **20 named tools with closed JSON schemas**. It does not
expose arbitrary Python, Lua, shell commands, AppleScript, keycodes, Fusion
evaluation, or generic Resolve method dispatch.

```mermaid
flowchart LR
    A["Plain-English direction"] --> B["Codex + editing skill"]
    B --> C["20 bounded MCP tools"]
    C --> D["Resolve Studio native scripting"]
    C --> E["Guarded macOS UI fallback"]
    D --> F["Stable IDs + post-state verification"]
    E --> F
    F --> G["Playback, approve, or roll back"]
```

## What it can do

| Area | Structured operations |
| --- | --- |
| Inspect | Resolve status, projects, timelines, tracks, clips, properties, markers, Media Pool, and snapshot hashes |
| Organize | Save projects; create, select, and duplicate timelines; import media; add or update tracks |
| Edit | Place exact source ranges, update Inspector properties, link clips, create compound/Fusion clips, insert known titles or generators, and create captions |
| Colour | Inspect grade graphs, manage colour versions, apply CDL/LUT/DRX looks, enable nodes, and copy grades |
| Audio | Inspect audio state, apply exact voice isolation, and auto-sync selected Media Pool items |
| Fusion | Add, inspect, import, export, load, and rename trusted compositions |
| Review | Add or remove markers and compare structured snapshots before and after changes |
| Deliver | Export DRT/OTIO/FCPXML/EDL/AAF/ALE and preflight, queue, start, inspect, or stop renders |

For native API gaps—existing-item trim or blade, transitions, speed curves,
primary grading, title styling, manual caption editing, and granular Fairlight
controls—the skill establishes deterministic context, performs a guarded UI
gesture, and verifies every structured postcondition Resolve makes observable.

## Install from GitHub

Add this repository as a Codex plugin marketplace, then install the plugin:

```bash
codex plugin marketplace add rohithreddy1095/edit-by-feel
codex plugin add davinci-resolve@edit-by-feel
```

Restart the ChatGPT/Codex desktop app, enable **Edit by Feel for DaVinci
Resolve** in Plugins, and start a new Codex task so the skill and MCP tools are
loaded.

To inspect the source before installing:

```bash
git clone https://github.com/rohithreddy1095/edit-by-feel.git
cd edit-by-feel
python3 -m unittest discover -s tests -v
```

The Python MCP server has no third-party runtime dependencies.

## Requirements

- DaVinci Resolve Studio 21 installed separately.
- macOS for the guarded UI fallback.
- Codex desktop/CLI with plugin support.
- Python 3.
- Apple's Swift compiler (`/usr/bin/swiftc`) for the fixed-operation pointer
  helper used by guarded click and drag actions.

In Resolve Preferences, set **External scripting using** to **Local**, then
restart Resolve. Grant the Codex/ChatGPT host **Accessibility** and **Screen
Recording** permissions in macOS when guarded UI control is needed.

Default Resolve scripting paths used on macOS are documented in
[`resolve-control.md`](skills/davinci-resolve-editor/references/resolve-control.md).
`RESOLVE_SCRIPT_API` and `RESOLVE_SCRIPT_LIB` may override discovery, but they
must point only to a trusted Blackmagic installation because Python modules and
native libraries at those paths execute locally.

## Five-minute judge test

1. Open Resolve Studio 21 and a disposable project with a timeline.
2. Install the plugin and start a new Codex task.
3. Paste this prompt:

   ```text
   Use $davinci-resolve-editor to call resolve_status and inspect my open
   project. Save it, duplicate the current timeline as JUDGE_SAFETY_COPY,
   make the copy current, add a marker at the playhead, and verify every
   change. Do not alter source media or render.
   ```

4. Confirm the evidence Codex returns:

   - `native.connected` is `true`.
   - The first snapshot contains stable project, timeline, and item IDs plus a
     snapshot hash.
   - `JUDGE_SAFETY_COPY` becomes the current timeline.
   - A fresh snapshot contains the new marker.
   - The original timeline remains unchanged.

The live read-only terminal smoke check activates and captures only the Resolve
window; it does not edit the project:

```bash
python3 scripts/smoke_test.py
```

If it reports that Resolve is not frontmost, bring the Resolve window to the
foreground and retry. Refusing to capture any other window is the intended
guard behavior.

## Safety model

- Save first and duplicate the timeline before risky or multi-step work.
- Re-resolve native objects by stable ID on every call.
- Prevalidate every ID, path, setting, and complete batch before mutation.
- Bind destructive timeline operations to the current snapshot hash.
- Require literal confirmation for deletion, ripple deletion, captions,
  auto-sync, render start, overwrite, and project switching.
- Bind UI actions to the Resolve PID, window ID, bounds, frontmost focus,
  45-second lifetime, and sampled visual signature.
- Preserve source media and poll renders through actual completion.
- Treat a partially stopped UI batch as acted; inspect instead of replaying it.

Resolve does not provide a general transaction or undo API. The safety copy is
therefore a deliberate part of the product, not a cosmetic convention.

## Supported platforms

The full hybrid workflow is currently supported on **macOS** and tested with
**DaVinci Resolve Studio 21.0.2**. The server can discover documented Resolve
scripting layouts on Windows and Linux, but guarded computer control and
release QA are macOS-only, so those platforms are not yet claimed as supported.

## Known limitations

Resolve's native scripting API does not currently expose general existing-item
trim, move, slip, slide, roll, blade, transitions, actual speed changes or
ramps, title text/style, manual subtitle timing/text/style, primary/HDR wheels,
qualifiers, Power Windows, tracking, colour-node topology, arbitrary Resolve FX,
or granular Fairlight mixer/EQ/dynamics/routing controls.

`RetimeProcess` chooses an interpolation algorithm; it is not clip speed.
Unsupported controls use guarded UI on a safety copy rather than being silently
emulated by deleting and re-appending clips.

## Verification

```bash
python3 -m py_compile mcp/server.py scripts/smoke_test.py tests/test_server.py
python3 -m unittest discover -s tests -v
```

The repository contains 44 schema, safety, and MCP protocol tests. The release
was verified with the commands above on macOS before publication.

Plugin authors with the bundled `plugin-creator` skill can additionally run:

```bash
python3 /path/to/plugin-creator/scripts/validate_plugin.py /path/to/edit-by-feel
```

## Project layout

```text
.codex-plugin/plugin.json        Plugin manifest
.agents/plugins/marketplace.json Public GitHub marketplace entry
.mcp.json                        MCP server launch configuration
mcp/server.py                    Dependency-free bounded MCP server
mcp/resolve_ui_input.swift       Fixed click/drag helper for guarded UI
skills/                          Editorial workflow and Resolve control policy
scripts/smoke_test.py            Live read-only Resolve smoke check
tests/test_server.py             Safety and protocol tests
```

## Privacy and security

The server itself has no telemetry client and vendors no Blackmagic SDK code.
Resolve-window screenshots are returned only through the active MCP task, but
they can visibly contain project names, clip names, or imagery. Review what is
open before granting Screen Recording access. See [SECURITY.md](SECURITY.md)
for reporting and deployment guidance.

No footage, telemetry, Resolve project, render, activation key, or private
analysis data is included in this repository.

## License and trademarks

The original code in this repository is available under the [MIT License](LICENSE).
DaVinci Resolve and DaVinci Resolve Studio are trademarks of Blackmagic Design
Pty Ltd. Edit by Feel is an independent project and is not affiliated with,
sponsored by, or endorsed by Blackmagic Design. Blackmagic software and SDK
components are installed and licensed separately.
