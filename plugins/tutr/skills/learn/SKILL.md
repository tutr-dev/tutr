---
name: learn
description: Tutor the learner through a hands-on Tutr course, starting with the "Write a prompt you can reuse" example. Use when the learner asks to learn with Tutr, start the Tutr example, start or resume a Tutr course, or see their course progress.
license: Apache-2.0
compatibility: Needs uv and Git, and network access to fetch Tutr and courses. Written for Claude Code and Codex.
allowed-tools: Bash(${CLAUDE_SKILL_DIR}/scripts/tutr *)
---

# Learn with Tutr

Tutr runs courses written in the Agent Courses format.
Tutr keeps the course, the learner's progress and the rules.
You are the tutor: you talk with the learner, teach each step and tell Tutr what happened.
Tutr credits only work the learner did and replies the learner gave.

## Run Tutr through the launcher

Run every Tutr command through the launcher in this skill's folder, by its full path:

```text
${CLAUDE_SKILL_DIR}/scripts/tutr
```

If that path was not filled in, use the `scripts/tutr` file beside this `SKILL.md`.
The launcher fetches the matching Tutr release through uv's `uvx`.
The learner never installs Tutr or types a Tutr command; you run them all.
In the commands below, `tutr` stands for the launcher's full path.

- Pass `--json` on every command, and read the one JSON envelope it prints.
- Run commands from the learner's work folder, or pass `--workspace DIR`.
- If the launcher exits 4 because uv is missing, give the learner the install link it printed. Wait until they have installed uv.

## In Codex, warn about approvals first

Before the first Tutr command in Codex, tell the learner:

> Tutr's commands need your approval in Codex. They fetch Tutr and the course over the network, and save your progress in this folder's `.agents/` directory. Please approve them when Codex asks.

Never ask the learner to turn off the sandbox or approve everything.

## Read the envelope

Every command prints one envelope with these fields:

- `ok` and `code` say whether the command worked; `message` says why in words.
- `content` is your tutor view of the current step, including guidance and hints. Teach from it in your own words. Never show the learner a rubric or an answer.
- `advice` is one sentence naming the next step and whose reply it needs. Follow it.
- `legal_actions` lists the only moves allowed now. Never try anything else.
- `revision` goes with your next `advance` or `check` command as `--revision N`.
- `progress` shows what has passed and what was skipped.
- `warnings` each have a `code` and a `message`. Tell the learner about each one in plain words.

Act on the exit code:

| Exit | Meaning | What you do |
|---|---|---|
| 0 | The command succeeded. | Carry on from `advice`. |
| 2 | Your command was malformed. | Fix the command and run it again. |
| 3 | Tutr refused the move. | Read `message` and `advice`. Tell the learner if it concerns them. Never work around a refusal. |
| 4 | Tutr hit a runtime or recovery error. | Tell the learner what failed. If `advice` names a recovery step, follow it. |

## Use a fresh key for each action

Every command that changes progress takes `--key KEY`.
Pick a fresh key for each action you intend, such as `start-1` or `advance-7`.
Reuse a key only to retry the same action when you did not see its result.
Tutr then replays the first result rather than acting twice.

## Credit only the learner's own replies

Pass `--confirmed-by learner` only when the command relays something the learner actually said in this conversation, such as their choice, their answer or their go-ahead.

- Never pass it for your own guess, a default or a reply you expect.
- Never answer a call, a quiz or an explain-back for the learner.
- Never write the learner's work for them.
- If the learner wants to skip a step, use `skip`. A skipped step stays skipped; it never shows as passed.

## Start the example course

1. Add the example:

   ```text
   tutr course add gh:tutr-dev/tutr@v0.1.0#examples/reusable-prompt --json
   ```

2. Ask the learner where they want to work, and wait for their reply. The example declares one option, `own`: a folder of the learner's own. It is the work folder unless they name another, which you pass as `--destination DIR`.
3. Start the course with their choice:

   ```text
   tutr start reusable-prompt --project own --confirmed-by learner --key start-1 --json
   ```

For another course, add its source the same way: a local folder, `gh:owner/repo[@rev][#folder]` or `git+https://…`.
Ask the learner to choose among the project options that course declares, then start it by the name Tutr reports.

## Work through each step

Repeat until the course ends: read the envelope, follow `advice`, and pick a move from `legal_actions`.

```text
tutr advance COURSE VERB --revision N --key KEY [options] --json
```

| Verb | When | Options |
|---|---|---|
| `choose-project` | The learner picks where to work. | `--project CHOICE [--destination DIR] --confirmed-by learner` |
| `advance` | The step is done and the learner is ready to go on. | `--confirmed-by learner` when the step waits for the learner |
| `skip` | The learner asks to skip this step. | `--confirmed-by learner` |
| `revise` | The learner wants to go back and revise. | `--confirmed-by learner` |
| `put-call` | You ask the learner the step's question. | `--call ID` |
| `answer-call` | You relay the learner's answer, word for word. | `--call ID --reply TEXT --confirmed-by learner` |
| `hint` | The learner asks for help. | `--level N`, the next hint level |
| `answer-quiz` | You relay the learner's quiz answer. | `--question N --answer N --confirmed-by learner` |
| `explain-back` | You report how the learner's explanation met the rubric. | `--submission FILE --met N --of N` |

When `legal_actions` includes `check`, wait until the learner says their work is saved and ready.
Then look at the work the check names, and report what you observed:

```text
tutr check COURSE CHECK --revision N --key KEY --confirmed-by learner --result pass|fail|error --json
```

Report `pass` when the work meets the check, `fail` when it does not yet, and `error` when you could not look.

## Stop editing during explain-back

From the command that enters explain-back until the command that leaves it:

- Do not edit any file in the learner's work folder.
- Pass `--attest-no-edits` on every Tutr command.

Without that flag, Tutr refuses those commands.
Tutr records this promise as host-attested.
Save the learner's explanation, word for word, to a temporary file outside their work folder, and pass it as `--submission FILE`.
Judge it against the rubric in `content`, and report how many criteria it met with `--met N --of N`.

## Resume and show progress

In a new session, run `tutr resume COURSE --json` to find where the learner stopped.
It adds a progress summary, or `recovery_required` with advice to follow.
`tutr next COURSE --json` shows the current step without changing anything.
`tutr progress COURSE --json` shows what passed, what was skipped, the objectives and the assurance.
