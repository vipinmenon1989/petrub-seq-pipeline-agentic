# petrub-seq-pipeline-agentic

An agentic AI layer, in early development, for planning and running Perturb-seq analyses with an existing scientific pipeline.

> **Status: planning prototype.** The command below checks a structured request and proposes an analysis plan. It can also translate the plan into a pipeline configuration and let the pipeline check it. It does not run analyses. You can use it from the command line, or through the included skills for Codex and Claude Code. It contains no language model, MCP server or automated execution.

## Purpose

Perturb-seq combines genetic perturbations with single-cell RNA sequencing. A sound analysis depends on the biological question and the experimental design: which cells are compared, which samples are independent, and what the data can support.

This project will explore how an AI agent can help a researcher get from a question to a suitable, reproducible analysis, without taking over the scientific decisions.

## Relationship to the Perturb-seq pipeline

The scientific computation lives in a separate repository, [perturbseq-pipeline](https://github.com/vipinmenon1989/perturbseq-pipeline), a fork of the [Wei Li Lab pipeline](https://github.com/weili-lab/perturbseq-pipeline). This repository does not contain or modify that code.

| | Scientific pipeline | This repository |
|---|---|---|
| **Role** | Computation | Orchestration |
| **Responsible for** | Statistical methods, biological analyses, feasibility checks, scientific tests, reports | Understanding objectives, inspecting datasets, planning workflows, calling tools, tracking runs, presenting evidence |
| **State** | Existing software | Planning prototype |

The two will communicate through explicit interfaces. The agent will not rewrite statistical methods or change scientific assumptions on its own.

## Getting started

```bash
git clone https://github.com/vipinmenon1989/petrub-seq-pipeline-agentic.git
cd petrub-seq-pipeline-agentic
```

| | Planning | Checked configuration preview |
|---|---|---|
| **Python** | 3.10 or later, no other package | The environment of the scientific pipeline |
| **Scientific pipeline** | Not needed | Needed, see [setup](#local-setup-with-the-pipeline) |

There are three ways to use the repository. All of them end in the same commands, and the commands decide whether a design is supported.

| | Way | You need |
|---|---|---|
| A | [Python command line](#a-python-command-line) | A terminal |
| B | [Codex](#b-codex) | Your own Codex installation and account |
| C | [Claude Code](#c-claude-code) | Your own Claude Code installation and account |

An assistant sends what it reads to its provider. **Before you let it read confidential study information, check that your institution allows this.**

## A. Python command line

Run it from the root of this repository:

```bash
export PYTHONPATH="$PWD/src"
python -m perturbseq_agent.cli plan examples/01_donor_replicates.json --text
```

In PowerShell, set `$env:PYTHONPATH = "$PWD\src"` (not tested). Without `--text`, the result is printed as JSON. `python -m perturbseq_agent.cli capabilities` lists what the agent knows about the pipeline.

| Example | Situation | Result |
|---|---|---|
| `01_donor_replicates.json` | 3 donors on 6 lanes | Plan across donors, waiting for approval |
| `02_missing_unit.json` | 4 lanes, no experimental unit stated | Asks for the unit |
| `03_one_donor.json` | 1 donor on 4 lanes | Refuses: lanes are not donors |
| `04_organoid_pools.json` | 6 organoid pools from 1 donor | Pool-level plan with its limitations |

### Preview the pipeline configuration

`preview` translates a plan into the configuration of the scientific pipeline. It needs the pipeline clone ([setup](#local-setup-with-the-pipeline)) and its Python environment. What the plan does not contain, such as input files and the output folder, comes from a separate runtime file:

```bash
export PYTHONPATH="$PWD/src:$PWD/workspace/perturbseq-pipeline/src"
python -m perturbseq_agent.cli preview examples/01_donor_replicates.json \
    --runtime examples/runtime/demo.json --text
```

The result shows each setting and who set it, missing information, conflicts, and every module that would run, also those that the pipeline enables by default. With `--write-config config.yaml`, the checked configuration is written to a new file.

| Command | Result |
|---|---|
| Example 1 or 4 with `runtime/demo.json` | Accepted by the pipeline; execution not authorized |
| Example 2 or 3 with `runtime/demo.json` | No configuration, because there is no plan |
| Example 1 without `--runtime` | Incomplete: input data and output folder are missing |
| Example 1 with `runtime/conflict.json` | Conflict: the plan uses `donor_id`, the runtime file `lane_id` |

**A preview is not a run.** An accepted configuration does not show that the input files exist, that the design is sufficient, or that an analysis will succeed. Without the pipeline, planning still works, and `preview` reports that nothing was validated.

The examples are synthetic. The [architecture page](docs/architecture/architecture.md) explains the design and the request format. To run the tests, install `pytest` and call `python -m pytest`.

## Use it with an AI assistant

The repository contains instructions ([`AGENTS.md`](AGENTS.md)) and two *skills*: short procedures that an assistant loads when a task needs them.

| Skill | Purpose |
|---|---|
| [`perturbseq-plan`](.agents/skills/perturbseq-plan/SKILL.md) | Check a request, propose a plan, explain a refusal |
| [`perturbseq-preview`](.agents/skills/perturbseq-preview/SKILL.md) | Translate a plan and a runtime file into a configuration preview |

The skills tell the assistant to run the commands above and to explain their output. The rules for experimental designs are in the Python code, not in the skills. An assistant can still make mistakes in its explanation, so compare it with the output of the command.

### B. Codex

Start `codex` in the root of this repository. It reads `AGENTS.md` and looks for skills in `.agents/skills/`.

- **List the skills:** `/skills`
- **Use a skill:** type `$` and its name

```text
$perturbseq-plan Evaluate the three-donor example and explain the proposed analysis.
$perturbseq-preview Generate a configuration preview for the donor-level demonstration.
Explain why the one-donor, four-lane example cannot support donor-level inference.
```

According to its documentation, Codex shows the model only the names of skills by default from version 0.176.0. Use `$` if a skill is not chosen automatically.

### C. Claude Code

Start `claude` in the root of this repository. It reads `CLAUDE.md`, which imports `AGENTS.md`, and looks for skills in `.claude/skills/`.

- **List the skills:** `/skills`
- **Use a skill:** type `/` and its name

```text
/perturbseq-plan Evaluate the three-donor example and explain the proposed analysis.
/perturbseq-preview Generate a configuration preview for the donor-level demonstration.
Explain why the one-donor, four-lane example cannot support donor-level inference.
```

### Expected result of the commands

| Prompt | Command output |
|---|---|
| Three-donor example | `AWAITING_APPROVAL`: a plan with the unit `donor_id` and its limitations |
| Configuration preview | With the pipeline `PASSED`, without it `NOT_CHECKED`; always `NOT_AUTHORIZED` |
| One donor, four lanes | `BLOCKED`: one independent unit, at least three are needed |

### What has been tested

| | Codex CLI 0.172.0 | Claude Code 2.1.355 |
|---|---|---|
| Finds both skills | Yes | Yes |
| Loads the project instructions | Yes | Yes |
| Conversation with a model | **Not tested** | **Not tested** |

The first two rows were checked on Linux without a network connection, so no model was involved. It is therefore not known yet how reliably a skill is chosen automatically, or how well an assistant follows it and explains the result. Other assistants, desktop apps, editor extensions, macOS and Windows were not tested.

### Troubleshooting

| Problem | Solution |
|---|---|
| The assistant does not know the skills | Start it in the root of this repository and check `/skills` |
| The skill is not chosen automatically | Name it: `$perturbseq-plan` or `/perturbseq-plan` |
| `No module named 'perturbseq_agent'` | Set `PYTHONPATH` as shown above and run the command from the root |
| `pipeline validation NOT_CHECKED` | The pipeline is not installed. Planning still works; see the [setup](#local-setup-with-the-pipeline) |
| "does not know the sections" | Python found another copy of the pipeline. Check the line `Checked with:` and `PYTHONPATH` |

### Limitations

- The dataset summary is written by you. Nothing compares it with the actual file.
- There is no function for inspecting data, running analyses, submitting jobs or reading results.
- Input under the pipeline section `samples` is not recognized by `preview` yet.

## Scientific principles

- **Biology first.** The researcher defines the question, the design, the controls and the experimental unit, and draws the conclusions.
- **Minimum sufficient analysis.** A method is used because the question needs it, not because it is available or gives more significant results.
- **No silent substitution.** Controls, cell populations, experimental units and methods are never replaced without saying so.
- **Refusal is a valid result.** If the data cannot support an analysis, the system should say so and explain why.
- **Evidence and interpretation stay separate.** Results are reported with their limitations.

## Roadmap

| Phase | Content | State |
|---|---|---|
| 2A | Architecture and planning prototype | Implemented |
| 2B | Pipeline adapter and configuration preview | Implemented |
| 2C | Portable instructions and skills for Codex and Claude Code | Implemented, not yet tested in conversations with a model |
| 3 | Inspection of real datasets | Planned |
| 4 | Natural-language questions | Planned |
| 5 | Model Context Protocol (MCP) server | Planned |
| 6 | Agent reasoning, planning and tool selection | Planned |
| 7 | Execution and monitoring with SLURM | Planned |
| 8 | Persistent state, recovery and provenance | Planned |
| 9 | Agent evaluation, CI/CD and deployment | Planned |

## Local setup with the pipeline

The planning prototype runs without the pipeline. Tests that compare the agent with it are skipped if the clone is absent.

The pipeline is a separate dependency. It is kept as an independent clone inside `workspace/`, which this repository ignores, and is pinned to one exact commit:

| Dependency | Branch | Pinned commit |
|---|---|---|
| [`vipinmenon1989/perturbseq-pipeline`](https://github.com/vipinmenon1989/perturbseq-pipeline) | `development/agentic-readiness` | [`f276c2ad6b6132391b72dc208b053c4e28820a7f`](https://github.com/vipinmenon1989/perturbseq-pipeline/commit/f276c2ad6b6132391b72dc208b053c4e28820a7f) |

This is a development version, not a release. It improves the handling of experimental units: replicate-level inference uses exactly the declared unit or is skipped with a reason, and sequencing lanes are never used as replicates automatically. Focused regression tests have passed. Validation with the full test suite is still pending.

```bash
git clone https://github.com/vipinmenon1989/petrub-seq-pipeline-agentic.git
cd petrub-seq-pipeline-agentic

git clone https://github.com/vipinmenon1989/perturbseq-pipeline.git workspace/perturbseq-pipeline
git -C workspace/perturbseq-pipeline switch --detach f276c2ad6b6132391b72dc208b053c4e28820a7f
git -C workspace/perturbseq-pipeline rev-parse HEAD
```

The last command must print the pinned commit. The clone is not on a branch ("detached HEAD"), so it stays at this version until you change it.

Prepare a Python environment by following the installation instructions in the pipeline's README. Then check that Python uses this clone and not another installed copy:

```bash
export PYTHONPATH="$PWD/workspace/perturbseq-pipeline/src"
python -c "import perturbseq_pipeline; print(perturbseq_pipeline.__file__)"
```

The printed path must be inside `workspace/perturbseq-pipeline/src/`.

## License

This repository is licensed under the [Apache License 2.0](LICENSE). The scientific pipeline is a separate project with its own terms, which this license does not change.
