# Agents and MCP

## The skill

`imago install-skill` installs a skill that tells an agent how to look at a photo, what to change and in which order, and how to check its work. Claude Code reads it from `~/.claude/skills`. Codex, Cursor, Gemini CLI and others read `~/.agents/skills`. Start a new session after installing.

The source is in [src/imago/skill](https://github.com/aicoder2009/imago/tree/main/src/imago/skill).

## Why it suits agents

- Every edit leaves a preview picture to open, and reports which area changed.
- A batch of edits applies completely or not at all.
- A misspelled parameter is an error, and the message says what to do next.
- Originals are never modified, and every step can be undone.
- `imago ops NAME` prints exact parameters, so there is no need to guess.

## Privacy

Imago itself does not upload your photos. Your agent does open previews, so the company behind its model may receive those.

## MCP, for agents without a shell

```sh
uv tool install "imago-editor[mcp] @ https://useimago.vercel.app/imago_editor-0.1.1-py3-none-any.whl"
imago --root ~/Pictures serve
```

This offers the same edits as MCP tools and stays inside the `--root` folders. `cull`, `merge` and a few other commands are only in the command line.

A typical entry in an MCP client's settings:

```json
{
  "mcpServers": {
    "imago": {"command": "imago", "args": ["--root", "/Users/you/Pictures", "serve"]}
  }
}
```

`imago serve --http` listens on this computer only. It has no authentication, so do not expose it to a network.
