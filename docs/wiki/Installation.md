# Installation

Imago needs [uv](https://docs.astral.sh/uv/getting-started/installation/), which also fetches Python 3.12 or newer if you lack it.

```sh
uv tool install https://useimago.vercel.app/imago_editor-0.1.1-py3-none-any.whl && imago install-skill
```

The first part installs the `imago` command. The second copies the skill to `~/.claude/skills` for Claude Code and to `~/.agents/skills`, which Codex, Cursor, Gemini CLI and others read.

Check it with `imago --version`, then start a new session with your agent so that it finds the skill.

## Skill options

| Command | Where the skill goes |
| --- | --- |
| `imago install-skill` | Your home folder, for every project |
| `imago install-skill --project` | The current folder only |
| `imago install-skill --dir PATH` | A skills folder you name; can be repeated |

## Install the latest code from GitHub

```sh
uv tool install git+https://github.com/aicoder2009/imago && imago install-skill
```

## Update

Run the current command from [the install page](https://useimago.vercel.app/install) again, including `imago install-skill`, so that the skill matches the program.

## Uninstall

```sh
uv tool uninstall imago-editor
```

Then delete the `imago` folder from `~/.claude/skills` and `~/.agents/skills`.

## Downloads on first use

Three operations use a neural network that runs on your computer. Each downloads its model once.

| Operation | Download |
| --- | --- |
| `clear` | 92 MB |
| `remove` | 93 MB |
| `select_subject` | 224 MB |

These three, and `imago export --enhance`, do not run on Macs with an Intel processor. Everything else does.
