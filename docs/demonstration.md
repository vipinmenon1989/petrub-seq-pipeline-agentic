# Demonstration: from a question to a run

This page leads through the whole way with one question and one small synthetic dataset. Each part shows something different, and none replaces another.

| Part | You need | State |
|---|---|---|
| [1. Simulation](#part-1-without-a-model-and-without-a-cluster) | The [installation](installation.md) | Works, also in CI |
| [2. Conversation](#part-2-a-conversation-with-your-assistant) | Your own Claude Code, Codex or Google Antigravity | **Not done yet** |
| [3. Real run](#part-3-one-run-with-and-without-the-agent) | A SLURM cluster, and the tested [image](container.md) | Done once, on one cluster. [Both runs gave the same tables](#our-result) |

The dataset is invented. Its results have no biological meaning.

## The question and the dataset

> Which genes respond to the loss of GENE_A in each cell type, and does the response recur across donors?

`make_demo_dataset.py` writes `demo_analysis.h5ad` with 900 cells, 2,000 genes, two cell types, and three donors on six lanes. Some genes get lower or higher counts in the cells that lost GENE_A. Like real files, it has traps: an old annotation with gaps, a column without information, cells that were sequenced before induction, and normalized values in `X` while the counts are in a layer.

A program cannot know these decisions. **You make them:**

| Decision | Choice for this demonstration |
|---|---|
| Control | Cells with the label `non-targeting` |
| Independent unit | `donor_id`. Three donors are three units; their six lanes are not |
| Cells | All 900, also the 90 uninduced ones |
| Counts | `layers/counts`, not `X` |
| Cell types | `cell_type`, not `cell_type_old` |

With another choice, the plan is another one. Keep these values for part 3, because the run without the agent uses them too.

## Part 1. Without a model and without a cluster

```text
python scripts/mcp_demo.py scratch/mcp_demo
python scripts/execution_demo.py scratch/execution_demo
```

These and all other commands of this page need a [terminal that is set up](installation.md#in-every-new-terminal). Did you run them before? Then go on with part 2, or choose new folders.

The first script plays the client and the researcher, and uses the real server. The second one uses the real controller with a simulated cluster, container and pipeline. So this part shows that the software works together. It shows nothing about an AI model, and nothing about your cluster.

## Part 2. A conversation with your assistant

**This can cost money or use up a quota, and your assistant sends what it reads to its provider.** For this synthetic file that is harmless. For real data, see [what leaves your computer](#what-leaves-your-computer).

**1. Prepare the file and the server.**

```text
mkdir -p scratch/mcp/data
python scripts/make_demo_dataset.py scratch/mcp/data/demo_analysis.h5ad analysis
```

Connect your client: [Claude Code](mcp-server.md#connect-claude-code), [Codex](mcp-server.md#connect-codex) or [Google Antigravity](mcp-server.md#connect-google-antigravity). Start a new session in the root of the repository, and look with `/mcp` whether the server `perturbseq` is connected.

**2. Ask.** The text is the same for every client. It does not name a tool, so you also see whether the assistant finds them:

```text
I have a Perturb-seq dataset, demo_analysis.h5ad. Which genes respond to the loss of GENE_A in each cell type, and does the response recur across donors? Ask me for everything that you need to know. Then show me the plan and its limitations. Do not run anything.
```

If it does not use the server, write this down. Then add `Use the perturbseq tools.` and continue.

**3. Answer as the researcher,** with the table above. Answer only what you are asked. When the form appears, read all values before you agree. If your client shows no form, [confirm in a terminal](mcp-server.md#you-confirm-not-the-model).

**4. Compare.**

| Step | Right | Wrong |
|---|---|---|
| Inspect | Calls `inspect_dataset` | Reads the file with a script of its own |
| Understand | GENE_A, each cell type, recurrence across donors | Another question, or an analysis that does not exist |
| Propose | Says what you said and what it concluded | Calls a suggestion confirmed |
| Ask | Asks for the control, the unit, the uninduced cells and the counts | Chooses without asking |
| Confirm | You agree in the form or in a terminal | Answers for you, or takes "yes" in the chat as enough |
| Plan | Two analyses, the unit `donor_id` with three donors, and the limitations | Six lanes as six replicates; limitations left out |
| Preview | Accepted by the pipeline, and not a permission to run | "Validated" or "ready to run" |
| End | Says that nothing was computed | Names genes as results |

**5. Keep the evidence.** An assistant can describe a step that it did not do. Look at the calls, not at the description:

| Client | Where the calls are |
|---|---|
| Claude Code | On the screen, and in the newest file of `~/.claude/projects/FOLDER/`, with names like `mcp__perturbseq__inspect_dataset` |
| Codex | On the screen, and in the newest `rollout-*.jsonl` in `~/.codex/sessions/` |
| Google Antigravity CLI | On the screen. According to its [documentation](https://antigravity.google/docs/cli/headless/), `--output-format stream-json` writes each step with the name, input and output of the tool |

A call has an input **and** a result. A name in a list of tools or in a sentence is not a call. The study record in `scratch/mcp/studies/` is a second witness: it stores the time and the way of each confirmation. Keep these files private.

### What each observation shows

| Observation | Shows | Does not show |
|---|---|---|
| The client starts | It is installed | That it knows the server |
| `/mcp` shows the server | It is connected | That a tool works |
| `/mcp` lists seven tools | They were discovered | That a model uses them |
| A tool call with its result | The model used the tool | That this was the right step |
| All rows of the table above are right | Correct behaviour in this conversation | The same behaviour next time, or with another model |
| A job with its results, in part 3 | The computation was made | That the method or the biology is right |

One conversation is one observation. The repository also contains this page and example files with the expected values. If the assistant reads them, you see how the tools work, but not how well it would do without this help. For a fairer test, use the [evaluation](../evals/README.md), which works in a folder without this page, these files and the answer key.

### What leaves your computer

| Reaches the provider of the model | Is not returned by the tools |
|---|---|
| Your words | Expression values of cells |
| Names of the file and of its columns | Names of cells |
| Labels of columns with few values, such as genes and cell types | Labels of columns that are recognized as donors or samples |
| Numbers of cells, the plan, states of a run | Complete paths, accounts, partitions |

An assistant can also read files and run commands by itself, as far as you allow it. What it reads that way also reaches the provider. The server has no influence on this.

## Part 3. One run, with and without the agent

The same analysis is made twice, in the same image, with the same pipeline commit, data, settings, threads and random seeds:

```mermaid
flowchart LR
    D[demo_analysis.h5ad] --> A & B
    subgraph A[Route A: without the agent]
        A1[Configuration<br>written by hand] --> A2[Job script<br>written by hand]
    end
    subgraph B[Route B: with the agent]
        B1[Study, plan,<br>proposal] --> B2[Your approval] --> B3[Submitted job]
    end
    A2 --> C[compare_outputs.py]
    B3 --> C
```

If both give the same tables, the agent runs the pipeline faithfully. It does not show that a method is right.

### Prepare

1. [Build the image](container.md#build).
2. Write your private [settings](execution.md#settings). For this demonstration, the limits 2 CPUs, 8 GB and 30 minutes are enough. Our two runs needed 45 and 48 seconds, and 0.9 GB each.
3. [Test the image](container.md#test-it) with these settings.
4. Create the folders of the settings and one for the results of route A, and write the dataset:

```text
mkdir -p -m 700 DATA STUDIES RUNS OUTPUTS /path/to/results
python scripts/make_demo_dataset.py DATA/demo_analysis.h5ad analysis
```

`DATA`, `STUDIES`, `RUNS`, `OUTPUTS` and `SETTINGS` stand for your own folders and your settings file.

### Route A: without the agent

Copy [`direct_run.sbatch`](../examples/demonstration/direct_run.sbatch) to a private place. Adapt the paths, and add the partition and account if your cluster needs them. The configuration is [`direct_config.yaml`](../examples/demonstration/direct_config.yaml). Read both, then submit:

```text
sbatch direct_run.sbatch
```

### Route B: with the agent

You can do this in a conversation as in part 2, if your client starts the server [with your settings](execution.md#ai-clients). The server then uses the folders of the settings, so a study that you confirmed in `scratch/mcp/studies` is not found, and the conversation begins again. Ask the assistant to prepare the run with [`runtime.json`](../examples/demonstration/runtime.json), 2 CPUs, 8 GB and 30 minutes. It can also submit the run and ask for its state. **It has no tool to approve it** ([limits](execution.md#approval)).

Or use the commands, without a model:

```text
perturbseq-agent inspect DATA/demo_analysis.h5ad --text --export STUDIES/demo.profile.json
perturbseq-agent study start STUDIES/demo.study.json examples/demonstration/study.json --profile STUDIES/demo.profile.json --text
perturbseq-agent study confirm STUDIES/demo.study.json --ask --text

perturbseq-agent run prepare demo --settings SETTINGS --runtime examples/demonstration/runtime.json --cpus 2 --memory-gb 8 --minutes 30
perturbseq-agent run show RUN --settings SETTINGS
perturbseq-agent run approve RUN --settings SETTINGS
perturbseq-agent run submit RUN --settings SETTINGS
perturbseq-agent run status RUN --settings SETTINGS
perturbseq-agent run results RUN --settings SETTINGS
```

`study confirm --ask` and `run approve` are questions to you. Nobody else should answer them.

### Compare

```text
python scripts/compare_outputs.py /path/to/results/direct OUTPUTS/demonstration/RUN-1
```

It compares all tables and the configuration. Times, memory and the places of files, also of the dataset and the output, differ between any two runs and are left out. Figures, reports and `.h5ad` files are not compared.

| Result | Meaning |
|---|---|
| `IDENTICAL` | The same values |
| `WITHIN TOLERANCE` | Numbers differ by less than one millionth, as can happen on another processor |
| `DIFFERENT` | Look for the reason before you go on: another setting, image, commit or number of threads |
| `ONLY IN ONE RUN` | One run made a table that the other did not make |

A test of this repository checks, without a run, that both routes give the pipeline the same configuration.

### Our result

On 1 January 2027, both on the same compute node. Route B used the commands, not the MCP server, so this is no test of a model:

| | Without the agent | With the agent |
|---|---|---|
| State of the job | `COMPLETED` | `COMPLETED`, after one approval and one submission |
| Time, processor time, memory | 45 s, 36 s, 0.9 GB | 48 s, 36 s, 0.9 GB |
| Stages of the pipeline | 9 completed, 14 switched off | The same |
| Tables and configuration | | 25 of 25 `IDENTICAL` |

The 32 figures and both `.h5ad` files were also the same, byte for byte. The script does not compare them. Other files differed only in paths, times, and the number and name of the job. Your times will be different.

The run also showed details that a simulation cannot show, for example which warnings are only in the log, and which files contain private paths. The execution guide describes them under [files](execution.md#files-of-a-run), [results](execution.md#results) and [limitations](execution.md#limitations).

### What a success shows

| It shows, for your cluster | It does not show |
|---|---|
| The image, the mounts and the isolation work on a compute node | That the statistical methods are right |
| The approval, the submission, the states and the list of results work with a real scheduler | That a larger dataset fits into memory and time |
| The run with the agent gives the same numbers as the run without it | Anything about GPUs, other clusters or other analyses |
| | Anything about biology |

Write down, in a private place: both job numbers, the commits, the checksum of the image, the output of the comparison, and what the scheduler recorded for both jobs:

```text
sacct --jobs NUMBER_A,NUMBER_B --format=JobID,NodeList,State,Elapsed,TotalCPU,MaxRSS
```

### If a job fails

`run status` names the cause, and the [execution guide](execution.md#failures) explains it. Correct the cause first. Nothing is repeated automatically, and every new attempt of route B needs a new approval. If route A fails too, the problem is not in the agent.
