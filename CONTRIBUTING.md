# Contributing

Thanks for your interest in contributing. This project is part of an active development portfolio; APIs and behavior may change between releases. Issues and PRs are welcome.

## Pick an issue

- All open work is on the public roadmap board: https://github.com/orgs/cryptuon/projects/1
- Labels: [`good first issue`](https://github.com/cryptuon/dgbit/labels/good%20first%20issue) marks small, self-contained items; [`help wanted`](https://github.com/cryptuon/dgbit/labels/help%20wanted) marks work the maintainers would welcome; [`agent-ready`](https://github.com/cryptuon/dgbit/labels/agent-ready) marks issues that name the files involved and have "Done when" criteria, suitable for a coding agent.
- Comment on an issue to claim it before you start, keep each PR to one issue, and link it with `Fixes #N`.
- [`AGENTS.md`](AGENTS.md) lists the exact install, lint and test commands (the same ones CI runs) and the project layout.
- Organisation-wide guidelines: https://github.com/cryptuon/.github/blob/main/CONTRIBUTING.md
- Questions are welcome in [Discussions](https://github.com/cryptuon/dgbit/discussions/categories/q-a).

## Local setup

```sh
pip install -e ".[dev]"
ruff check .
cd dgbit-api && pytest tests/
```

Tests must run offline. Never use real API keys or place real orders in tests; mock pybit as in `dgbit-api/tests/test_bybit_v5.py`.

The default suite excludes tests marked `network`. CI runs on Python 3.11,
3.12 and 3.13. To reproduce the offline run and see uncovered lines in all
four packages, run the following from the repository root.

```sh
cd dgbit-api
pytest tests/ --disable-socket --allow-unix-socket \
  --cov=dgbit_api --cov=dgbit_services --cov=dgbit_data --cov=dgbit_core --cov-report=term-missing
```

Unix sockets are allowed for local event loops; exchange connections remain blocked.
On Windows, replace `--disable-socket --allow-unix-socket` with
`--allow-hosts=127.0.0.1,::1` to allow asyncio's loopback sockets while
blocking external connections.
To explicitly run the live, public-data checks (requires network access, no keys or orders):

```sh
pytest -m network tests/test_adapters.py
```

Mark new live exchange checks with `@pytest.mark.network` and add mocked equivalents
to the default suite. Both the root and API pytest configurations register this marker.

## Reporting issues

When opening an issue, please include:

- The version (or commit) you're on
- Your platform / language runtime version
- A minimal reproduction
- What you expected vs. what happened

If you have a fix or workaround, mention it — even partial information helps.

## Pull requests

1. **Fork** the repository and create a feature branch from `main`.
2. **Make focused changes**: keep each PR scoped to one logical change.
3. **Add tests** for new behavior or bug fixes when there's a reasonable place to put them.
4. **Run existing tests** locally and ensure they pass.
5. **Write a clear commit message** that explains *why* the change is needed, not just *what* changed.
6. **Open a PR** with a description that covers motivation, approach, and any tradeoffs.

Smaller, well-described PRs are merged faster than large multi-purpose ones.

## Code style

- Match the existing style in the file you're editing.
- If the repo has a formatter or linter configured (`rustfmt`, `black`, `prettier`, etc.), run it before pushing.
- Add type annotations where the language supports them.
- Avoid drive-by reformatting unrelated code in the same PR.

## Tests

- Add tests for new behavior when there's a reasonable place to put them.
- Update tests that the change breaks rather than deleting them; if behavior is genuinely deprecated, document why in the PR.

## Documentation

- Update the README or docs site (`documentation/`) when public behavior changes.
- New features that are reachable from the public API need at least a one-paragraph note.

## Areas that need help

- Documentation polish and missing examples
- Test coverage on edge cases
- Platform-specific bug reports
- Real-world usage notes

## Releasing

Maintainers only. Move the `[Unreleased]` entries in `CHANGELOG.md` (and its copy in `documentation/docs/reference/changelog.md`) under a new `## [X.Y.Z] - YYYY-MM-DD` heading, bump the version in `pyproject.toml`, and merge that to `main`.
Then tag the merge commit `vX.Y.Z` and push the tag (`git tag vX.Y.Z && git push origin vX.Y.Z`).
The release workflow creates a **draft** GitHub Release with that `CHANGELOG.md` section as its notes, and fails if the section is missing.
Check the draft on the Releases page and publish it; publishing starts `publish.yml`, which uploads the package to PyPI. The tag also triggers the Docker image build.

## Code of conduct

This project follows the [Cryptuon code of conduct](https://github.com/cryptuon/.github/blob/main/CODE_OF_CONDUCT.md). In short:

- Be respectful and constructive.
- Focus on technical merit.
- Help others learn and improve.
- Don't tolerate harassment.

## Questions

Ask in [Discussions](https://github.com/cryptuon/dgbit/discussions) if you're unsure about:

- Whether a contribution is in scope
- How to set up the development environment
- Architecture or design decisions
- Whether a feature is planned

Reaching the maintainers privately: **contact@cryptuon.com**. Security findings go in public issues with the `security` label by default; see [SECURITY.md](SECURITY.md) for the private option.
