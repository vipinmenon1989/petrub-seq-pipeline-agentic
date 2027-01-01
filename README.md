# petrub-seq-pipeline-agentic

[![CI](https://github.com/vipinmenon1989/petrub-seq-pipeline-agentic/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/vipinmenon1989/petrub-seq-pipeline-agentic/actions/workflows/ci.yml)

An agentic AI layer, in early development, for planning and running Perturb-seq analyses with an existing scientific pipeline.

> **Status: prototype.** The commands below inspect a dataset file, check a structured request and propose an analysis plan. They keep the record of a conversation about a question, and translate the plan into a pipeline configuration and let the pipeline check it. An execution on a SLURM cluster can be prepared, approved by you, submitted and followed; this part **has been tested with a simulated cluster only**. You can use the repository from the command line, through the included skills for Codex and Claude Code, or through a local MCP server. The language model is the one of your assistant: the repository itself contains no model.

| Function | State |
|---|---|
| Record of a conversation: what was said, suggested and confirmed | Implemented |
| Check of a structured interpretation: form, quotes, column names and labels | Implemented in Python, without a model |
| Understanding of a question by a language model | **Not verified.** The conversations in this repository were written by hand. They test the software and show nothing about the performance of an assistant |
| Local MCP server for AI clients, for planning by default | Implemented, and tested with a client program without a model |
| [Approved execution](docs/execution.md) with SLURM and Apptainer | Implemented, and tested with a simulation. **Not tested on a real cluster, with a real image or with a real analysis** |
| Selecting a cell population in the pipeline | **Not supported.** The choice is recorded and counted, but you must prepare the file with these cells yourself |

## Purpose

Perturb-seq combines genetic perturbations with single-cell RNA sequencing. A sound analysis depends on the biological question and the experimental design: which cells are compared, which samples are independent, and what the data can support.

This project will explore how an AI agent can help a researcher get from a question to a suitable, reproducible analysis, without taking over the scientific decisions.

## Relationship to the Perturb-seq pipeline

The scientific computation lives in a separate repository, [perturbseq-pipeline](https://github.com/vipinmenon1989/perturbseq-pipeline), a fork of the [Wei Li Lab pipeline](https://github.com/weili-lab/perturbseq-pipeline). This repository does not contain or modify that code.

| | Scientific pipeline | This repository |
|---|---|---|
| **Role** | Computation | Orchestration |
| **Responsible for** | Statistical methods, biological analyses, feasibility checks, scientific tests, reports | Understanding objectives, inspecting datasets, planning workflows, calling tools, tracking runs, presenting evidence |
| **State** | Existing software | Prototype |

The two will communicate through explicit interfaces. The agent will not rewrite statistical methods or change scientific assumptions on its own.

## Getting started

```bash
git clone https://github.com/vipinmenon1989/petrub-seq-pipeline-agentic.git
cd petrub-seq-pipeline-agentic
```

| | Planning | Dataset inspection | Checked configuration preview |
|---|---|---|---|
| **Python** | 3.10 or later, no other package | Also the package `h5py` | The environment of the scientific pipeline |
| **Scientific pipeline** | Not needed | Not needed | Needed, see [setup](#local-setup-with-the-pipeline) |

There are four ways to use the repository. All of them end in the same Python functions, and these decide whether a design is supported.

| | Way | You need |
|---|---|---|
| A | [Python command line](#a-python-command-line) | A terminal |
| B | [Codex](#b-codex) | Your own Codex installation and account |
| C | [Claude Code](#c-claude-code) | Your own Claude Code installation and account |
| D | [MCP server](#d-mcp-server) for B or C | Also Python 3.11 or later and the package `mcp` |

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

### Start from a question

Normally, you describe your question to an assistant with the skill [`perturbseq-ask`](#use-it-with-an-ai-assistant), and the assistant uses the commands of this section. They keep a *study record*: what you said, what was suggested, and what you confirmed.

```bash
python scripts/make_demo_dataset.py scratch/demo_screen.h5ad
python -m perturbseq_agent.cli inspect scratch/demo_screen.h5ad --text --export scratch/demo_profile.json
python -m perturbseq_agent.cli study start scratch/demo.study.json examples/conversation/1_start.json --text
python -m perturbseq_agent.cli study propose scratch/demo.study.json examples/conversation/2_propose.json \
    --profile scratch/demo_profile.json --text
python -m perturbseq_agent.cli study confirm scratch/demo.study.json examples/conversation/3_confirm.json --text
python -m perturbseq_agent.cli study request scratch/demo.study.json --export scratch/demo_request.json --text
python -m perturbseq_agent.cli plan scratch/demo_request.json --text
```

The three example files play the part of the assistant. They were written by hand.

- **A suggestion is never a decision.** Only a later answer, which is stored with the decision, confirms a value.
- **A quote must be yours, and a column must exist.** Otherwise the whole step is refused.
- **You can stop and continue** with `study show`, and change a decision without losing the others.

Five written conversations, also with a vague question, one donor on four lanes and an analysis that does not exist, can be replayed. No model takes part, so a replay does not show how well an assistant would do:

```bash
python scripts/replay_conversation.py evals/conversations/one_donor.json scratch/one_donor
```

Git ignores study records (`*.study.json`). They contain your words and the path of your data, so keep them private. The [architecture page](docs/architecture/architecture.md#from-words-to-a-study) explains the record.

### Inspect a dataset

`inspect` reads an AnnData file (`.h5ad`) and describes it, so you do not have to write the dataset summary yourself. It needs `h5py`. In your own environment, `python -m pip install ".[inspect]"` installs it together with this package. The example uses a small synthetic file:

```bash
python scripts/make_demo_dataset.py scratch/synthetic_screen.h5ad
python -m perturbseq_agent.cli inspect scratch/synthetic_screen.h5ad --text --export scratch/profile.json
```

The file is opened read-only. Metadata is counted completely; of each expression matrix, at most 100,000 values are read. **The inspector observes and proposes. It decides nothing:** not the control, not the experimental unit, and not whether samples are independent.

You decide in a small study file with your question and the confirmed roles, for example [`examples/studies/synthetic_screen.json`](examples/studies/synthetic_screen.json). `confirm` counts the cells of the confirmed groups and writes an ordinary request:

```bash
python -m perturbseq_agent.cli confirm examples/studies/synthetic_screen.json \
    --profile scratch/profile.json --text --export scratch/request.json
python -m perturbseq_agent.cli plan scratch/request.json --text
```

The example leaves one decision open, so the plan asks for it: some cells were sequenced before induction. In a copy of the study file, set `population` to `"all_cells"` or to `{"induction": ["induced"]}`, and compare the results.

Exports never replace a file. They contain the path of your dataset and the labels of its columns, so keep them private. The [architecture page](docs/architecture/architecture.md#inspection) describes the study file. A [separate page](docs/architecture/mcp-dataset-inspection.md) lists the complete output and the error codes.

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

## Run an approved analysis

`run` turns a confirmed study into one job of a SLURM cluster: **prepare, approve, submit, follow, list the results.** The approval is separate from the confirmation of the study. You give it in a terminal, for exactly one proposal. If the dataset, the configuration, the software, the image, the resources or the output folder changes afterwards, the approval ends. Nothing is repeated or changed automatically.

You can see the whole process without a cluster. The scheduler, the container and the pipeline are simulated here, and nothing is analysed:

```bash
python scripts/execution_demo.py scratch/execution_demo
```

The [execution guide](docs/execution.md) explains the settings, the approval and its limits, Apptainer, failures, and what must be done before a first real run.

## Use it with an AI assistant

The repository contains instructions ([`AGENTS.md`](AGENTS.md)) and five *skills*: short procedures that an assistant loads when a task needs them.

| Skill | Purpose |
|---|---|
| [`perturbseq-ask`](.agents/skills/perturbseq-ask/SKILL.md) | **Start here:** from a question in your own words to a plan, in a conversation |
| [`perturbseq-inspect`](.agents/skills/perturbseq-inspect/SKILL.md) | Describe a `.h5ad` file, ask for the decisions, and prepare the request |
| [`perturbseq-plan`](.agents/skills/perturbseq-plan/SKILL.md) | Check a request, propose a plan, explain a refusal |
| [`perturbseq-preview`](.agents/skills/perturbseq-preview/SKILL.md) | Translate a plan and a runtime file into a configuration preview |
| [`perturbseq-run`](.agents/skills/perturbseq-run/SKILL.md) | Prepare a run, submit it after your approval, explain its state and list its results |

The skills tell the assistant to run the commands above and to explain their output. The rules for experimental designs are in the Python code, not in the skills. An assistant can still make mistakes in its explanation, so compare it with the output of the command.

### B. Codex

Start `codex` in the root of this repository. It reads `AGENTS.md` and looks for skills in `.agents/skills/`.

- **List the skills:** `/skills`
- **Use a skill:** type `$` and its name

```text
$perturbseq-ask I want to know which genes respond to the loss of GENE_A in each cell type, across donors.
$perturbseq-inspect Inspect study/screen.h5ad and tell me what I have to decide.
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
/perturbseq-ask I want to know which genes respond to the loss of GENE_A in each cell type, across donors.
/perturbseq-inspect Inspect study/screen.h5ad and tell me what I have to decide.
/perturbseq-plan Evaluate the three-donor example and explain the proposed analysis.
/perturbseq-preview Generate a configuration preview for the donor-level demonstration.
Explain why the one-donor, four-lane example cannot support donor-level inference.
```

### D. MCP server

The Model Context Protocol (MCP) lets Codex or Claude Code call the functions of this repository directly, as tools with defined inputs and results, instead of shell commands. The server runs on your computer, opens no network port, and can read only the dataset folders that you choose.

```bash
python3.11 -m venv .venv-mcp
.venv-mcp/bin/python -m pip install --upgrade pip
.venv-mcp/bin/python -m pip install --group mcp "h5py>=3.8"
.venv-mcp/bin/python scripts/mcp_demo.py scratch/mcp_demo
```

The last command needs no AI client. It starts the server and uses every important tool with synthetic data.

- **Only you confirm.** The model can ask for a confirmation, but it cannot give one. The client shows you a form.
- **By default, there is no tool to run an analysis.** With your [execution settings](docs/execution.md#ai-clients), five tools are added. None of them can approve a run.
- **The client sends the results of the tools to the provider of its model,** although the server itself is local.

The [guide](docs/mcp-server.md) explains how to connect Claude Code and Codex, choose the folders, solve problems and remove the server.

### Expected result of the commands

| Prompt | Command output |
|---|---|
| Three-donor example | `AWAITING_APPROVAL`: a plan with the unit `donor_id` and its limitations |
| Configuration preview | With the pipeline `PASSED`, without it `NOT_CHECKED`; always `NOT_AUTHORIZED` |
| One donor, four lanes | `BLOCKED`: one independent unit, at least three are needed |

### What has been tested

| | Codex CLI 0.172.0 | Claude Code 2.1.355 |
|---|---|---|
| Finds the skills for planning and preview | Yes | Yes |
| Finds the skills for questions, inspection and execution | **Not tested** | **Not tested** |
| Loads the project instructions | Yes | Yes |
| Connects to the MCP server and finds its tools | Yes | Yes |
| Conversation with a model | **Not tested** | **Not tested** |

The rows with "Yes" were checked on Linux without a network connection, so no model was involved. It is therefore not known yet how reliably a skill is chosen automatically, or how well an assistant follows it and explains the result. Other assistants, desktop apps, editor extensions, macOS and Windows were not tested. To test an assistant yourself, follow the [evaluation guide](evals/README.md).

### Troubleshooting

| Problem | Solution |
|---|---|
| The assistant does not know the skills | Start it in the root of this repository and check `/skills` |
| The skill is not chosen automatically | Name it: `$perturbseq-plan` or `/perturbseq-plan` |
| `No module named 'perturbseq_agent'` | Set `PYTHONPATH` as shown above and run the command from the root |
| `MISSING_DEPENDENCY` | `h5py` is not installed. Planning works without it |
| `pipeline validation NOT_CHECKED` | The pipeline is not installed. Planning still works; see the [setup](#local-setup-with-the-pipeline) |
| "does not know the sections" | Python found another copy of the pipeline. Check the line `Checked with:` and `PYTHONPATH` |

### Limitations

- The commands check the form of an interpretation, its quotes and its names. They cannot check whether the meaning of a sentence was understood, or whether a person wrote the recorded answer. Read the values before you confirm them.
- A request written by hand is not compared with a file. Use `inspect` and `confirm` for that.
- The inspector recognizes columns by English names, and by gene names among their values. It lists all other columns in the JSON output, without a proposal.
- Whole numbers in a sample are compatible with raw counts, but they are not a proof.
- The pipeline has no setting to select cells. If you choose a part of the cells, the preview asks for a file that holds only these.
- Execution was tested with a simulated cluster only. It lists results, but does not read or interpret them. See its [limitations](docs/execution.md#limitations).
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
| 2D | Automated checks (CI) and a tested package (CD) | Implemented; the badge above shows the latest result on `main` |
| 2E | Scenarios to evaluate AI assistants | Implemented; no assistant has been evaluated yet |
| 3 | Inspection of real datasets | Implemented for `.h5ad` files; the skill is not yet tested in conversations with a model |
| 4 | Questions in ordinary language | Implemented with the model of Codex or Claude Code; not yet tested in conversations with a model |
| 5 | Model Context Protocol (MCP) server and agent orchestration | Implemented for local use; not yet tested in conversations with a model |
| 6 | Controlled execution with SLURM and Apptainer, monitoring and recovery | Implemented and tested with a simulation; not yet tested on a real cluster |
| 7 | Production engineering and deployment | Planned |

## Local setup with the pipeline

Planning runs without the pipeline. Tests that compare the agent with it are skipped if the clone is absent.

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

## Development and quality checks

One command runs all checks. CI runs the same script on GitHub for each pushed development branch, each pull request to `main`, and `main` itself.

```bash
python -m pip install --upgrade pip
python -m pip install --group dev
python scripts/check_quality.py --mode standalone
```

Use a virtual environment for the installation. With the pipeline clone and its environment ([setup](#local-setup-with-the-pipeline)), leave out `--mode standalone`.

| Mode | Expected result |
|---|---|
| `standalone` | Tests pass. Tests that need the pipeline are skipped, and no others |
| `integration` | All tests pass. A skipped test is a failure, and so is another pipeline commit than the pinned one |
| No `--mode` | Both |

| Check | What it does |
|---|---|
| `syntax`, `lint` | Python syntax; rules and formatting with [Ruff](https://docs.astral.sh/ruff/) |
| `hygiene` | File sizes, private files, personal paths, common credential patterns, also in new commits |
| `links` | Links between the Markdown files |
| `tests-…`, `demo-…` | Tests, and the output of the examples, for each mode |
| `mcp` | The [MCP server](docs/mcp-server.md), started by a client program. Needs the MCP SDK, see [CONTRIBUTING.md](CONTRIBUTING.md) |
| `evaluation` | The [evaluation scenarios](evals/README.md) are consistent, and the software returns the expected results. No AI model is used |
| `package` | Builds the package, installs it in a new environment without other packages and plans an example with it. CI also uses the server of the installed package |

`NOT RUN` means that a tool is missing. It does not mean that the check passed. To run single checks, use for example `--only hygiene links`; to run only the tests, use `python -m pytest`.

**Package.** `python scripts/check_quality.py --only package --dist dist` writes a wheel and a source archive to `dist/`. In CI, they can be downloaded from the workflow run for 14 days. They contain the Python package with the command `perturbseq-agent`. **The skills, `AGENTS.md` and the examples are not in the wheel.** To use them, clone the repository. Nothing is published to PyPI.

**Limits.** The checks show that the software behaves as described on synthetic examples. They do not validate the statistics of the pipeline, use no real data, no real cluster and no container, and do not test how a model uses the skills. A pattern search cannot prove that there are no secrets. CI uses Linux only.

[CONTRIBUTING.md](CONTRIBUTING.md) describes branches, pull requests and the optional check before each push.

## License

This repository is licensed under the [Apache License 2.0](LICENSE). The scientific pipeline is a separate project with its own terms, which this license does not change.
