# Agent Courses contracts

The new [host-attested RC1 data](host-attested-rc1/PROVENANCE.json) has a separate immutable schema namespace.
Its candidate label requires `contract_revision: host-attested-rc1` and an explicitly selected installation profile.
The [reviewed candidate source](https://github.com/agentcourses/agentcourses/tree/7ba8465397c16f8a87442326b9693442a6d77c3f) is pinned in its provenance.
This development candidate is unreleased; the pin is not release evidence.

## Retained stable contract

These schema bytes come from [Agent Courses at the pinned commit](https://github.com/agentcourses/agentcourses/tree/80231c65ca5486413907a8c80663acf93da821f2/schemas).
They define the supported 1.0.0 course format.
[Provenance and SHA-256 hashes](PROVENANCE.json) record their source and exact bytes.
The [Apache 2.0 licence](LICENSE) applies to this upstream data.

The published examples and identity vectors are retained unchanged in `tests/fixtures/contracts/examples/` as development data.
Listing-only identity vectors use a private in-memory entry representation because some filesystems cannot hold those names.
This test representation is not a public SDK operation.
No upstream authoring or validation implementation is imported by Tutr.
