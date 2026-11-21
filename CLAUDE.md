# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

Uses [uv](https://docs.astral.sh/uv/); Python >= 3.13.

```bash
uv sync                                  # install deps (and the dev group: pytest, ruff, mypy)
uv run pytest                            # all tests
uv run pytest tests/test_parsers.py -k greenhouse   # a single file / test
uv run ruff check . --fix                # lint first (it also sorts imports)...
uv run ruff format .                     # ...then format
uv run mypy                              # type check src/ (must stay clean)

uv run jobfinder search [--ats greenhouse] [--company <slug>] [--dry-run]
uv run jobfinder init [--force]            # write the config templates in the user's config dir
uv run jobfinder score [--uid <ats:slug:id>]
uv run jobfinder --version
uv run jobfinder delete-jobs [--yes] [--all]   # delete the stored jobs, except liked/applied ones unless --all
uv run jobfinder tui                       # terminal dashboard
uv run jobfinder --config other_dir --data other_data search   # global options go BEFORE the subcommand
```

After any code change, run `uv run ruff check . --fix`, `uv run ruff format .` then `uv run mypy` before finishing (and before each commit), so the code is always linted and formatted.

Scoring needs the env var named by `llm.client.api_key_name` (OpenRouter by default). Tests never hit the network: the HTTP session is faked with JSON from `tests/fixtures/responses/<ats>/`. They never read the real built-in files either: the autouse `builtin_files` fixture points `file_io.DEFAULTS` to `tests/fixtures/defaults/`, the tests' own description of them, so changing a built-in value breaks no test. Only the tests marked `real_defaults` (`tests/test_builtin_files.py`) read the shipped files, to check that they are valid, that the rubric matches `llm_answer.py`, and that the fixture has the same keys: when a key is added to or removed from a built-in file, update `tests/fixtures/defaults/` too. Use the `user_files` fixture (a `UserFiles` on the temporary user directories) and the `build_*` functions rather than reading files.

## Architecture

Two-stage pipeline driven by argparse subcommands, sharing a `Config` and a `StoreClient`:

- `cli.py` builds the parser, loads the merged config and companies (pydantic, `extra="forbid"`, so unknown keys fail at startup), builds the store, then runs the subcommand's async `handler(ctx)` with a `commands.context.Context` (`args`, `config`, `companies_config`, `store`); `init` only gets `args`, before any config exists. Each subcommand lives in `commands/` and exposes `register_parser` + `run`.
- **search** (`search/service.py`, `adapters.py`): for each configured ATS company, fetch with retrying httpx (`search/session.py`: a `_LoggingTransport` under the retry transport logs each failed attempt and, once `http.ats_max_failures` different companies of a host have failed with no answer from it in between, raises `AtsUnavailable` for every further request to it, retries in progress included), parse with the per-ATS parser registered in `ADAPTERS` into the common `Job` model (`models.py`; `description_md` is the description as Markdown, built lazily by the parser only for jobs that pass the filter and are not stored yet, and left out of `content_hash`), filter by `search.locations` and `search.title_keywords`, and add the new jobs to the store (`add_jobs` skips the uids already stored, uid = `ats:slug:id`). Jobs no longer listed are deleted, except those of a company that did not answer, and except the ones the user liked or applied to: those are kept and marked expired (`set_expired`), then restored if they are listed again; an expired job whose marks were removed is deleted by the next full search. Each target ends as `_Fetched` (it answered: its filtered jobs), `_Failed` or `_Skipped` (its ATS was given up, so it was not requested: `_fetch_all` catches `AtsUnavailable`, it never reaches the user): only `_Fetched` says which jobs still exist, so `_store_new` and `_clean` ignore the other two. `search(on_progress=...)` returns a `SearchReport` (new jobs, failed and skipped targets, total; the summary line is its `summary()`) and reports (companies handled, companies to search) from (0, total), as each one answers, fails or is skipped. `score` skips the expired jobs unless given their `--uid`. A job id the store refuses only skips that job. A new ATS = a parser in `adapters.py` + fixtures + tests.
- **score** (`scoring/`): for jobs in storage, builds a prompt from the rubric (the built-in `defaults/matching.yaml` overridden by the user's `matching.yaml`, merged by `rubric.load_rubric`, written without its weights by `message_builder.rubric_text`, the text to reuse for anything else that evaluates a job) and the candidate profile (`profile.md`), calls an LLM through `scoring/providers` (OpenAI-compatible client, selected by `scoring/factory.py`), validates the JSON answer against the model in `llm_answer.py` (criteria and knockouts are hardcoded there: update it together with the rubric; a markdown fence around the answer is tolerated), and stores the score with `put_score`. An unusable answer only leaves that job unscored. The numeric score is computed in code from rubric weights (`ScoreService._compute_score`), never by the model; any triggered knockout yields a null score.
- **Score caching**: a job is re-scored only if the `MetaConfig` differs (model, rubric `version`, hash of profile + rubric content, job content hash). Bump `version` in the rubric yaml whenever you change it.
- **Storage** (`storage/`): `StoreClient` interface (`providers/base.py`), opened with `async with` by `cli.main`, with a SQLite backend (`SqliteStore`, safe for concurrent use), selected by `storage/factory.py` from `storage.type`. API: `add_jobs` (records `found_at`, when the store got the job first; `None` for the jobs stored before schema version 5), `get_job`, `list_job_uids`, `delete_jobs` (cascades to scores), `put_score`, `set_applied` / `set_liked` / `set_expired` (date the user applied / liked, date the job left its ATS, cascade too), `list_jobs_with_scores`, `top_scored`; errors are `StoreError`. New backends must pass the contract tests in `tests/test_store.py` (add them to its `backend` fixture); what is specific to one backend goes in its own test file.
- **Logo** (`logo.py`): the 3-line half-block wordmark and the tagline of the TUI header (`LOGO_SMALL_LINES`, `TAGLINE`). The wordmark at the top of README.md is static text: change both together.
- **Filtering** (`job_query.py`): `JobFilter` + `select_jobs` (filter and sort stored jobs, sectors from `company_tags(config)`) are used by the TUI: keep the filtering rules there, not in the UI code.
- **TUI** (`tui/`, `commands/tui.py`): `jobfinder tui` runs a Textual app (`tui/app.py`) straight on the store (no HTTP): filters in a sidebar, job table, and the selected job as Markdown (`tui/detail.py`, description from `description_md`). Like / applied / open from the keyboard, and scoring (`s` one job, `x` cancel) through a `Runner` (`runner.py`: one run at a time of an async task given a `ProgressCallback`, with its status, progress, result, `wait()` and `cancel()`; not tied to the scoring), with `ScoreService.score(on_progress=...)` feeding the progress line; `scoring.build_scorer` builds the service for the `score` and `tui` commands, the scorer being rebuilt inside each task the TUI starts, so the API key and the profile/rubric files are read then. When the app closes, Textual removes the widgets before it stops the timers and the message handlers: every handler or timer callback that queries a widget gets `@_until_closed`, which ignores `NoMatches` once the app is no longer running (`tests/test_tui.py` calls each one after the app is closed). Textual is a regular dependency, imported lazily by the `tui` command only (it is slow to load); tested with Textual's `run_test` pilot.

## Notes

- Config model: `defaults/` (embedded `config.yaml`, `companies.yaml`, `matching.yaml`) are merged under the user's files (`config.py`, `dict_merge.py`: mappings merged, lists replaced); `templates/` are what `init` copies: all optional, mostly commented, with a real use case (`tests/test_templates.py` turns the commented examples on and checks they are valid, so a prose line must not start with `word:` or `- `). Every user file goes through `UserFiles` (`user_files.py`, built once by `cli.py` with `UserFiles.locate`: `--config` / `--data`, `JOBFINDER_CONFIG_PATH` / `JOBFINDER_DATA_PATH`, else `platformdirs`): the only place that knows the file names, their paths and how to read them (the YAML files are optional, the profile is required); the files are decoded by `file_io.py`, which also reads the built-in ones. Each model has a pure `build_*` (built-in file merged with a mapping: `build_config`, `build_companies_config`, `build_rubric`) and a `load_*(user_files)` that reads the user's file and turns any reading or validation error into a `ConfigError` naming it (`errors.readable_errors(path)`); the store only gets its `db_path`. Both folders are inside the wheel: check it after touching the packaging.
- Typing: every function is annotated (`mypy` has `disallow_untyped_defs`). `from __future__ import annotations` only where a module needs it (imports under `TYPE_CHECKING`, forward references); `.gitattributes` keeps the files in LF.
- Imports: absolute only (`from jobfinder.scoring.rubric import ...`), enforced by ruff (`TID252`); inside the package import from the defining module (`jobfinder.config`), not from the package root, which is the public API for tests and users.
- Errors: what the user can fix (invalid config, invalid rubric, missing profile/API key, storage, no terminal for a prompt) is a `JobfinderError` (`errors.py`: `ConfigError`, for every user file the rubric and the profile included; `ScorerSetupError`, which `build_scorer` raises listing every problem at once, and its `ApiKeyError`; `StoreError`). Raise it where it is detected, with a message saying how to fix it; never `sys.exit`, `print` or log-and-exit there. `cli.main` is the only place that exits: it prints `exc.report()` (no traceback, exit code 1) and returns 130 on Ctrl-C; the TUI shows `str(exc)` in a notification. Anything else is a bug and keeps its traceback. `print`/`input` are for the commands that talk to the user (`init`, `delete-jobs`); everything else uses `logging`.
- README.md is the user documentation and must match the app: when a command, an option, a key of the TUI, a config key or a default changes, update it in the same branch (the TUI section comes first on purpose, it is the product we expose). There is no roadmap section.

## Git rules

- Never commit nor push on master.
- For every task, create a dedicated branch `claude/<subject>` from up-to-date master.
- Make small and clear commits so your dev is easy to read, then push with `git push -u origin <branch>`.
- Never use --force.
- Never merge to master.