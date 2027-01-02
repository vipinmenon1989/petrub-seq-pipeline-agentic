# Running an approved analysis on a cluster

This page explains how a confirmed study becomes a job of SLURM, and how its results are recorded. Nothing starts without your approval of the exact execution.

> **State.** Implemented, and tested on Linux with a **simulated** scheduler, container program and pipeline. Used **once on a real cluster**, on 1 January 2027: a small synthetic analysis was approved in a terminal, submitted by this program and followed to its normal end. Its tables were identical to those of a run without this program. Failed, cancelled, waiting and lost jobs were only simulated. See [what to do before your first run](#before-the-first-real-run).

Planning does not need any of this. For runs, [install](installation.md) the option `execution`, and get the pipeline and the [image](container.md).

## Overview

```mermaid
flowchart LR
    S[Confirmed study] --> P[prepare<br>manifest.json]
    P --> R{Researcher reads<br>and approves<br>in a terminal}
    R -- approved --> C[submit<br>compare everything again]
    C -- changed --> P
    C --> B[sbatch]
    B --> J[Job: check files again,<br>start pipeline in Apptainer]
    J --> Q[status<br>squeue, sacct]
    Q --> I[results<br>inventory]
```

| Module | Responsibility |
|---|---|
| `launch.py` | Your settings, limits, identity of the environment, job script |
| `execution.py` | Proposal, approval, states, one submission per approval, failures, inventory |
| `slurm.py` | The only module that calls `sbatch`, `squeue`, `sacct` and `scancel` |
| `job_runner.py` | Runs inside the job: compares dataset and configuration, then starts the pipeline |
| `execution_text.py` | Readable output, and the reduced view for AI clients |

The scientific pipeline is not changed. The modules use only the standard library of Python.

## Try it without a cluster

```text
python scripts/execution_demo.py scratch/execution_demo
```

It needs Git, Linux and a [terminal that is set up](installation.md#in-every-new-terminal), like all commands of this page. It shows seven situations: a successful run, a submission without approval, a change after the approval, too little memory, a double submission, a scheduler that does not answer, and a completed job with an incomplete analysis. The controller and the job script are the real ones. **The cluster, the container and the pipeline are small stand-ins that compute nothing.**

## Settings

Copy [`examples/execution/settings.json`](../examples/execution/settings.json) to a private place and adapt it. You write this file. An assistant cannot choose or change it through the tools.

| Group | Content |
|---|---|
| `folders` | `data`: datasets, only read. `studies`: study records. `runs`: manifests, states and logs. `outputs`: results. All are separate. The compute nodes must see `data`, `runs`, `outputs`, the image and the program `apptainer` at the same path |
| `pipeline` | Folder of the clone, and the complete commit from the [installation page](installation.md#the-scientific-pipeline) |
| `environment` | An Apptainer image, or an existing Python |
| `limits` | The largest request that is accepted |
| `slurm` | Optional: `partition`, `account`, `qos`, and `commands`, the folder of the SLURM programs. The names come from your institution |

Paths may contain letters, digits and `_ . / + @ = -`. Others are refused, because they have a meaning in a job script or a mount option.

`environment.kind` is `apptainer` or, for development, `python` ([example](../examples/execution/settings_development.json)). **One never replaces the other.** If the image is missing, the run stops.

## From a study to results

The study must be confirmed and lie in the `studies` folder, as `NAME.study.json` with its profile `NAME.profile.json`. The [MCP server](mcp-server.md) creates both there. On the command line, use `inspect --export` and `study start` with these names, and confirm with `study confirm --ask`.

```text
perturbseq-agent run prepare NAME --settings SETTINGS --runtime RUNTIME --cpus 8 --memory-gb 64 --minutes 240
perturbseq-agent run show RUN --settings SETTINGS
perturbseq-agent run approve RUN --settings SETTINGS
perturbseq-agent run submit RUN --settings SETTINGS --dry-run
perturbseq-agent run submit RUN --settings SETTINGS
perturbseq-agent run status RUN --settings SETTINGS
perturbseq-agent run results RUN --settings SETTINGS
```

| Step | What happens |
|---|---|
| `prepare` | Writes the proposal. The [runtime file](architecture/architecture.md#runtime-file) names the output folder, below `outputs` ([example](../examples/execution/runtime.json)). The dataset comes from the confirmed study |
| `show` | Question, decisions, analyses, unit, limitations, settings, dataset, software, resources, output |
| `approve` | Shows the same text and asks you to type words that belong to this proposal. Needs a terminal |
| `submit --dry-run` | Prints the job script. Writes nothing and contacts nobody |
| `submit` | Compares everything again and submits one job |
| `status` | Asks the scheduler once |
| `results` | Lists what the run left behind |
| `cancel`, `reconcile` | For your own run only, in a terminal |
| `list` | All runs with the stored state |

`--json` prints data instead of text.

## Approval

Confirming a study is an agreement about the biology. Approving a run is an agreement to compute exactly this, here and now. They are separate.

**An approval belongs to the checksum of one proposal and to one attempt.** The proposal contains the decisions, the complete configuration, the checksum of the dataset and of the image, the commit of the pipeline, the version and the code of this program, the resources, the scheduler options and the output folder. `submit` builds the proposal again from the present files. If anything in it differs, the approval ends and the run is not submitted. If it cannot be built at this moment, for example because the image is missing or a limit was lowered, the run is not submitted either, but the approval stays. A job can wait for days, so the job itself compares dataset, configuration and image once more. It does not compare the source of the pipeline again: this copy is taken from the approved commit when you submit.

| Enforced | Not enforced |
|---|---|
| No tool for AI clients can approve, cancel or reconcile | The program cannot prove that a person typed the words. An assistant that may run any command as your user could imitate a terminal or edit the files |
| A run uses exactly the commit of the pipeline that the proposal names | Another commit than the tested one is not refused. The proposal says it under `PLEASE CHECK`, because older commits can use lanes instead of the confirmed unit |
| An approval cannot be used for a changed run or a second job | For a dataset above 2 GB, an unchanged file is likely but not proven ([see below](#how-files-are-compared)) |

So this is a protection against mistakes and against unapproved steps through the tools. It is not a cryptographic proof. Do not give an assistant unrestricted shell access under the account that can submit jobs.

The approval is used up by the submission, also if the job fails. Otherwise one agreement could start any number of jobs, and a repetition after a failure would not be a decision of a person.

### How files are compared

| | Full checksum | Sampled check |
|---|---|---|
| Used for | Datasets up to 2 GB, the configuration, and the image at any size | Datasets above 2 GB |
| Reads | Every byte | 64 blocks of 1 MB, spread over the file |
| Compares | SHA-256 and size | SHA-256 of these blocks, size, and time of the last change |
| Shows | The content is the same | No difference was found. **This does not prove that the complete file is the same** |
| `method` in the manifest | `sha256 of the whole file` | `sampled: sha256 of 64 blocks, with size and time, not of the whole file` |

A change between the blocks is noticed only if it also changes the size or the time of the file. The proposal, the tool `inspect_execution` and the results name the method. If you need the proof for a large file, calculate its checksum with `sha256sum` and keep it with the run. At the end of a job, only the size and the time of the dataset are compared again, for files of any size.

## States

```mermaid
stateDiagram-v2
    [*] --> AWAITING_APPROVAL
    AWAITING_APPROVAL --> APPROVED
    APPROVED --> AWAITING_APPROVAL: something changed
    APPROVED --> SUBMITTING
    SUBMITTING --> SUBMITTED
    SUBMITTING --> UNKNOWN: answer lost
    SUBMITTING --> FAILED: refused
    SUBMITTED --> PENDING
    PENDING --> RUNNING
    RUNNING --> COMPLETED
    RUNNING --> FAILED
    RUNNING --> CANCELLED
    RUNNING --> UNKNOWN: no record
    UNKNOWN --> SUBMITTED: found again
    FAILED --> APPROVED: new approval
    CANCELLED --> APPROVED: new approval
    COMPLETED --> [*]
```

A job can also go from `SUBMITTED` directly to `RUNNING`, from `SUBMITTED` or `PENDING` directly to an end, and from `UNKNOWN` to every state that the scheduler reports. A state is recorded when you ask for it, so a short one can be missing.

- **No duplicates.** `SUBMITTING` is written down before `sbatch` is called. If the answer is lost, the job is searched by its unique name. Until this is clear, another submission is refused.
- **No answer is not a result.** If the scheduler is unavailable, the last state stays and is marked as not current. If there is no record of a job, the state is `UNKNOWN`, never `COMPLETED`.
- **Attempts are kept.** A new attempt needs a new approval, has its own folders, and starts from the beginning. It does not continue a stopped calculation.

## Files of a run

| File | Content |
|---|---|
| `RUN/manifest.json` | The proposal. Written once |
| `RUN/state.json` | Approval, attempts, present state, history. A used approval is stored with its attempt |
| `RUN/attempts/N/job/` | Job script, configuration, the source of the pipeline at the approved commit, and the program that compares the files inside the job |
| `RUN/attempts/N/log/` | `slurm.out`, `slurm.err`, start and end. Not every line in `slurm.err` is an error |
| `RUN/attempts/N/tmp/` | Temporary files of the job. They stay there |
| `RUN/attempts/N/results.json` | The inventory. Written again each time you ask for the results |
| `OUTPUT/RUN-N/` | Output of the pipeline |

They contain your question and paths, so keep them private. Files of a job, also the results, can be read by your user only. Change the rights of the results yourself if a group needs them. Other users can still see the names of the results if they may open your `outputs` folder. With the default settings of SLURM, they can also see the name and the folder of your jobs.

**Before you pass results on, look for private paths.** The report, the logs, some tables and the archive `*_results.tar.gz` contain the complete paths of your folders.

## Failures

Nothing is repeated, enlarged, changed or deleted automatically. `status` says what failed and what you can do.

| Cause | Meaning |
|---|---|
| `OUT_OF_MEMORY`, `TIMEOUT` | A limit was reached. More needs a new proposal |
| `NODE_FAILURE`, `PREEMPTED` | The cluster stopped the job |
| `INPUT_MISSING`, `INPUT_CHANGED`, `CONFIGURATION_CHANGED` | A file is not the approved one. The pipeline was not started |
| `CONTAINER_MISSING`, `CONTAINER_CHANGED`, `APPTAINER_MISSING`, `CONTAINER_START_FAILED` | The environment cannot be used. Nothing else is used instead |
| `PERMISSION_DENIED` | The job cannot use a file or folder |
| `SUBMISSION_REFUSED`, `NOT_SUBMITTED`, `ALREADY_STARTED` | There is no job, or a second one ended at once |
| `PIPELINE_FAILED`, `UNEXPECTED_EXIT` | Read the logs |

## Results

`results` makes separate statements. None of them implies the next one.

| Statement | Question |
|---|---|
| `job` | What did the scheduler report? |
| `process` | How did the program end? |
| `pipeline` | Did the pipeline write its final records? |
| `requested_analyses` | Was each requested analysis completed? |
| `outputs` | Is everything there that the pipeline listed? |
| `scientific_findings` | Always `NOT INTERPRETED` |

The pipeline continues after some failed stages. **A completed job can therefore have a failed or skipped analysis, and this is not evidence of no effect.**

**Also read the log of the pipeline,** `OUTPUT/RUN-N/logs/run.log`. `results` lists only the warnings that the pipeline puts into its record. Others are only in the log, for example that no mitochondrial genes were found, so that the filter for them has no effect. The log can also name lanes as `Experimental unit` in the analysis of cell types. There they are only used to count cells. The replicate analysis uses the unit that you confirmed, and the log names it too.

**Read `report.html`, not `report.md`.** In the tested version of the pipeline, some links to figures in `report.md` are broken, in our run 12 of 30. `report.html` shows all 32 figures.

## Apptainer

The [container page](container.md) explains how to build, test and identify the image. It was built and tested on one cluster. The image holds the Python packages, not the pipeline: each job gets the source of the approved commit.

The job uses `--containall --no-home --cleanenv` and mounts five places: the dataset and the job files read-only; logs, output and a temporary folder writable. Packages in your home folder and variables of your shell do not get in. With `gpus` above 0, `--nv` is added. The image has no GPU packages.

## Reproducibility

| Recorded for each run | File |
|---|---|
| Your question, every decision, and how it was confirmed | `manifest.json` |
| All settings of the pipeline, also its defaults and the random seed | `manifest.json`, `job/config.yaml` |
| Checksum of the dataset and of the image | `manifest.json`; compared again by the job |
| Commit of the pipeline. Version, commit and code checksum of this program | `manifest.json`; the source of the pipeline itself is in `job/pipeline/` |
| Resources, job number, times, memory (`K` is 1,024 bytes), exit code | `manifest.json`, `state.json`, `results.json` |
| Every output file with its size | `results.json`; `results` shows at most 200 of them, figures last |

**Keep the folder of the run together with the results.** The report of the pipeline does not name the commit. It says `not a git checkout`, because the job gets the source without Git. The name of the compute node is only in the results, in `logs/run_manifest.json`.

To repeat a run, prepare it again with another output folder and compare both outputs:

```text
python scripts/compare_outputs.py OUTPUT_A OUTPUT_B
```

With the same image, commit, data, settings and number of CPUs, the tables should be equal. Another type of processor can change the last digits. Keep the image file: two builds of one definition are not the same file. **An equal result shows that the computation can be repeated. It does not show that the finding is true in new samples.**

## AI clients

The MCP server can only plan, unless it is started with your settings. In the [file of your client](mcp-server.md#connect-claude-code), replace everything after `mcp`:

```text
"args": ["-m", "perturbseq_agent.cli", "mcp", "--execution", "/path/to/settings.json"]
```

The server then uses the folders `data` and `studies` of the settings. It does not find studies that you confirmed in another folder. Five tools are added:

| Tool | What it does |
|---|---|
| `prepare_execution` | Writes a proposal from `study`, `runtime` and `resources` |
| `inspect_execution` | Shows it, and whether the next attempt is approved |
| `submit_approved_execution` | Submits one approved attempt |
| `get_execution_status` | Asks the scheduler once |
| `list_execution_results` | Lists the inventory |

The model sees no complete paths, no accounts or partitions, no labels of donors or samples, no free text of the scheduler, and no warnings or error texts of a run. You find them in a terminal with `run status` and `run results`. Names of output files are shown.

### Error codes

| Code | Meaning |
|---|---|
| `RUN_NOT_FOUND` | There is no run with this identifier |
| `CONFIGURATION_NOT_READY` | The pipeline did not accept the configuration, or something is missing |
| `PIPELINE_MISMATCH` | The configuration was checked with another pipeline version than the one that would run |
| `INPUT_NOT_SUPPORTED` | Only one .h5ad file can be the input of a run |
| `OUTPUT_NOT_ALLOWED` | The output folder is not inside an approved one, or is not empty |
| `CONTAINER_NOT_USABLE` | The selected image is missing or cannot be read. Nothing else is used instead |
| `ALREADY_PREPARED` | The same execution is approved or active under another identifier |
| `NOT_APPROVED` | The researcher has not approved this attempt |
| `APPROVAL_NOT_VALID` | The approval cannot be given or used in this state, or the typed words are not right |
| `CHANGED_AFTER_PROPOSAL` | Something is not as it was proposed. A new proposal is needed |
| `ALREADY_SUBMITTED` | This attempt has a job already |
| `SUBMISSION_UNCERTAIN` | A job may exist. This has to be clarified before another submission |
| `SCHEDULER_UNAVAILABLE` | The scheduler gave no answer, so the step may not have happened. Ask for the state |
| `NOT_FINISHED` | The run has not ended, so there are no results to list |
| `NO_ACTIVE_JOB` | The run has no active job that could be cancelled |

The [codes of a study](architecture/mcp-study-tools.md#errors) can also occur.

## Troubleshooting

| Problem | Solution |
|---|---|
| `PIPELINE_MISMATCH` | `PYTHONPATH` must name the `src` folder of the clone in the settings, at the selected commit and without changes |
| `CONFIGURATION_NOT_READY` | The error lists what is missing. Check it with `preview` |
| The approval ended although you changed nothing | The error names the difference. `agent` is the code of this program: it was updated, or your assistant and your terminal use two installations. [Set up the terminal](installation.md#in-every-new-terminal) |
| `sbatch cannot be started` | Set `slurm.commands`, or load the module of your cluster first |
| The state stays `UNKNOWN` | The accounting can be late. If a submission was lost, look with `squeue --me` and `sacct`, then use `reconcile` |
| The job waits for a long time | Ask `squeue` for the reason. This program does not change the request |
| `CONTAINER_START_FAILED` | Read `slurm.err`. Often a folder is not visible on the node. See also the [container page](container.md#troubleshooting) |
| The pipeline stops at once and asks for sample metadata | The file has several lanes. Set `"metadata.require_for_multilane": false` in the [runtime file](usage.md#preview-the-configuration) |

## Before the first real run

1. Ask your institution for partition, account and limits, and whether containers and AI clients are allowed.
2. [Build the image](container.md), write your settings, and run `scripts/check_container.py`.
3. Make the [demonstration](demonstration.md#part-3-one-run-with-and-without-the-agent): one small synthetic run with this program and one without it. Only this shows that the folders and the image work on your compute nodes, and that the folder `runs` accepts locks (`flock`) where you type the commands. The locks prevent two submissions at the same time. The demonstration does not try two commands at once, so submit a run from one computer only.

Before you use it for a real study, also [run the complete tests of the pipeline](container.md#run-the-tests-of-the-pipeline) in the image, and resolve the open scientific questions of the pipeline version that you use.

## Limitations

- Linux only. macOS was not tested, and Windows cannot manage runs.
- The cluster needs accounting (`sacct`). Without it, a finished job stays `UNKNOWN`.
- One job for one run: no arrays, no dependencies, no several computers.
- No notification. Somebody has to ask for the state.
- No continuation of a stopped calculation.
- Only one `.h5ad` file as input.
- Results are listed, not read or interpreted.
- Times have two forms. This program writes UTC, with an offset. `started`, `finished` and usually `ended` come from the scheduler, in the local time of the cluster and without an offset. The identifier of a run also has the local time. The history says when this program noticed a state, not when it began.
- `run show` describes the next attempt. After a submission it therefore says `this attempt is not approved`, also for an approved run that has ended. The approval that was used is in `state.json`.
- Nothing is cleaned up. Old runs, logs, temporary files and results stay until you delete them.
