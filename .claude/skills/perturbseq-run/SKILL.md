---
name: perturbseq-run
description: Prepare an execution proposal for a confirmed Perturb-seq study, submit it to a SLURM cluster after the researcher approved it in a terminal, follow the job, explain a failure, and list the results without interpreting them. Use when the user wants to run, monitor or check an execution and has an execution settings file. Not for approving runs, changing scientific settings, general cluster jobs or biological interpretation.
license: Apache-2.0
compatibility: Needs Linux, Python 3.10 or later, h5py, this repository, the pipeline clone, a settings file of the researcher, and SLURM for a real run.
---

# Run an approved analysis

The instructions are shared with other assistants and stored once. Before any other step, read this file completely and follow it: [`.agents/skills/perturbseq-run/SKILL.md`](../../../.agents/skills/perturbseq-run/SKILL.md), relative to the repository root.

If you cannot read it, stop and say so. Do not continue from memory.

Only the researcher approves a run, in a terminal. Never approve, cancel or reconcile a run yourself.
