# Extending the workflow

This page is for developers. It shows where new work connects to the present code, and what would have to change first.

> **Two extensions fit today without a change of the structure:** another analysis that the scientific pipeline already has, and another MCP client. Everything with the word *concept* describes work that **does not exist**. It is here to help with planning, not as a promise.

## Where each kind of knowledge is

| Knowledge | Place |
|---|---|
| What an analysis needs, its limitations and its settings | `capabilities.py`, one entry for each analysis |
| Which designs are acceptable | `validation.py` |
| What a question and a dataset can contain | `schemas.py`, `intent.py`, `inspector.py` |
| How a plan becomes settings, and how the pipeline checks them | `planner.py`, `pipeline_adapter.py` |
| Approval, attempts, states, list of results | `execution.py` |
| How a job starts, and how the scheduler is asked | `launch.py`, `job_runner.py`, `slurm.py` |
| What AI clients can call | `workspace.py`, `mcp_server.py` |

Statistics are never here. They belong to the scientific pipeline.

## What has to change

| You want to add | Change | Use as it is | Tests and documentation | Effect on present users |
|---|---|---|---|---|
| [An analysis that the pipeline has](#an-analysis-that-the-pipeline-already-has), for the present kind of question | One entry in `capabilities.py` | All other code | Contract test (automatic), one supported and one refused design, two tests that list the present analyses; README, skill | Small: the analysis is named as another possibility also to users who did not ask for it |
| [Another kind of question](#example-pairs-of-perturbations-concept) *(concept)* | Request format, accepted fields, counting, design rules, planner, entry | Adapter, controller, scheduler, MCP tools | Also a synthetic dataset and a written conversation | None, if new fields are optional |
| [Another scientific pipeline](#another-scientific-pipeline-concept) *(concept)* | A second adapter, job description, list of results, and all [places with names of settings](#another-scientific-pipeline-concept) | Study record, approval, states, scheduler | A contract test for it, a stand-in for the simulation | None, if the present one stays the default |
| [A trained model](#example-predictions-of-a-trained-model-concept) *(concept)* | As another pipeline, and also more input files, a GPU image, its own kind of result | Approval, states, scheduler | Also tolerances for results | None |
| [Another execution system](#another-execution-system-concept) *(concept)* | A module beside `slurm.py`, the job script, settings, the choice in `cli.py` | Study, plan, approval, states | The same tests with another simulation | None, if SLURM stays the default |
| [Another MCP client](#another-mcp-client) | An example file and a section in the guide | All code | The check of the example files; [MCP guide](mcp-server.md) | None |

## An analysis that the pipeline already has

One entry is enough if all of these are true:

- It is a stage of the pinned pipeline, with its own section and the switch `enabled`.
- The question has one perturbation, and a control that the request format knows.
- If the stage has its own setting for the control, the entry sets it, and `supported_controls` names only this control. Otherwise the pipeline silently compares with its own default.
- It needs only column roles that exist in `COLUMN_ROLES`.
- Its settings are fixed values, or the names of the unit or cell type column (`$unit`, `$cell_type`).
- Its input is the same `.h5ad` file, and it needs no other software than the image has.

```python
PipelineCapability(
    id="cluster_enrichment",
    purpose="Test whether perturbed cells are found more or less often in a cluster than control cells.",
    availability=Availability.RESTRICTED,
    config_section="enrichment",
    entry_point="perturbseq_pipeline.enrichment:test_cluster_enrichment",
    required_information=_QUESTION,
    required_columns=("perturbation",),
    supported_controls=("non_targeting",),
    supported_designs=("paired", "blocked"),
    evidence_level="cell level, exploratory",
    limitations=("...",),  # what a reader of a result has to know
    # "ntc": the non-targeting cells. The default of this stage is "other": cells with other perturbations.
    settings={"enrichment.enabled": True, "enrichment.primary_control": "ntc"},
)
```

The text for assistants, the questions to the researcher, the plan, the preview, the proposal and the list of results all read this entry. The contract test compares it with the pipeline, and fails if the control is not set. **`PASSED` in a preview means only that the pipeline accepts the settings.** Whether they are the comparison that was asked for, you have to check in the resolved settings.

*This was tried once.* A test program added exactly this entry in its memory, without any other change. The study was accepted, the pipeline accepted the configuration, and a simulated run listed the stage. **The analysis is still not supported.** Which analyses are offered, for which designs and with which limitations, is a scientific decision of the maintainer, not a technical one.

**A new analysis needs no new MCP tool.** The tools work with studies and runs, not with single analyses. A new tool is needed only for a new kind of action, for example to compare two runs.

## Example: pairs of perturbations *(concept)*

"Does the loss of A and B together do more than both single effects suggest?" The pinned pipeline already has this analysis: its section `genetic_interactions`, with documentation and tests. **The agent cannot plan it,** because its request format knows only one perturbation for each study. So here an entry is not enough.

| Step | Present state | Change |
|---|---|---|
| Question | `perturbation` is one name | `schemas.py`, `intent.py`: an optional second perturbation |
| Metadata | One label for each cell. Of matrices in `obsm`, only name and size are read | `inspector.py`: recognize which cells carry several perturbations |
| Cell numbers | Perturbed and control cells | `confirmation.py`: four groups, which are only A, only B, both, and neither |
| Design rules | Units with perturbed and control cells | `validation.py`: all four groups must exist. Without independent units, the result is exploratory |
| Settings | `$unit`, `$cell_type` | `planner.py`: the pair, the unit, and how cells are assigned to guides |
| Registration | | `capabilities.py`: one entry |
| Conversation | | Skill `perturbseq-ask`: ask for the second perturbation and the reference cells |
| Preview, proposal, approval, job, scheduler, MCP tools | Independent of the analysis | None |
| Results | The state of the stage | None for one pair: the pipeline reports `skipped` if it cannot be tested. With several pairs, the stage can be `completed` although some were refused; the table `interaction_coverage.csv` says which |
| Reproducibility | Commit, image, settings and seed are recorded | None |
| Tests | | A synthetic dataset with pairs; a supported pair, a missing group, and a study without units |

**Only the maintainer can decide these points:** which cells are the reference, on which scale effects are added, how many cells each group needs, across which units an interaction should recur, and what may be said if each pair comes from one construct. The pipeline has settings and explanations for them. Their defaults are not an agreement.

## Example: predictions of a trained model *(concept)*

A model, for example a transformer, could predict the response to a perturbation that was not measured. This is not one more stage of the pipeline. It has other inputs, other software and another kind of result, so **a registry entry alone would be wrong.**

| | Using a trained model (inference) | Training or fine-tuning |
|---|---|---|
| Input | Dataset, perturbations to predict, and the trained weights | Datasets with a fixed division into training, validation and test |
| Identity to record | Checksum, version, source and licence of the weights, and the list of genes that the model knows | Also the starting weights, all seeds, parameters and the division of the data |
| Software | An image of its own, with GPU packages | The same, and the tools for training |
| Resources | Often one GPU, for minutes or hours | One or more GPUs, for hours or days |
| Output | A table of predictions with a fixed format, marked as **predicted** | New weights, and measures on data that the model has not seen |
| After a failure | Start again | Continue from a saved state, which the controller cannot do |
| Same result twice | Nearly, within a tolerance | Not exactly; repeat with several seeds |

| Can be used as it is | Needs an extension |
|---|---|
| Study record and confirmation | More than one input file, each with its checksum and its mount (`workspace.py`, `execution.py`, `launch.py`, `job_runner.py`) |
| Approval of one exact proposal, one attempt | The identity of a model in the proposal |
| SLURM, limits, the request for GPUs (`gres`, `--nv`) | A tested GPU image; the present one is for CPUs |
| Isolation in Apptainer | A second adapter, with the input and output format of the model |
| States and failures | A new evidence level, so that a prediction is never reported like a measurement |

Start with inference, as a program of its own in a repository of its own. Training needs the larger changes, and a question that a trained model cannot answer.

## Another scientific pipeline *(concept)*

The controller expects a program that reads one configuration file, writes into one folder, and records the state of its stages. The present pipeline is known in these places:

| Place | What is specific |
|---|---|
| `pipeline_adapter.py`, `_load_pipeline` | The module that checks settings and lists the stages |
| `execution.py`, `_check_pipeline` and `results` | The folder of the package, and the files `logs/module_status.json` and `logs/run_manifest.json` |
| `launch.py`, `job_description` | The command that starts it |
| `capabilities.py` | Sections and entry points |
| `planner.py`, `schemas.py`, `workspace.py`, `pipeline_adapter.py`, `execution.py`, and one description in `mcp_server.py` | Names of single settings, such as `input.h5ad` and `run.outdir` |

With a second pipeline, put these values into one description and let the registry entry name it. Do not do it before. With only one example, nobody knows which parts really differ.

## Another execution system *(concept)*

`Executions(settings, scheduler)` accepts another scheduler object, and `cli.py` needs a way to choose it. The object needs the four functions of the class `Slurm` in `slurm.py`: `submit`, `query`, `find` and `cancel`. Its reports must also look like those of SLURM: the state names of `slurm.py`, an exit code such as `0:0`, and `sacct` as the source of a final answer. With anything else, a finished job is never recorded as completed. The errors are as important as the functions: "refused", "uncertain" and "no answer" must stay different, because they decide whether a second submission is allowed.

The job script and the checks of files expect a file system that all computers share. [Portability](portability.md#slurm-and-batch-services-of-a-cloud) explains what this means for a cloud.

## Another MCP client

1. Find out whether the client can start a local program and talk to it over standard input and output.
2. Write an example for its configuration in `examples/mcp/`, with `/path/to/` for local folders. The command and its options are the same for every client.
3. Check separately: it connects, it lists seven tools, and it can show a form. Without a form, the researcher confirms in a terminal, and nothing else changes.
4. Add a section to the [MCP guide](mcp-server.md), and say what was tested and what was not.

Do not write rules for one client into the server. A rule that only one client follows is not a rule.

## Limits of the present structure

None of these disturbs the three present analyses. They were not changed in advance.

| Limit | Would affect | Smallest change | When |
|---|---|---|---|
| A study has one perturbation and one analysis | Pairs of perturbations | One optional field. For a second question, a second study works today | With the first such analysis |
| Settings can contain only the unit and the cell type column. The control of the question is translated for `cell_type` only; another entry sets it as a fixed value | An analysis with other column settings, or with a choice between controls | One more placeholder in `planner.py` | With the first such analysis |
| Only `.h5ad`, and of `obsm` only names and sizes | Cells with several perturbations, other formats | One more function in `inspector.py` | With the first such dataset |
| One pipeline, one input file | Another pipeline, a trained model | One description for each pipeline, and a list of files | With the second pipeline |
| One image for each settings file | CPU and GPU work in one project | A second settings file works today | When this is not enough |
| A new attempt starts from the beginning | Training for days | A folder for saved states that belongs to the run | With the first training |
| One job for each run | Job arrays, search for parameters | Open | Not planned |

## Checklist

- [ ] The biological question and the decision of the maintainer are written down.
- [ ] The statistics are in the scientific pipeline, and their tests pass there.
- [ ] The smallest change was chosen. New fields are optional, and old study files still work.
- [ ] One supported, one incomplete and one refused design are tested, with synthetic data.
- [ ] Limitations and the evidence level are in the registry entry, so that every interface shows them.
- [ ] Nothing new runs by default, and every run still needs an approval.
- [ ] Planning still works without other packages.
- [ ] README, usage guide and skill say what is new, and what was not tested.

[CONTRIBUTING](../CONTRIBUTING.md#from-idea-to-merge) describes the way from an idea to `main`.
