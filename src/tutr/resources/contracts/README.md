# Pinned Agent Courses contracts

These schema bytes come from [Agent Courses at the pinned commit](https://github.com/agentcourses/agentcourses/tree/80231c65ca5486413907a8c80663acf93da821f2/schemas).
They define the supported 1.0.0 course format.
[Provenance and SHA-256 hashes](PROVENANCE.json) record their source and exact bytes.
The [Apache 2.0 licence](LICENSE) applies to this upstream data.

The published examples and identity vectors are retained unchanged in `tests/fixtures/contracts/examples/` as development data.
Listing-only identity vectors use a private in-memory entry representation because some filesystems cannot hold those names.
This test representation is not a public SDK operation.
No upstream authoring or validation implementation is imported by Tutr.
