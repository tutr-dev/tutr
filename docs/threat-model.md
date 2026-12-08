---
title: Threat model
description: What Tutr trusts, what it protects, and what the host-attested profile cannot prove.
---

Tutr reads courses written by strangers, fetches them from Git, and writes into a learner's project.
This page names who Tutr trusts, what it defends against, and where its guarantees stop.
Report a way around any guarantee here through [the security policy](../SECURITY.md).

## Who is trusted

| Party | Trusted to | Not trusted to |
| --- | --- | --- |
| The learner | Answer for themselves, and choose what to install and where to work. | Nothing is withheld from the learner about their own work. |
| The host | Run the agent, relay the learner's replies, report checks, and run commands through its own permissions. | Nothing in the `host-attested` profile: Tutr records what the host reports. |
| A course author | Nothing. A course is data. | Run code, grant permissions, choose where files go, or override the learner or host. |
| A Git source | Serve bytes. Tutr pins exactly what it fetched. | Run hooks, filters, submodules or redirects. |

## What Tutr guarantees

- **Installing a course never runs authored code.** Reading, validating, installing and preparing a project only parse files and copy them. Executable files stay executable, but nothing invokes them.
- **Git fetches are fenced.** Only HTTPS is allowed; redirects, hooks, filters, submodules, interactive prompts and inherited `GIT_*` settings are disabled, and each operation times out after 60 seconds.
- **Files stay inside the project.** Every source and target is checked before anything is written, links are copied as ordinary files, and an existing file is never replaced.
- **What was shown is what is kept.** An installed course is pinned by content digest. An upgrade commits exactly the bytes the learner previewed.
- **Tutr never runs a check on its own.** Command checks run only through the host's permission and execution services. When those are missing or refuse, the check records `not-run`. The CLI cannot run command checks at all.
- **Records survive crashes and retries.** Session records are written through an fsynced journal with atomic replace and a file lock. A retried action with the same key applies nothing new.
- **Audiences stay separate.** Rubrics, hints and other tutor-only content never appear in the learner view or on standard error.

## What the host-attested profile cannot prove

`host-attested` is the only profile this release implements.
Under it, Tutr records the host's word and labels it as such.

- **The learner's reply.** `--confirmed-by learner`, and the SDK's learner-input service, are the host saying the learner answered. Tutr cannot tell a relayed reply from one the agent made up.
- **No edits during explain-back.** `--attest-no-edits` is the host saying editing is off. The envelope carries a `host_attested` warning, and progress records the assurance as host-attested.
- **Check outcomes.** An observed check's `pass` or `fail` is the host's report of what it saw.
- **Command isolation.** A host reports its own timeout, read-only and network controls. Tutr discloses missing controls before permission is asked, but cannot test the host's sandbox.

The plugin's skill tells the agent to relay replies honestly; that is guidance, not enforcement.
A host that wants stronger evidence can collect consent in its own interface, such as an MCP elicitation, before reporting it.

## Local MCP

The [reference server](cli.md#serving-a-local-mcp-session) serves installed
courses in the operator's workspace over stdio. Pin it with `--course` if the
client should only access one course. It opens no network listener and
exposes no raw project files, commands, learner replies, quiz keys or rubrics.
It does not supply execution, observation, native edit locks or judgement.
A capable client receives a server-originated confirmation form. The server
does not treat words supplied in tool arguments as consent. The client can
still lie about having asked; form elicitation does not change the assurance profile.

Run the server only for a trusted local client, under an account with the
minimum filesystem access it needs. Authorised actions may write session
state and prepare a declared local project. Do not share a learner workspace
with an untrusted client or expose the stdio server through an unauthenticated
network bridge. A hosted integration needs isolated per-learner state, an
authorisation boundary and a protocol that does not carry private learner replies.

See [host qualification](hosts.md) for what has actually been tested.

## Out of scope

- A host or agent that lies on purpose. Its reports are recorded as its own.
- Another process running as the same user. It can read and change the workspace, the lock and the records; they are not tamper-evident.
- What a learner chooses to run themselves, outside Tutr.
- The model provider the host uses, and what the host sends it.
- Windows and network filesystems, which Tutr does not support.
