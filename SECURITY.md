# Security

## Reporting a vulnerability

Please use GitHub's private **Report a vulnerability** flow for this repository.
Do not publish activation keys, project media, screenshots, credentials, or a
working exploit in a public issue.

## Local trust boundary

Edit by Feel controls a local professional editing application. Before use:

- Review the repository and its `.mcp.json` launch configuration.
- Point `RESOLVE_SCRIPT_API` and `RESOLVE_SCRIPT_LIB` only at a trusted
  Blackmagic Design installation.
- Grant Accessibility and Screen Recording only to the intended Codex/ChatGPT
  host process.
- Use a disposable project or duplicate timeline for evaluation.
- Keep private footage and Resolve project files outside the repository.

The MCP surface intentionally excludes arbitrary shell, Python, Lua,
AppleScript, Fusion evaluation, raw keycodes, and generic method dispatch.
Guarded UI snapshots may still contain visible project information, so the
operator is responsible for what is on screen during an active task.
