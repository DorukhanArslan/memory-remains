# Develop and test

Use Python 3.11 or later. Run these commands from the checkout.

```sh
uv sync --frozen
uv run --frozen ruff check .
uv run --frozen python scripts/rename_project.py --check
uv run --frozen pytest -q --ignore=tests/equivalence
uv run --frozen pytest -q tests/equivalence/test_current_target.py
uv run --frozen python scripts/check_distribution.py
```

The distribution check builds the wheel and source archive. It installs each package in a clean environment and tests a consumer outside the checkout.

The **Current OpenClaw memory comparison** workflow also tests interrupted writes, workspace isolation, and secret masking against the pinned release. Download the test results from the workflow artifacts. For a release, run the comparison command with `--full` in place of `--smoke`. The JSON report lists every required suite and case. A missing suite, skipped case, failed assertion or open release behavior keeps the gate closed.

## Try a candidate before publication

Pass an empty directory to `uv run --frozen python scripts/check_distribution.py --out-dir /tmp/checked-distributions`. In a clean virtual environment, install the wheel from that directory. Follow the [starter guide](integrations/README.md) from a writable directory outside the source tree. Keep the wheel and source archive from a PR separate from the artifacts the publish workflow reads from `main`.

## Rehearse a release without publishing

Open **Actions → [Release dry run](https://github.com/DorukhanArslan/memory-remains/actions/workflows/release-dry-run.yml) → Run workflow**, choose `main` and leave both fields blank. With GitHub CLI, pass an empty input object.

```sh
echo '{}' | gh workflow run release-dry-run.yml --ref main --json
```

For each blank field the rehearsal looks for the newest successful run with an available artifact for the exact `main` commit being rehearsed.

- `package_run` uses **Offline package checks**.
- `comparison_run` uses **Current OpenClaw memory comparison**. The report must confirm a passing full comparison for the same commit. A newer smoke run does not hide an older full result.

If a result is missing, the rehearsal waits for a matching check already in progress or starts the missing workflow on `main`. It always requests `full=true` for a new comparison. When both checks are missing, it starts both before waiting. Concurrent rehearsals of the same commit are serialized so they can reuse the results.

Only the dispatch job has `actions: write`. It checks that `main` still points to the requested commit before each dispatch and records the run ID returned by GitHub. The read-only wait job tracks the exact IDs for up to 100 minutes. A failed, cancelled, timed-out or mismatched run stops the rehearsal. Staging also verifies the artifacts and the full report before the preview. If `main` moves before a required dispatch, start a new rehearsal on the new commit.

To pin either run, enter the ID after `/actions/runs/` in its URL. The other field can stay blank. An invalid override stops the rehearsal before it starts another check. This command pins the comparison and lets the rehearsal find or start the package run.

```sh
gh workflow run release-dry-run.yml --ref main -f comparison_run="$COMPARISON_RUN"
```

The run summary links to the selected runs and shows the commit, PyPI status and four SHA-256 hashes. The `release-assets-dry-run` artifact is available for one day. Actual publication still requires both IDs.

The rehearsal shares the [staging job](../.github/workflows/stage-release.yml) with publication. It downloads the bundle in fresh jobs, checks `SHA256SUMS` and runs `uv publish --dry-run` against a loopback address with Trusted Publishing disabled. If the version is already on PyPI, both archives must match. A version lookup returning HTTP 404 is reported as unpublished. Other lookup errors fail the run.

GitHub Release uploads and retries are simulated in memory. The rehearsal has read-only access to repository contents, never enters the `pypi` environment and creates no tag or Release. It cannot serve as proof of publication. A real release is still needed to exercise OIDC, the release event and upload permissions.

## Publish `memory-remains`

Before publishing a new version, verify that the PyPI trusted publisher matches the current GitHub repository, `publish.yml` and the `pypi` environment. If the repository name changes, update the publisher on PyPI. The published 0.2.0 wheel uses `memory_core`. Versions 0.3.0 and later support both `memory_remains` and `memory_core`.

1. Run **Offline package checks** and **Current OpenClaw memory comparison** with `full=true` on the same `main` commit. Package checks use Python 3.11 and 3.12. The 3.12 job retains the tested wheel and source archive.
2. Run both [live tests](#check-a-live-conversation) on that commit. Record the commit, model IDs and results. Keep the package hashes and comparison report with the release.
3. Check that the archives are `memory_remains-<version>-py3-none-any.whl` and `memory_remains-<version>.tar.gz`. Run [**Publish tested distributions**](../.github/workflows/publish.yml) on the verified commit. Set `package_run` and `comparison_run` to the two successful run IDs from step 1.
4. Compare the PyPI SHA-256 hashes with the tested archives. Install the exact release of `memory-remains` from PyPI in a clean environment and run [the portable example](../examples/portable_memory.py).
5. Tag the verified commit as `v<version>`. From your maintainer account, publish a GitHub Release with the release notes for that tag. Check that **Attach verified release assets** succeeds.

### GitHub Release assets

The verification job in `publish.yml` stores the tested wheel, source archive, `SHA256SUMS` and `comparison.json` in an immutable `release-assets` Actions artifact. `SHA256SUMS` lists the wheel first and the source archive second, using bare filenames. Only the two distributions go to PyPI.

When you publish the GitHub Release, [`release-assets.yml`](../.github/workflows/release-assets.yml) looks for exactly one successful `publish.yml` run on `main` at the tagged commit. It verifies the full comparison report and checks both hashes against PyPI before attaching all four files. This requires a release that allows uploads after publication.

Releases published with `GITHUB_TOKEN` do not trigger this workflow. To retry or start it manually, set `TAG` to the published release’s tag and run `gh workflow run release-assets.yml --ref "$TAG"`. The tagged version must include this workflow and its `release-assets` artifact must still be available. The workflow skips identical files, stops on a conflicting file and never republishes to PyPI.

## Run the console

```sh
python -m pip install ".[demo]"
python -m uvicorn demo.app:app --port 3000
```

Open [the local console](http://127.0.0.1:3000). Enter `/remember Our project review is on Thursday.` and then `/search project review`. Select the citation to see the saved note.

## Check a live conversation

For OpenRouter, we recommend GPT-6 Luna for the LangGraph agent and text-embedding-3-small for embeddings. Set `OPENROUTER_API_KEY` in your shell. The command passes the key to both OpenAI-compatible clients for this run only. OpenRouter may charge for these calls.

```sh
OPENAI_API_KEY="${OPENROUTER_API_KEY:?Set OPENROUTER_API_KEY}" \
OPENAI_BASE_URL=https://openrouter.ai/api/v1 \
OPENAI_MODEL=openai/gpt-6-luna \
OPENAI_EMBEDDING_MODEL=openai/text-embedding-3-small \
MEMORY_REMAINS_LIVE_OPENAI=1 \
  uv run --frozen pytest -q -rA \
    tests/integration/test_langgraph_agent_live.py \
    tests/integration/test_openai_embedding_live.py
```

For another OpenAI-compatible provider, substitute its key, base URL and model IDs. Check that both tests pass without skips. The fresh LangGraph agent must retrieve the saved fact from the source note. The embedding search must return `MEMORY.md` as the first result. [Compatibility](openclaw-2026-12-4.md#reproduce)
