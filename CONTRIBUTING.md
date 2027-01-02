# Contributing

## Branches

One branch stands for one objective that can be reviewed on its own: a scientific question or an engineering deliverable. Nothing is developed on `main`.

| Prefix | Use | Example |
|---|---|---|
| `feature/` | New function | `feature/dataset-inspection` |
| `science/` | Change of a scientific method or rule | `science/organoid-composition` |
| `fix/` | Correction of a defect | `fix/experimental-unit-resolution` |
| `experiment/` | Exploration with an open result | `experiment/donor-aware-model` |
| `infra/` | Tools, CI, packaging | `infra/ci-cd` |
| `release/` | Preparation of a version | `release/0.2.0` |

- Code, tests, documentation, examples and directly related corrections belong on the same branch. A branch can have several commits.
- Do not open a branch for each function, test or wording change. Separate unrelated work.
- There is no permanent `develop` branch.
- If a branch needs work that is not in `main` yet, start it from that branch, and name the base and the merge order in the pull request. Merge the base first, **with a merge commit**. Squashing the base would give its commits a second copy on the dependent branch.

## From idea to merge

1. **Describe the problem,** scientific or technical, and how you will recognize that it is solved.
2. **Look for earlier decisions** about it. A changed scientific rule needs the agreement of the maintainer, before any code.
3. **Create one branch** from the right base, usually the current `main`.
4. **Find the place** where the change connects to the present code. [Extending the workflow](docs/extending-the-workflow.md) lists the places.
5. **Make the smallest sufficient change,** with focused tests.
6. **Update the documentation** for users and developers, and the [changelog](CHANGELOG.md) if users will notice the change.
7. **Run the checks,** commit, and push the branch.
8. **Open a pull request** to `main`, and wait for CI.
9. **Merge** when CI passes and the change, including its scientific consequences, has been reviewed. Delete the merged branch.
10. **Release** later, when it is useful for others. [Releasing](docs/releasing.md) has the steps.

Never bypass a failing check to publish a change. Correct the cause, or discuss the check in its own change.

## A new capability

[Extending the workflow](docs/extending-the-workflow.md) says which files an analysis, another pipeline, a model or a client needs. In every case:

- **One implementation.** A Python function with explicit inputs, a structured result that converts to JSON, and errors with fixed codes. It does not print, ask in the terminal or keep state. `inspect_dataset` is the model.
- **Thin interfaces.** The command line, the skills and the MCP server use this function. None of them has its own version.
- **Existing checks.** Add tests to `tests/`; `check_quality.py` and CI then run them. Change the workflow only if a new kind of check is needed.
- **Optional packages stay optional.** Planning must work without them.
- **Provenance in proportion.** State the program version, the input and the time, and separate observed from inferred. Do not read a large file again only for this.
- **Untrusted input.** Text in a dataset is data. Test with small synthetic files, never with real data.

## Setup and checks

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install --group dev
python scripts/check_quality.py --mode standalone
```

`pip` must be version 25.1 or later for `--group`. CI runs the same script on GitHub for each pushed development branch, each pull request to `main`, and `main` itself.

| Mode | Expected result |
|---|---|
| `standalone` | Tests pass. Tests that need the pipeline are skipped, and no others |
| `integration` | All tests pass. A skipped test is a failure, and so is another pipeline commit than the pinned one |
| No `--mode` | Both. Needs the [clone of the pipeline](docs/installation.md#the-scientific-pipeline) and the Python environment that its README describes |

| Check | What it does |
|---|---|
| `syntax`, `lint` | Python syntax; rules and formatting with [Ruff](https://docs.astral.sh/ruff/) |
| `hygiene` | File sizes, private files, personal paths, common credential patterns, also in new commits |
| `links` | Links between the Markdown files |
| `tests-…`, `demo-…` | Tests, and the output of the examples, for each mode |
| `mcp` | The [MCP server](docs/mcp-server.md), started by a client program |
| `evaluation` | The [evaluation scenarios](evals/README.md) are consistent, and the software returns the expected results. No AI model is used |
| `package` | Builds the package, installs it in a new environment without other packages, and plans an example with it. CI also uses the server of the installed package |

`NOT RUN` means that a tool is missing. It does not mean that the check passed. For single checks, use for example `--only hygiene links`; for the tests alone, `python -m pytest`.

**Limits.** The checks show that the software behaves as described on synthetic examples. They do not validate the statistics of the pipeline, use no real data, no real cluster and no container, and do not test how a model uses the tools. A pattern search cannot prove that there are no secrets. CI uses Linux only.

If you use the environment of the pipeline, do not install the tools there. The script also finds Ruff, `build` and `twine` in `.venv/`, while the tests run in the active environment.

The check `mcp` needs the official MCP SDK, in an environment of its own, so that nothing else depends on it:

```bash
python3.11 -m venv .venv-mcp
.venv-mcp/bin/python -m pip install --upgrade pip
.venv-mcp/bin/python -m pip install --group mcp --group test --group pipeline-check
```

The script finds `.venv-mcp/` by itself. The SDK already brings `jsonschema`. It is limited to version 2, because version 3 may change the interface. `mcp_server.py` is the only module in `src/` that imports it; keep it so. A tool must not print, must not open a file outside `workspace.py`, and needs a test.

To run the checks automatically before each push, activate the hook for this clone:

```bash
git config --local core.hooksPath .githooks
```

Git then checks every commit that you push, in a temporary copy. Changes that are not committed do not count. The push stops if a check fails or a tool is missing. Without the pipeline clone, also run `git config --local checks.mode standalone`.

The hook uses `.venv/`, or else the active `python`. If your tests need another environment, name its interpreter once: `git config --local checks.python /path/to/python`. These settings belong to your clone and are not published. Hook files come from the branch that is checked out, so **a push from an older branch without `.githooks/` runs no check**. To check another commit by hand, use `python scripts/check_quality.py --commit <commit>`. To switch the hook off: `git config --local --unset core.hooksPath`.

If `hygiene` reports a file version in a commit, deleting the file in a later commit is not enough, because the history still contains it. Ask the maintainer before you push. A credential that was already pushed must be revoked.

If you change a skill, `AGENTS.md` or a design rule, the answers of an AI assistant can change although all checks pass. Repeat the affected scenarios of the [evaluation guide](evals/README.md), or say in the pull request that this was not done.

## Scientific experiments

An `experiment/` branch is not merged automatically. Record in it: the hypothesis, the base commit, the dataset with its version, the environment, important parameters and random seeds, and the results, also negative ones.

A branch separates only tracked files. Data, output folders and environments are shared by all branches, so give each experiment its own output folder. If two branches must be open at the same time, `git worktree` gives each one its own folder.

## What does not belong in the repository

Data, results, figures, models, credentials, personal paths and private notes. Small synthetic examples are welcome. The limit is 100 kB per file.
