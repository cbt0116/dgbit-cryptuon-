# Contributing

Start with the [contributor guide](https://github.com/cryptuon/dgbit/blob/main/CONTRIBUTING.md)
for the pull request process. [AGENTS.md](https://github.com/cryptuon/dgbit/blob/main/AGENTS.md)
maps the codebase and lists the commands used in CI.

## Pick an issue

1. Check the [roadmap](https://github.com/orgs/cryptuon/projects/1) or browse
   [open issues](https://github.com/cryptuon/dgbit/issues). Issues labelled
   [agent-ready](https://github.com/cryptuon/dgbit/labels/agent-ready) include
   acceptance criteria.
2. Check the comments and open pull requests, then comment to claim an issue.
   Create a branch from `main` on your fork.
3. Add offline tests for behaviour changes. Mock exchange calls and keep real
   credentials and orders out of tests and examples.
4. Open one pull request per issue. Include `Fixes #N` with the issue number
   and describe what you tested.

## Preview the docs

Edit pages in `documentation/docs/` and register new pages in
`documentation/mkdocs.yml`. From the repository root in a virtual environment, run

```sh
python -m pip install -e ".[docs]"
cd documentation
python -m mkdocs build --strict
python -m mkdocs serve
```

Open the local URL printed by MkDocs and check the navigation and links.
The static build goes into `documentation/site/`. Leave that directory out
of commits.

## Publishing to docs.cryptuon.com

The [Documentation workflow](https://github.com/cryptuon/dgbit/actions/workflows/docs.yml)
builds changes to `documentation/` or the workflow itself. Pull request builds
are previews. A push to `main` produces a versioned site for the
[central Cryptuon docs](https://docs.cryptuon.com/). Merging a change alone
does not update the public site. This repository has no GitHub Pages deploy
step or scheduled publication.

For a documentation release, the central site maintainer can publish a verified
build as follows.

1. Select the successful **push** run on `main` for the revision to publish.
   Download `dgbit-docs-push-<commit SHA>` from its **Artifacts** section.
   Never publish a pull request preview.
2. Extract the archive and check that `revision.txt` matches the run's commit.
   Publish the contents, including `index.html`, `assets/` and `revision.txt`,
   at the central site's `/dgbit/` path. Keep other projects' paths intact.
3. Verify that [the public revision](https://docs.cryptuon.com/dgbit/revision.txt)
   matches the commit and open [Contributing](contributing.md) from the live
   home page. If the revision is missing or stale, share the workflow run URL
   and expected commit with the maintainers in
   [Discussions](https://github.com/cryptuon/dgbit/discussions).
