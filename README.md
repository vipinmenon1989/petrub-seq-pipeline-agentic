# petrub-seq-pipeline-agentic

[![CI](https://github.com/vipinmenon1989/petrub-seq-pipeline-agentic/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/vipinmenon1989/petrub-seq-pipeline-agentic/actions/workflows/ci.yml)

Perturb-seq combines genetic perturbations with single-cell RNA sequencing. With this project, you describe a biological question about such a dataset in your own words. An AI assistant and checked software turn it into a plan that your design supports, show you exactly what would run, and, only after your approval, run an existing [scientific pipeline](https://github.com/vipinmenon1989/perturbseq-pipeline) on your SLURM cluster. You interpret the results.

> **Status: beta 0.1.0b1.** The [changelog](CHANGELOG.md) says which versions were released. Planning, inspection and the control of runs are implemented and tested with synthetic data. On one real cluster, the container image was built, and one small synthetic analysis went through this program from the approval to the results, with the same tables as a run without it. **No conversation with an AI model has been recorded yet.** See [what works](#what-works-and-what-is-experimental).

## How it works

```mermaid
flowchart LR
    subgraph one["Your workstation or login node"]
        Q[Question<br>and dataset] --> A[AI assistant,<br>or command line]
        A <--> T[perturbseq-agent<br>inspect, check, plan]
        T --> C{You confirm<br>the study}
        C --> M[Proposal of<br>one exact run]
        M --> P{You approve<br>in a terminal}
    end
    subgraph two["Compute node of the cluster"]
        J[SLURM job] --> I[Scientific pipeline in<br>an Apptainer image]
    end
    P --> J
    I --> R[Results and<br>provenance]
    R --> Y[You interpret]
```

Everything in the left box is light work. The analysis itself runs only on a compute node. The language model belongs to your assistant; this repository contains none. The design rules are ordinary Python code, so the model cannot talk them away.

## Questions it supports

| Question | Analysis | Your data need |
|---|---|---|
| Which genes change inside each cell type when a gene is lost? | `cell_type_analysis`, exploratory | Labels for perturbation, control and cell type |
| Does the change recur across independent samples, for example donors? | `replicate_pseudobulk` | Also raw counts, and at least three independent units that each hold perturbed and control cells |
| Does a perturbation change the proportions of cell types in organoids? | `organoid_composition`, for pools | Cell types, and at least three organoid pools |

A study has one perturbation and one of these analyses. If the design cannot support it, you get the reason instead of a result: one donor on four lanes is still one donor. The pipeline has more analyses that are [not connected yet](docs/extending-the-workflow.md).

## What works, and what is experimental

| Part | State |
|---|---|
| Inspect a `.h5ad` file, record a question, plan or refuse, preview the configuration | Implemented, tested with synthetic data |
| Local MCP server for AI clients | Implemented, tested with a client program. Claude Code and Codex were connected, without a model. Google Antigravity was not connected yet |
| A conversation with an AI model | **Not tested.** How well a model chooses the tools and explains the results is unknown |
| Proposal, approval, submission, states and list of results | Implemented, tested with a simulated cluster, and used **once** on a real one. Failures were only simulated |
| Container image | Built and tested on one cluster. You build your own copy |
| Run on a real cluster | One small synthetic analysis on one cluster, made by hand and through this program. Both gave the same tables. Larger data, GPUs and other clusters: **not tested** |
| Selecting a part of the cells | Not supported. You prepare a file with these cells |

It is made for one researcher on one computer, not for clinical use or regulated data.

## What you need

| For | Software |
|---|---|
| Planning | Python 3.10 or later, no other package |
| Datasets, AI clients, runs | Linux, Git, Python 3.11 or later, and packages in an environment of their own |
| A conversation | Your own Claude Code, Codex or Google Antigravity, with an account |
| Runs | A SLURM cluster with Apptainer, the scientific pipeline, and the container image |

## Quick start: planning

```bash
git clone https://github.com/vipinmenon1989/petrub-seq-pipeline-agentic.git
cd petrub-seq-pipeline-agentic
export PYTHONPATH="$PWD/src"
python -m perturbseq_agent.cli plan examples/01_donor_replicates.json --text
python -m perturbseq_agent.cli plan examples/03_one_donor.json --text
```

The first example has three donors and gets a plan. The second has one donor on four lanes and is refused, with the reason. The [usage guide](docs/usage.md) has all commands.

## Install

This installs everything except the container image, and gets the scientific pipeline. The pipeline is a separate project; this version was tested with exactly one commit of it.

```text
python3.11 -m venv .venv-mcp
.venv-mcp/bin/python -m pip install --upgrade pip
.venv-mcp/bin/python -m pip install ".[mcp,execution]"

git clone https://github.com/vipinmenon1989/perturbseq-pipeline.git workspace/perturbseq-pipeline
git -C workspace/perturbseq-pipeline switch --detach f276c2ad6b6132391b72dc208b053c4e28820a7f
```

**In every new terminal,** go to the root of this repository and repeat the first two lines. They select the environment, the code of this folder and the pipeline. All guides expect them.

```text
export PATH="$PWD/.venv-mcp/bin:$PATH"
export PYTHONPATH="$PWD/src:$PWD/workspace/perturbseq-pipeline/src"

python scripts/mcp_demo.py scratch/mcp_demo
```

The last command tries the server with synthetic data and a small client program, without an AI model. The [installation guide](docs/installation.md) explains smaller installations, checks and problems.

## Connect an AI assistant

Create the folder for datasets that the examples name, and copy one example. Then start the assistant in the root of this repository. All of them use the same server and the same instructions.

```bash
mkdir -p scratch/mcp/data
```

| Assistant | Copy | To | Then |
|---|---|---|---|
| [Claude Code](docs/mcp-server.md#connect-claude-code) | `examples/mcp/claude-code.mcp.json` | `.mcp.json` | `/mcp` |
| [Codex](docs/mcp-server.md#connect-codex) | `examples/mcp/codex.config.toml` | `.codex/config.toml`, adapt the path | `/mcp` |
| [Google Antigravity](docs/mcp-server.md#connect-google-antigravity) | `examples/mcp/antigravity.mcp_config.json` | `.agents/mcp_config.json`, adapt the paths | `/mcp` |

Without the server, Codex and Claude Code can use the [skills](docs/usage.md#with-an-ai-assistant) of this repository, which run the same commands.

## Try it with synthetic data

| What you see | How |
|---|---|
| The control of runs: success, refusals, failures, on a simulated cluster | `.venv-mcp/bin/python scripts/execution_demo.py scratch/execution_demo` |
| A conversation with your assistant about a synthetic screen, and a real run of it | The [demonstration guide](docs/demonstration.md) |

## Run on your cluster

1. [Build the image](docs/container.md#build).
2. Write your private [settings](docs/execution.md#settings): folders, image, limits, partition and account.
3. [Test the image](docs/container.md#test-it) with these settings.
4. Prepare, approve, submit and follow the run:

```text
perturbseq-agent run prepare STUDY --settings SETTINGS --runtime RUNTIME --cpus 8 --memory-gb 64 --minutes 240
perturbseq-agent run approve RUN --settings SETTINGS
perturbseq-agent run submit RUN --settings SETTINGS
perturbseq-agent run status RUN --settings SETTINGS
perturbseq-agent run results RUN --settings SETTINGS
```

The [execution guide](docs/execution.md) explains each step, the states and the failures. Start with the synthetic run of the demonstration guide, not with a real study.

## What needs your approval

| You decide | How | An assistant |
|---|---|---|
| The meaning of columns, controls, independent unit and cells to analyse | In a form of your assistant, or in a terminal. Without the server, your assistant writes down your answer | Can propose. Its tools cannot confirm. Read what it wrote down |
| One exact run: data, configuration, software, resources, output | `run approve`, in a terminal, for one attempt | Has no tool for it. A changed run is not submitted |
| Another attempt, more memory, cancelling a job | In a terminal | Can explain, not decide |

This protects against mistakes. It cannot stop an assistant that may run any shell command under your account. [Read the limits](docs/execution.md#approval) before you connect an assistant to a cluster.

## What can reach the provider of the model

The server runs on your computer and opens no network connection. **Your assistant sends what it reads to its provider:** your words, names of files and columns, short lists of labels, numbers of cells, the plan, and the states of a run. The tools return no expression values of cells, no cell names, no donor labels that they recognize, and no complete paths. An assistant that can also read files or run commands by itself can read more. This includes the skills without the server: the output of the commands contains labels of donors and complete paths. Ask your institution before you use confidential data, and see [privacy](docs/mcp-server.md#privacy-and-security).

## Where the outputs are

| Folder of your settings | Content |
|---|---|
| `studies` | Your question, and what was proposed and confirmed |
| `runs/RUN` | The approved proposal, all states, job script, logs, list of results |
| `outputs/NAME/RUN-1` | Tables, figures, report and records of the scientific pipeline |

They contain your question and paths. Git ignores the usual places; keep them private. A completed job is not a validated result, and a skipped or failed analysis is not evidence of no effect.

## Troubleshooting

| Problem | Solution |
|---|---|
| `MISSING_DEPENDENCY` | Use the Python of `.venv-mcp`, or install the missing option |
| `pipeline validation NOT_CHECKED` | The pipeline is not found. Planning still works; see [installation](docs/installation.md#the-scientific-pipeline) |
| The assistant does not see the server | Start it in the root of the repository, and run the start command by hand to see the reason |
| `NEEDS_CLARIFICATION`, `BLOCKED` | Not a defect. The output says what is missing, or why the design does not support the analysis |
| A run is refused or fails | The code is explained in the [execution guide](docs/execution.md#error-codes) |

More: [usage](docs/usage.md#troubleshooting), [MCP server](docs/mcp-server.md#troubleshooting), [container](docs/container.md#troubleshooting), [execution](docs/execution.md#troubleshooting).

## Scientific principles

- **Biology first.** You define the question, the design, the controls and the experimental unit, and draw the conclusions.
- **Minimum sufficient analysis.** A method is used because the question needs it, not because it is available or gives more significant results.
- **No silent substitution.** Controls, cells, units and methods are never replaced without saying so.
- **Refusal is a valid result.** If the data cannot support an analysis, the system says so and explains why.
- **Evidence and interpretation stay separate.** Results come with their limitations.

The scientific pipeline is a fork of the [Wei Li Lab pipeline](https://github.com/weili-lab/perturbseq-pipeline). It owns all statistics; this repository does not contain or change them.

## Documentation

| Page | For |
|---|---|
| [Installation](docs/installation.md) | Options, pipeline, checks, removal |
| [Usage](docs/usage.md) | Commands, study records, skills, limitations |
| [MCP server](docs/mcp-server.md) | Claude Code, Codex, Antigravity, privacy |
| [Demonstration](docs/demonstration.md) | One question with an assistant, and one small run with and without the agent |
| [Container](docs/container.md) | Build, test and identify the image |
| [Execution](docs/execution.md) | Settings, approval, states, failures, results, reproducibility |
| [Architecture](docs/architecture/architecture.md) | Design, request format, [tool contract](docs/architecture/mcp-study-tools.md) |
| [Extending the workflow](docs/extending-the-workflow.md) | New analyses, other pipelines, models, backends and clients |
| [Portability](docs/portability.md) | GitLab, AWS, Docker and remote servers |
| [Evaluation](evals/README.md) | Scenarios to test an assistant |
| [Releasing](docs/releasing.md), [changelog](CHANGELOG.md), [contributing](CONTRIBUTING.md) | Development |

## License

[Apache License 2.0](LICENSE). The scientific pipeline is a separate project with its own terms, which this license does not change.
