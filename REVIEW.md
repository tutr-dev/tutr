# How to review a pull request here

This page tells a reviewer what to check, how to tell a blocking problem from a nit, and how to write findings. The reviewer is never the author, and always starts from a fresh context. Every finding must cite evidence, so the author can act on it without guessing. The verdict goes on the first line of the review.

<!-- Starter file copied by generate-milestone when it creates a new build repository.
     Read by: the independent reviewer of every pull request.
     Length budget: under 700 words. Add repository-specific checks under "Also check here". -->

## What to check

1. **It does what the theme asked.** Compare the change with the theme issue's "Done when" list and the plan's acceptance. Run the commands yourself.
2. **The checks pass.** Run `make check` and read the exit code.
3. **It is proven.** "How it was proven" in the pull request holds real output, and you can reproduce it.
4. **It stays in scope.** Nothing unrequested: no extra features, refactors or files.
5. **The seams hold.** Interfaces the next theme depends on match the plan's names and shapes, including empty and error cases.
6. **Tests prove the contract.** Each new test failed before the change, for the stated reason. Each negative case asserts its exact set of findings, never membership, and each finding names the rule the source of truth assigns.
7. **It reads well.** The pull request opens with a plain summary, uses no bare codes, and code comments explain the non-obvious why.
8. **Nothing leaks.** No secrets, personal data or private names.

## Blocking or a nit

- **Blocking:** the change is wrong, unproven, out of scope, breaks a check, breaks a seam, or would mislead a reader. It must be fixed before merge.
- **Nit:** a matter of taste or polish that does not change behaviour. The author may decline it with a reason.

If you are unsure, say so and explain what would settle it. Do not mark a guess as blocking.

## How to write a finding

Report a defect class, not just one instance. Each finding has five parts: the class, the source-of-truth line that decides it, every instance found, the evidence, and what would fix the whole class. Evidence is a file and line, a command and its output, or a failing check.

```text
Blocking: timelines can show updates out of order.
Source of truth: the theme issue's Done when, "updates are listed newest first".
Where: app/status_page.py, in render_timeline; app/feed.py, in build_feed.
Evidence: `make check` passes, but loading /incidents/7 shows "Investigating" above "Resolved".
Fix: sort by posted time, newest first, in both places, with one test that checks every list of updates.
```

## The verdict

The first line of the review file is the current verdict, exactly one of these, where `<n>` is the round:

```text
Verdict (round <n>): approved
Verdict (round <n>): changes-needed
```

Any blocking finding means `changes-needed`. Nits alone never block.

## Also check here

*Add checks specific to this repository below, one line each, with the reason.*
