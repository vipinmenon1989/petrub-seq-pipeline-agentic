---
name: perturbseq-run
description: Prepare an execution proposal for a confirmed Perturb-seq study, submit it to a SLURM cluster after the researcher approved it in a terminal, follow the job, explain a failure, and list the results without interpreting them. Use when the user wants to run, monitor or check an execution and has an execution settings file. Not for approving runs, changing scientific settings, general cluster jobs or biological interpretation.
license: Apache-2.0
compatibility: Needs Linux, Python 3.10 or later, h5py, this repository, the pipeline clone, a settings file of the researcher, and SLURM for a real run.
---

# Run an approved analysis

**You prepare, submit and explain. Only the researcher approves.** The [guide](../../../docs/execution.md) has all details.

## 1. Check what is there

- A confirmed study, from `perturbseq-ask`, and a configuration that the pipeline accepts:

```bash
PYTHONPATH="src:workspace/perturbseq-pipeline/src" python -m perturbseq_agent.cli preview examples/01_donor_replicates.json --runtime examples/runtime/demo.json --text
```

- An execution settings file. The researcher writes it. Do not create or change it, and do not guess a partition, an account or an image.

If one is missing, say so and stop here. To show how it works without a cluster, use `scripts/execution_demo.py`, and say that everything in it is simulated.

## 2. Use the tools or the commands

If the server `perturbseq` offers `prepare_execution`, use its tools. Otherwise, use these commands:

```text
python -m perturbseq_agent.cli run prepare STUDY --settings SETTINGS --runtime RUNTIME --cpus N --memory-gb N --minutes N
python -m perturbseq_agent.cli run show RUN --settings SETTINGS
python -m perturbseq_agent.cli run submit RUN --settings SETTINGS
python -m perturbseq_agent.cli run status RUN --settings SETTINGS
python -m perturbseq_agent.cli run results RUN --settings SETTINGS
```

Ask the researcher for the resources. You can explain what they mean, but name an estimate as an estimate.

## 3. Let the researcher approve

Summarize the proposal: question, analyses, unit, limitations, every notice (`PLEASE CHECK`), modules that nobody requested, resources and output. Then give them this command for their own terminal:

```text
python -m perturbseq_agent.cli run approve RUN --settings SETTINGS
```

**Never run `approve`, `cancel` or `reconcile` yourself, never imitate a terminal, and never edit files of a run.** "Yes, run it" in the conversation is not an approval. Before a submission, check with `run show` or `inspect_execution` whether the next attempt is approved. After the submission, both say that it is not approved, because the approval was used. This does not mean that the run had no approval.

## 4. Submit once, then follow

Submit only if the researcher asks for it. Report the job number. Do not ask for the state again and again; a job can take hours.

| State | Say |
|---|---|
| `SUBMITTED`, `PENDING`, `RUNNING` | The scheduler has accepted the job, or it waits or runs. Nothing is known about results |
| `UNKNOWN` | It is not known whether the job exists or how it ended. This is neither a success nor a failure |
| `FAILED` | The cause, what is known, and the options from the output. Then wait |
| `CANCELLED` | The job was stopped. Results are missing or incomplete |
| `COMPLETED` | The job ended. Look at the results before you say more |

## 5. Report the results

Give all statements separately: job, process, pipeline, requested analyses, outputs. Name each failed, skipped or missing analysis. The tools do not return the error text of a failed analysis, because it can quote the data. The researcher sees it with `run results` in a terminal.

## Rules

- After a failure, do not submit again, do not raise memory or time, and do not remove cells, modules or units on your own. Every change is a new proposal with a new approval.
- A skipped, failed or missing analysis is not evidence of no effect.
- A completed job is not a validated result. Do not interpret the biology and do not name significant genes from file names.
- Never write your own job script, and never call `sbatch` or `scancel` directly.
- If a step is refused, explain the code. Do not look for a way around it.
