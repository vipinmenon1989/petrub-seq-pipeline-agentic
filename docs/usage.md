# Usage

The commands of this page inspect, check and plan. They start no analysis. Running one has its [own page](execution.md).

Run them from the root of the repository. For this first example, any Python from version 3.10 is enough. For everything that reads a dataset, [set up the terminal](installation.md#in-every-new-terminal) first.

```bash
export PYTHONPATH="$PWD/src:$PWD/workspace/perturbseq-pipeline/src"
python -m perturbseq_agent.cli plan examples/01_donor_replicates.json --text
```

With an [installed package](installation.md), `perturbseq-agent plan …` is the same. In PowerShell, set `$env:PYTHONPATH = "$PWD\src"` (not tested). Without `--text`, the result is printed as JSON. `python -m perturbseq_agent.cli capabilities` lists what the agent knows about the pipeline.

| Example | Situation | Result |
|---|---|---|
| `01_donor_replicates.json` | 3 donors on 6 lanes | Plan across donors, waiting for approval |
| `02_missing_unit.json` | 4 lanes, no experimental unit stated | Asks for the unit |
| `03_one_donor.json` | 1 donor on 4 lanes | Refuses: lanes are not donors |
| `04_organoid_pools.json` | 6 organoid pools from 1 donor | Pool-level plan with its limitations |

## Start from a question

Normally, you describe your question to an [assistant](#with-an-ai-assistant), and it uses the commands of this section. They keep a *study record*: what you said, what was suggested, and what you confirmed.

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
- **You can answer yourself:** `study confirm RECORD --ask` shows the values in your terminal.

Five written conversations, also with a vague question, one donor on four lanes and an analysis that does not exist, can be replayed. No model takes part, so a replay does not show how well an assistant would do:

```bash
python scripts/replay_conversation.py evals/conversations/one_donor.json scratch/one_donor
```

Git ignores study records (`*.study.json`). They contain your words and the path of your data, so keep them private. The [architecture page](architecture/architecture.md#from-words-to-a-study) explains the record.

## Inspect a dataset

`inspect` reads an AnnData file (`.h5ad`) and describes it, so you do not have to write the dataset summary yourself. It needs `h5py`. The example uses a small synthetic file:

```bash
python scripts/make_demo_dataset.py scratch/synthetic_screen.h5ad
python -m perturbseq_agent.cli inspect scratch/synthetic_screen.h5ad --text --export scratch/profile.json
```

The file is opened read-only. Metadata is counted completely; of each expression matrix, only a sample is read: at most 100,000 values, or five complete cells if the matrix is dense and has more than 20,000 genes. **The inspector observes and proposes. It decides nothing:** not the control, not the experimental unit, and not whether samples are independent.

You decide in a small study file with your question and the confirmed roles, for example [`examples/studies/synthetic_screen.json`](../examples/studies/synthetic_screen.json). `confirm` counts the cells of the confirmed groups and writes an ordinary request:

```bash
python -m perturbseq_agent.cli confirm examples/studies/synthetic_screen.json \
    --profile scratch/profile.json --text --export scratch/request.json
python -m perturbseq_agent.cli plan scratch/request.json --text
```

The example leaves one decision open, so the plan asks for it: some cells were sequenced before induction. In a copy of the study file, set `population` to `"all_cells"` or to `{"induction": ["induced"]}`, and compare the results.

Exports never replace a file. They contain the path of your dataset and the labels of its columns, so keep them private. The [architecture page](architecture/architecture.md#inspection) describes the study file. A [separate page](architecture/mcp-dataset-inspection.md) lists the complete output and the error codes.

## Preview the configuration

`preview` translates a plan into the configuration of the scientific pipeline, and the pipeline checks it. It needs the [pipeline clone](installation.md#the-scientific-pipeline). What the plan does not contain, such as the output folder, comes from a separate runtime file:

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

**Several lanes in one file.** If the file has more than one lane and no column `sample_id`, the pipeline stops at the start, unless the runtime file says `"metadata.require_for_multilane": false`. Then the columns of the file are used. The pipeline can also read a separate table (`metadata.file`), but a [run](execution.md) of this program gets no other file than the dataset.

## With an AI assistant

The repository contains instructions ([`AGENTS.md`](../AGENTS.md)) and five *skills*: short procedures that an assistant loads when a task needs them.

| Skill | Purpose |
|---|---|
| [`perturbseq-ask`](../.agents/skills/perturbseq-ask/SKILL.md) | **Start here:** from a question in your own words to a plan, in a conversation |
| [`perturbseq-inspect`](../.agents/skills/perturbseq-inspect/SKILL.md) | Describe a `.h5ad` file, ask for the decisions, and prepare the request |
| [`perturbseq-plan`](../.agents/skills/perturbseq-plan/SKILL.md) | Check a request, propose a plan, explain a refusal |
| [`perturbseq-preview`](../.agents/skills/perturbseq-preview/SKILL.md) | Translate a plan and a runtime file into a configuration preview |
| [`perturbseq-run`](../.agents/skills/perturbseq-run/SKILL.md) | Prepare a run, submit it after your approval, explain its state and list its results |

The skills tell the assistant to use the [MCP server](mcp-server.md) if it is connected, or else the commands above, and to explain their output. The rules for experimental designs are in the Python code, not in the skills. An assistant can still make mistakes in its explanation, so compare it with the output.

Start the assistant in the root of the repository. It sends what it reads to its provider. Without the server, this includes the output of the commands, which contains labels of donors and samples and complete paths. **Before you let it read confidential study information, check that your institution allows this.**

| | Codex | Claude Code | Google Antigravity CLI |
|---|---|---|---|
| Start | `codex` | `claude` | `agy` |
| Reads | `AGENTS.md`, `.agents/skills/` | `CLAUDE.md`, which imports `AGENTS.md`; `.claude/skills/` | `AGENTS.md`, `.agents/skills/` (from its documentation) |
| List of skills | `/skills` | `/skills` | See its documentation |
| Use a skill | `$perturbseq-ask …` | `/perturbseq-ask …` | Name it in your request |

Examples, here in the form for Codex:

```text
$perturbseq-ask I want to know which genes respond to the loss of GENE_A in each cell type, across donors.
$perturbseq-inspect Inspect study/screen.h5ad and tell me what I have to decide.
$perturbseq-plan Evaluate the three-donor example and explain the proposed analysis.
$perturbseq-preview Generate a configuration preview for the donor-level demonstration.
Explain why the one-donor, four-lane example cannot support donor-level inference.
```

| Request | Correct output of the command |
|---|---|
| Three-donor example | `AWAITING_APPROVAL`: a plan with the unit `donor_id` and its limitations |
| Configuration preview | With the pipeline `PASSED`, without it `NOT_CHECKED`; always `NOT_AUTHORIZED` |
| One donor, four lanes | `BLOCKED`: one independent unit, at least three are needed |

### What has been tested

| | Codex CLI 0.172.0 | Claude Code 2.1.355 | Antigravity CLI 1.5.21 |
|---|---|---|---|
| Finds the skills for planning and preview | Yes | Yes | **Not tested** |
| Finds the skills for questions, inspection and execution | **Not tested** | **Not tested** | **Not tested** |
| Loads the project instructions | Yes | Yes | **Not tested** |
| Accepts the configuration of the MCP server | Yes | Yes | Yes, in its global file |
| Connects to the server and finds its tools | Yes | Yes | **Not tested**, needs a login |
| Conversation with a model | **Not tested** | **Not tested** | **Not tested** |

The rows with "Yes" were checked on Linux without a network connection, so no model was involved. It is therefore not known yet how reliably a skill or a tool is chosen, or how well an assistant explains the result. Desktop apps, editor extensions, macOS and Windows were not tested. To test an assistant yourself, use the [demonstration guide](demonstration.md) for one complete conversation, or the [evaluation guide](../evals/README.md) for many situations.

## Troubleshooting

| Problem | Solution |
|---|---|
| The assistant does not know the skills | Start it in the root of this repository and check `/skills` |
| The skill is not chosen automatically | Name it. According to its documentation, Codex shows the model only the names of skills from version 0.176.0 |
| `No module named 'perturbseq_agent'` | Set `PYTHONPATH` as shown above and run the command from the root |
| `MISSING_DEPENDENCY` | This `python` has no `h5py`. [Set up the terminal](installation.md#in-every-new-terminal). Planning works without it |
| `pipeline validation NOT_CHECKED` | The pipeline is not found. Planning still works; see [installation](installation.md#the-scientific-pipeline) |
| "does not know the sections" | Python found another copy of the pipeline. Check the line `Checked with:` and `PYTHONPATH` |

## Limitations

- The commands check the form of an interpretation, its quotes and its names. They cannot check whether the meaning of a sentence was understood, or whether a person wrote the recorded answer. Read the values before you confirm them.
- A request written by hand is not compared with a file. Use `inspect` and `confirm` for that.
- The inspector recognizes columns by English names, and by gene names among their values. It lists all other columns in the JSON output, without a proposal.
- Whole numbers in a sample are compatible with raw counts, but they are not a proof.
- The pipeline has no setting to select cells. If you choose a part of the cells, the preview asks for a file that holds only these.
- Input under the pipeline section `samples` is not recognized by `preview` yet.
- Execution was tested with a simulated cluster, and only once on a real one, with a small synthetic dataset. It lists results, but does not read or interpret them. See its [limitations](execution.md#limitations).
