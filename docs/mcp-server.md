# The MCP server

The Model Context Protocol (MCP) lets an AI client, for example Claude Code, Codex or Google Antigravity, call functions of another program. This server offers the inspection, conversation and planning of this repository as seven tools. It runs on your computer, for one client, and contains no language model. **With these tools, it cannot run an analysis.** Five more tools for [approved executions](execution.md#ai-clients) exist only if you start the server with your execution settings.

You do not need it: the [command line and the skills](usage.md) work without it. It is useful if the client should call checked functions instead of writing shell commands, and if you want to limit which datasets it can open through them.

```text
You  ->  client (Claude Code, Codex,   ->  server (this repository)  ->  Python functions
         Google Antigravity)               standard input and output
              |
              v
      language model of the provider
```

## Tools

| Tool | What it does | Changes a file |
|---|---|---|
| `inspect_dataset` | Describes a `.h5ad` file and proposes roles of its columns | No |
| `validate_intent` | Checks an interpretation without storing it | No |
| `propose_interpretation` | Starts a study, or adds proposals to it | Study record |
| `identify_missing_information` | Shows the state of a study | No |
| `confirm_study_design` | Asks **you** whether the values are right | Study record |
| `generate_analysis_plan` | Plans from confirmed values only | No |
| `preview_configuration` | Translates the plan for the pipeline, which checks it if it is installed | No |

The [contract](architecture/mcp-study-tools.md) has the inputs, results and error codes.

## Install

You need Python **3.11 or later**. From the root of the repository:

```bash
python3.11 -m venv .venv-mcp
.venv-mcp/bin/python -m pip install --upgrade pip
.venv-mcp/bin/python -m pip install ".[mcp,execution]"
```

The option `execution` also lets the [clone of the pipeline](installation.md#the-scientific-pipeline) check configurations. Git ignores `.venv-mcp/`, and your other Python environments are not changed.

## Try it without an AI client

```bash
.venv-mcp/bin/python scripts/mcp_demo.py scratch/mcp_demo
```

The script is a small client. It starts the server, lists the tools, and goes from a synthetic dataset to a preview, with a refused path, a missing unit and an unsupported analysis on the way. Add `--show-messages` and a new folder to see the messages. The interpretations were written by hand, and a function plays the researcher. **So this shows that the server works, not that a model uses it well.**

## Folders

Create one folder for datasets and one for the study records:

```bash
mkdir -p scratch/mcp/data
.venv-mcp/bin/python scripts/make_demo_dataset.py scratch/mcp/data/demo_screen.h5ad
```

| Option | Meaning |
|---|---|
| `--data-dir FOLDER` | Datasets in this folder and its subfolders may be read. Can be repeated. Without it, no dataset can be opened |
| `--studies-dir FOLDER` | Your study records. Created if needed; only your user can read it |

The client starts the server with this command. You do not run it yourself, except for a test:

```bash
PYTHONPATH="src:workspace/perturbseq-pipeline/src" .venv-mcp/bin/python -m perturbseq_agent.cli mcp \
    --data-dir scratch/mcp/data --studies-dir scratch/mcp/studies
```

It then waits for messages and prints nothing. End it with Ctrl+C. On Windows, the separator in `PYTHONPATH` is `;` and the program is `.venv-mcp\Scripts\python.exe` (not tested).

## Connect Claude Code

Copy the example to the root of the repository. Git ignores the copy.

```bash
mkdir -p scratch/mcp/data
cp examples/mcp/claude-code.mcp.json .mcp.json
```

Start `claude` in the root of the repository. It asks once whether you trust this server. Then `/mcp` shows `perturbseq` with seven tools. Outside a session, `claude mcp list` shows the state.

To use your own folders, set the variables before you start, or edit the copy:

```bash
export PERTURBSEQ_DATA="/path/to/datasets" PERTURBSEQ_STUDIES="/path/to/studies"
```

| Task | How |
|---|---|
| Switch off for now | Choose the server in `/mcp` |
| Change the answer to the first question | `claude mcp reset-project-choices` |
| Remove | Delete `.mcp.json` |

## Connect Codex

Codex reads `.codex/config.toml` of a project only if you trust the project. Copy the example and replace `/path/to/` in it:

```bash
mkdir -p .codex scratch/mcp/data
cp examples/mcp/codex.config.toml .codex/config.toml
```

If you already have this file, add the block `[mcp_servers.perturbseq]` instead. Start `codex` in the root of the repository. `/mcp` shows the server and its tools; outside a session, use `codex mcp list`.

| Task | How |
|---|---|
| Switch off for now | `enabled = false` |
| Offer only some tools | `enabled_tools = ["inspect_dataset"]` |
| Remove | Delete the block, or the file |

## Connect Google Antigravity

This is for its command line program, `agy`. Copy the example and replace `/path/to/` in it:

```bash
mkdir -p scratch/mcp/data
cp examples/mcp/antigravity.mcp_config.json .agents/mcp_config.json
```

Start `agy` in the root of the repository and sign in. `/mcp` should show the server and its tools.

| Task | How |
|---|---|
| Switch off for now | `"disabled": true` |
| Offer only some tools | `"enabledTools": ["inspect_dataset"]` |
| Remove | Delete `.agents/mcp_config.json`. Leave `.agents/skills/` |

- **The connection was not tested,** because `agy` loads servers only after you have signed in. The file follows its [documentation](https://antigravity.google/docs/mcp).
- `agy mcp list` shows only your global file, `~/.gemini/config/mcp_config.json`. If `/mcp` does not show the server, put the same block there.
- By default, it asks before each call of a tool. Keep this at least for tools that write something.
- Its documentation does not say whether it can show the form of a server. If no form appears, [confirm in a terminal](#you-confirm-not-the-model).
- There is no example for the older Gemini CLI, which Google [ended for individual users](https://developers.googleblog.com/en/an-important-update-transitioning-gemini-cli-to-antigravity-cli/) in June 2026.

## Ask

Use your own words. The assistant gets the descriptions of the tools from the server, and the skill `perturbseq-ask` explains how to use them. For example:

```text
Inspect demo_screen.h5ad. I want to know which genes respond to the loss of GENE_A in each cell type, across donors, in all cells.
```

If the assistant does not use the server, add `Use the perturbseq tools.` The [demonstration guide](demonstration.md#part-2-a-conversation-with-your-assistant) has a complete conversation with points to check, the same for each client.

## You confirm, not the model

`confirm_study_design` has only one input, the name of the study. The server writes the form from the study record and sends it to the client, which shows it to you. You agree to all values, or write what is wrong. If you write anything, nothing is confirmed.

If a client cannot show a form, the tool refuses with `CONFIRMATION_UNAVAILABLE`. Then confirm in a terminal:

```bash
PYTHONPATH="src" .venv-mcp/bin/python -m perturbseq_agent.cli study confirm scratch/mcp/studies/NAME.study.json --ask
```

| Enforced by this program | Depends on the client and on you |
|---|---|
| No tool accepts an agreement as an input | The form is really shown to a person. A client can be set up to answer it automatically, for example with a hook |
| The agreement counts only for the text that was shown, and only if the study did not change meanwhile | You read the values |
| Without confirmation there is no plan | An assistant that may run any shell command as your user could also edit the record files |
| Answers that an assistant wrote with the command line must be confirmed again here | |

So the server prevents that a model confirms *through its tools*. It cannot prove that a human clicked. A plan is never an approval to run something. A run has its [own approval](execution.md#approval), always in a terminal.

## Privacy and security

- **The server sends nothing over a network. Your client does.** It sends the results of the tools to the provider of its model. Ask your institution before you use confidential data.
- Only `.h5ad` files in the approved folders are opened, read-only. Symbolic links are followed first, so a link cannot lead out. The home folder, its parents and hidden folders are refused as approved folders.
- Results are totals and short lists. Values of donor and sample columns are counted, but not returned. In sentences about your data and in decisions, such a label is replaced by `[withheld]`, except numbers with one or two digits. Only the form for you shows all labels. The program recognizes such columns by their names, and every other column that divides the cells in the same way, so **check the names and labels in your file**: an identifier in another column would be returned if the column has at most 50 values.
- Paths are shown relative to the approved folder.
- Names and labels in a file are data. They are marked as such, but a model can still be misled by text in a file. Use files that you trust.
- The limits apply to this server. An assistant with its own file or shell tools can read whatever your user can read. Use the permissions of the client for that.

## Troubleshooting

| Problem | Solution |
|---|---|
| The client reports that the server failed or was closed | Run the start command above in a terminal. It prints the reason |
| `MISSING_DEPENDENCY` | Use the Python in `.venv-mcp`, and install the packages there |
| `No module named perturbseq_agent` | Start the client in the root of the repository, or use absolute paths in the configuration |
| `PATH_NOT_ALLOWED` | Use a path relative to `--data-dir`, or start the server with another folder |
| `STUDY_NOT_READY` | This is not a defect. The error lists what is missing |
| `CONFIRMATION_UNAVAILABLE` | Confirm in a terminal, see above |
| No form appears in Codex | Its approval settings can reject such questions. Look at `approval_policy` |
| `pipeline_validation` is `NOT_CHECKED` | The pipeline clone or its packages are missing. Planning works without them |
| No answer to messages that you send from a file | The server stops when its input ends, and cancels calls that still run. Keep the input open: `(cat examples/mcp/messages.ndjson; sleep 5) \| START_COMMAND` |

## On a cluster

Start the client and the server on the same computer, for example a login or development node, if its rules allow it. The server only reads metadata and a sample of values, and plans. Long calculations do not belong there.

| Part | Where it belongs |
|---|---|
| Client and server | Login, development or interactive node |
| Scientific analysis | A compute node, through the scheduler, after an [approval](execution.md) |
| Container (Apptainer) | Holds the software of the analysis. The server does not need one |

If the client runs on your laptop and the data is on the cluster, this local server cannot help. That would need a remote server with HTTPS and user accounts, which does not exist here. [Portability](portability.md#local-and-remote-mcp-servers) explains the difference.

## What was tested

| | Result |
|---|---|
| Client of the MCP SDK 2.4.1, over standard input and output | All steps of the demonstration, also in CI |
| The five execution tools, with a simulated cluster | From the proposal to the results, also in CI. With a real cluster, the same functions were used once from the command line, **not yet through the server** |
| Claude Code 2.1.355, without a model | Connects with the example file |
| Codex CLI 0.172.0, without a model | Lists the seven tools |
| Google Antigravity CLI 1.5.21, without a login | Reads the example file as its global file and lists the server as enabled. **Connection and tools were not tested** |
| The form, shown to a person | **Not tested.** Claude Code and Codex declare that they support it |
| A model that chooses the tools | **Not tested** |
| macOS, Windows, desktop apps | **Not tested** |

## Limitations

- To withdraw a confirmed value, use `study confirm` on the command line.
- Cells cannot be selected by a donor or sample column here, because an error message could reveal the labels. The command line can do it.
- If two servers change the same study at the same time, the last one wins.
- The server has no time limit of its own. Set it in the client.

## Remove everything

Delete the configuration (above), then `.venv-mcp/`. Look into `scratch/mcp/` before you delete it: it holds your study records.
