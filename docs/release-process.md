# Making a release

1. `make check` passes, and so does CI on `main`.
2. The version stands in `pyproject.toml`, in the packages, in `apps/dashboard/package.json` and in `CHANGELOG.md`.
3. The changelog says what changed for users, and what they have to do about it.
4. Tag it: `git tag -a v1.0.0 -m "Agent Reliability Lab 1.0.0" && git push origin v1.0.0`
5. Write the release on GitHub, with the text of the changelog.

Tags are never moved. A mistake gets a new version.

There is no package on PyPI. People install from this repository, so `main` has to work at any time.

## What a release must not contain

- Numbers that no run produced: no example scores in the dashboard, no badges that are only a picture.
- A scenario that `agentlab selftest` does not prove.
