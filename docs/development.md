# Development and tests

Part of [py-tbparse](https://github.com/DDSNA/py-tbparse).

```bash
pip install -e ".[test]"
pytest
```

## Running the tests like CI

CI runs plain `pytest -q`. Two things make a local run differ from that and hide failures:

- `python -m pytest` puts the current directory on `sys.path`; plain `pytest` does not. A test file that does `from tests.schema_check import ...` passes under `python -m pytest` and fails in CI.
- A venv with `pip install -e .` points at one checkout. Run its `pytest` inside a git worktree and it imports the other checkout's `py_tbparse`, so the tests judge the wrong code.

Use the script, which runs plain `pytest` with `PYTHONPATH` set to the checkout it lives in:

```bash
scripts/ci-like-tests.sh                        # whole suite
scripts/ci-like-tests.sh tests/test_audit.py    # arguments go to pytest
PYTEST=/path/to/venv/bin/pytest scripts/ci-like-tests.sh
```

or by hand: `PYTHONPATH=$PWD pytest -q`. `tests/conftest.py` stops the run with a message when `py_tbparse` is imported from a different source checkout than the tests (set `TBPARSE_ALLOW_OTHER_CHECKOUT=1` to do that on purpose; an installed wheel is not affected).

Rules for test files, because CI runs on Windows too:

- Import a helper from `tests/` with `sys.path.insert(0, str(Path(__file__).parent))` and then `from schema_check import ...`. Never `from tests.x import ...`; there is no `tests/__init__.py`.
- Build file URLs with `Path.as_uri()`, never by gluing `file://` and a path together; paths like `C:\...` break the glued form.

The sample workbooks in `tests/fixtures/` come from the R package. `tests/fixtures/public/` holds real workbooks from Tableau's own [document-api-python](https://github.com/tableau/document-api-python) (MIT), used by the smoke tests.

`tests/corpus/` lists 200 more real workbooks from public repositories with MIT, Apache-2.0, ISC or CC0 licences, for integration tests and as examples (manifest, licence texts and where each file came from are in its README). The files themselves are not in git (about 26 MB): run `python scripts/fetch_corpus.py` to download them, checked against the manifest. `tests/test_corpus.py` then runs every feature over all of them; it skips when they are not fetched. About 46 tests need them and every one carries the `corpus` marker (applied in `tests/conftest.py`): after fetching, `pytest -m corpus` runs just those, and `pytest -m "not corpus"` leaves them out. The pull-request CI does not fetch the corpus, so those tests are a local check there. The `Corpus` workflow (`.github/workflows/corpus.yml`) fetches the files (cached by the manifest hash) and runs `pytest -m corpus` on Ubuntu every Monday and on demand (Actions, Corpus, Run workflow); it fails if the download or any test fails, or if a corpus test is skipped.

The GUI tests run the page in headless Chromium through Playwright and fail on any JavaScript error. They skip if the browser isn't installed. To run them:

```bash
pip install -e ".[test,browser]"
playwright install chromium         # add --with-deps if you have root
./scripts/setup-browser-libs.sh     # without root, this unpacks the system libraries locally
pytest tests/test_gui_browser.py
```

## Blocking pushes to main

`scripts/git-hooks/pre-push` refuses any push whose remote ref is `refs/heads/main` or `refs/heads/master`, which also covers force pushes and deletions of those branches. Pushes to other branches go through. It is not enabled by default; to turn it on in a clone, either point git at the folder:

```bash
git config core.hooksPath scripts/git-hooks
```

or copy it: `cp scripts/git-hooks/pre-push .git/hooks/pre-push` (in a linked worktree, use the `hooks` folder of the main `.git`). `git push --no-verify` skips it, so it stops mistakes, not a determined push. Branch protection on `main` in the GitHub repository settings is the stronger option, because the server enforces it; that setting belongs to the repository owner.

## Errors

Library code raises a class from `py_tbparse.errors` (or a feature class that derives from one), not a bare `ValueError`; the command line turns the class into an exit code (`errors.exit_code_for`). Pick the class like this:

- `UsageError` when the problem is knowable without opening a file: a bad option value, an unknown format or rule id, a wrong output extension.
- `InputError` when a file, or a name inside a file, cannot be used: missing columns in a mapping CSV, a `.twbx` without a `.twb`, an unknown sheet.
- A refusal (exit 5) or an integrity problem (exit 6) raises a subclass with two parents, the feature class first: `class SliceStrictError(SliceError, RefusedError)`.
- No plain `ValueError` is raised in the package any more: programmer errors (a scope name in code, a rule registered twice, a heading level, a table row width) are `UsageError`. `tests/test_error_categories.py` checks that the allow list stays empty.

New messages follow the rules in the 0.6.0 plan (section 5): one sentence, what failed then which value, the path or value last, no trailing full stop, no error numbers. Existing messages are not reworded.
