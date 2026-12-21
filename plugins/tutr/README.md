# The Tutr plugin

This plugin installs Tutr in Claude Code and Codex, so you can take Tutr courses there.
You need only [uv](https://docs.astral.sh/uv/getting-started/installation/) and Git.
You never type an install command for Tutr: the plugin runs Tutr through uv for you.
If uv panics while starting in the host sandbox, the launcher exits 4 with one retry instruction.
Approve the launcher command when the host requests access, then retry it.
Keep the host's permission checks enabled.

## Install it

In Claude Code:

```text
/plugin marketplace add tutr-dev/tutr
/plugin install tutr@tutr-dev
```

In Codex, add the marketplace, then install `tutr` from `/plugins`:

```text
codex plugin marketplace add tutr-dev/tutr
```

Then ask your agent to start the Tutr example.
In Codex, approve Tutr's commands when asked.
They fetch Tutr and the course, and save your progress in your folder's `.agents/` directory.

## What is inside

| Path | Purpose |
|---|---|
| `plugin.json` | The [Agent Plugins 1.0.0](https://agent-plugins.org) manifest, an open plugin format. Codex reads it. |
| `.claude-plugin/plugin.json` | The Claude Code manifest. |
| `skills/learn/SKILL.md` | The `learn` skill, which drives the Tutr CLI and credits only your own replies. |
| `skills/learn/scripts/tutr` | The launcher. It runs `uvx --from "${TUTR_FROM:-tutr-dev==<version>}" tutr "$@"`. |

The repository lists this plugin in two marketplaces, both named `tutr-dev`.
Claude Code reads `.claude-plugin/marketplace.json`; Codex reads `.agents/plugins/marketplace.json`.

## Try a local build

Build a wheel, then point the launcher at it with `TUTR_FROM`:

```bash
uv build
export TUTR_FROM="$PWD/dist/tutr_dev-1.0.0rc2-py3-none-any.whl"
```

`TUTR_FROM` takes any `uvx --from` source, such as `git+https://github.com/tutr-dev/tutr@main`.
Start each host from that shell:

- Claude Code: `claude --plugin-dir plugins/tutr`.
- Codex: `codex plugin marketplace add "$PWD"`, then install `tutr` from `/plugins`.

## Change it safely

`make check` runs `scripts/check_plugin.py`.
It validates `plugin.json` against the vendored Agent Plugins 1.0.0 schema in `tests/fixtures/agent-plugins/1.0.0/plugin.schema.json`.
It also requires both manifests to name `tutr` at `tutr.__version__`, and both marketplaces to list only `./plugins/tutr` as `tutr-dev`.

The vendored schema is byte for byte the published `https://agent-plugins.org/schemas/1.0.0/plugin.schema.json`.
That matches tag `v1.0.0` of [agentplugins/agent-plugins-spec](https://github.com/agentplugins/agent-plugins-spec/blob/bd383552095128f6effe895b9257cfd580a6d179/schemas/1.0.0/plugin.schema.json), with SHA-256 `0a4aad95ce337878ad38802ebf0daa3fde76abe3f65400c86bcbb1ec0b3ab883`, under the Apache License 2.0.

Marketplaces do not update installed plugins by themselves.
Bump the plugin version with each Tutr release, so hosts fetch the new launcher.
The launcher's pin, both manifests and the example's `v<version>` tag in the skill must all equal `tutr.__version__`.
