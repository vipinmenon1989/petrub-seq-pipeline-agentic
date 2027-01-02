# Installation

Choose the smallest installation that you need. Each one contains the ones above it, except development.

| You want to | Install | Packages | Python |
|---|---|---|---|
| Plan from a request file | Nothing. Use the clone, or `pip install .` | None | 3.10 or later |
| Inspect datasets and keep study records | `pip install ".[inspect]"` | `h5py` | 3.10 or later |
| Check configurations with the pipeline, and control runs | `pip install ".[execution]"` and the [pipeline](#the-scientific-pipeline) | Also `numpy`, `pandas`, `PyYAML` | 3.10 or later |
| Connect an AI client | `pip install ".[mcp,execution]"` | Also the MCP SDK | 3.11 or later |
| Run analyses | The same, and the [container image](container.md) | Scientific packages are only in the image | |
| Develop | See [CONTRIBUTING](../CONTRIBUTING.md) | | |

Nothing else is needed, and nothing is installed into the image, the pipeline or your other environments. Linux is tested. Planning may work on macOS and Windows; runs need Linux.

## Get the repository

```text
git clone https://github.com/vipinmenon1989/petrub-seq-pipeline-agentic.git
cd petrub-seq-pipeline-agentic
```

Clone it also if you install a package file, because the skills, the instructions for assistants, the examples and the scripts are not in the package.

## Create an environment

```text
python3.11 -m venv .venv-mcp
.venv-mcp/bin/python -m pip install --upgrade pip
.venv-mcp/bin/python -m pip install ".[mcp,execution]"
```

This needs about 450 MB and a few minutes. Git ignores the folder, and the examples for AI clients expect this name. If your cluster has only an old Python, load a module or use Conda to get Python 3.11, and create the environment with it.

## The scientific pipeline

The pipeline is a separate project. This version of the agent was tested with exactly one commit. **Use this one:** older commits can use sequencing lanes instead of the experimental unit that you confirm. Put it into `workspace/`, which this repository ignores:

```text
git clone https://github.com/vipinmenon1989/perturbseq-pipeline.git workspace/perturbseq-pipeline
git -C workspace/perturbseq-pipeline switch --detach f276c2ad6b6132391b72dc208b053c4e28820a7f
git -C workspace/perturbseq-pipeline rev-parse HEAD
```

The last command must print the same commit. The clone is not on a branch ("detached HEAD"), so it stays at this version until you change it.

It is a development version, not a release. Replicate-level inference uses exactly the declared unit or is skipped with a reason, and sequencing lanes are never used as replicates automatically. Its focused tests have passed. Its complete test suite has one known difference in a reference file, which is not resolved.

**You do not need the scientific packages of the pipeline on the login node.** To check a configuration, its configuration module is imported, and for this the option `execution` is enough. The analysis uses the packages of the [image](container.md). To work on the pipeline itself, follow its own README.

## In every new terminal

Go to the root of the repository, and select the environment, the code of this folder and the pipeline. The commands of all guides expect these two lines:

```text
export PATH="$PWD/.venv-mcp/bin:$PATH"
export PYTHONPATH="$PWD/src:$PWD/workspace/perturbseq-pipeline/src"
```

`python` and `perturbseq-agent` are then those of the environment, and they use the same code as the server of your AI client. Check once that the right copy of the pipeline is found. The path must be inside `workspace/perturbseq-pipeline/src/`:

```text
python -c "import perturbseq_pipeline; print(perturbseq_pipeline.__file__)"
```

## Check the installation

| Command | Expected |
|---|---|
| `perturbseq-agent --version` | `perturbseq-agent 0.1.0b1` |
| `perturbseq-agent plan examples/01_donor_replicates.json --text` | `State: AWAITING_APPROVAL` |
| `perturbseq-agent preview examples/01_donor_replicates.json --runtime examples/runtime/demo.json --text` | `pipeline validation PASSED` |
| `python scripts/mcp_demo.py scratch/mcp_demo` | Every step of the server, with a small client and without an AI model |
| `python scripts/execution_demo.py scratch/execution_demo` | Seven situations on a simulated cluster |

## Install a package file

A version with a date in the [changelog](../CHANGELOG.md) is a [release](https://github.com/vipinmenon1989/petrub-seq-pipeline-agentic/releases) with the package and its checksum. Every CI run on GitHub also keeps the tested package for 14 days, without a checksum. The package is not on PyPI. With the files of a release (leave out the first line for a package of a CI run):

```text
sha256sum --check --ignore-missing SHA256SUMS
python3.11 -m venv perturbseq-agent
perturbseq-agent/bin/python -m pip install "./perturbseq_agent-0.1.0b1-py3-none-any.whl[mcp,execution]"
```

The package brings the command with all functions, also `mcp` and `run`. It does not know where the pipeline is, so `PYTHONPATH` must still name the `src` folder of the clone.

## Update and remove

To update, pull the repository, install again with the command above, and switch the pipeline to the commit of this page. **If the code of the agent changed, open approvals end,** because an approval belongs to one exact version of the code.

To remove everything, delete the configuration of your AI client, `.venv-mcp/` and the clone. Look into `scratch/` and into the folders of your settings first: they hold your studies and results.

## Troubleshooting

| Problem | Solution |
|---|---|
| `no such option: --group` | This is for developers and needs `pip` 25.1. The installation above does not use it |
| `requires a different Python` or no matching `mcp` | The environment has Python 3.10 or older. Create it with 3.11 |
| `No module named 'perturbseq_agent'`, `perturbseq-agent: command not found`, or a missing package that you installed | [Set up the terminal](#in-every-new-terminal) |
| `pipeline validation NOT_CHECKED` | `PYTHONPATH` does not name the clone, or the option `execution` is missing |
| "does not know the sections" | Python found another copy of the pipeline. Look at the line `Checked with:` |
| Packages of your home folder interfere | `export PYTHONNOUSERSITE=1` |
