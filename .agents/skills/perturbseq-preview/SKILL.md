---
name: perturbseq-preview
description: Translate a Perturb-seq request and a runtime JSON file (input files, output folder, resources) into a configuration preview for the scientific pipeline, and report conflicts, missing information and default modules. Use when a plan exists and the user wants to see or check the pipeline configuration. Not for running the pipeline, submitting jobs or checking data files.
license: Apache-2.0
compatibility: Needs Python 3.10 or later and this repository. Validation by the pipeline also needs the separate pipeline clone and its Python environment.
---

# Preview a pipeline configuration

Show how a plan would look as a pipeline configuration, and whether the pipeline accepts the settings. **A preview never authorizes a run. Never start the pipeline.**

## 1. Get the two files

| File | Content | Demonstration |
|---|---|---|
| Request | Question and dataset summary, as for `perturbseq-plan`, or the export of `confirm` from `perturbseq-inspect` | `examples/01_donor_replicates.json` |
| Runtime | Input files, output folder, resources, extra analysis settings | `examples/runtime/demo.json` |

`examples/runtime/conflict.json` demonstrates a contradiction. The [runtime file format](../../../docs/architecture/architecture.md#runtime-file) lists the groups.

With a request from an inspected file, the plan already contains the input file, the perturbation column, the control labels and the count layer. Do not repeat them in the runtime file. If only a part of the cells was chosen, the preview stays `INCOMPLETE` until the researcher provides a file with these cells, because the pipeline cannot select them.

Ask the researcher for paths and settings. Do not invent them, and do not move a setting from the request into the runtime file. Save new files in `scratch/`.

## 2. Run the command

From the repository root:

```bash
PYTHONPATH="src:workspace/perturbseq-pipeline/src" python -m perturbseq_agent.cli preview examples/01_donor_replicates.json --runtime examples/runtime/demo.json --text
```

In PowerShell, first set `$env:PYTHONPATH = "src;workspace/perturbseq-pipeline/src"`. If `python` is not found, try `python3`.

Add `--write-config FILE.yaml` only if the user asks for a file. Exit code 0 means that a preview was made, not that everything is accepted.

## 3. Report the result

Report all six status lines. None of them implies the next one.

| Line | Values and meaning |
|---|---|
| `biological request` | `AWAITING_APPROVAL`: a plan exists. Otherwise follow `perturbseq-plan` first |
| `configuration` | `COMPLETE`; `INCOMPLETE`: ask for the listed items; `CONFLICTING`: show both values; `NOT_BUILT`: there is no plan |
| `pipeline validation` | `PASSED`: names, types and values are accepted; `FAILED`: quote the message; `NOT_CHECKED`: nobody has checked the settings |
| `input files` | Always `NOT_CHECKED`. `PASSED` above is possible although a file does not exist |
| `scientific feasibility` | Always `NOT_ESTABLISHED`. The preview does not look at cell numbers, confounding or power |
| `execution` | Always `NOT_AUTHORIZED` |

Then report:

- **Conflicts.** Ask the researcher which value is right. Do not choose, and do not edit a file to remove the conflict without their decision.
- **Modules with the origin "pipeline default".** They would run although nobody requested them. Say how to switch them off, and let the researcher decide.
- **Everything under "Please confirm",** above all analysis settings that the plan did not review.
- **All limitations** in the output.

## If the pipeline is not available

- `NOT_CHECKED` with "cannot be imported": the clone or its environment is missing. Say that the configuration is **not validated**. Everything else in the preview is still useful. The [installation guide](../../../docs/installation.md#the-scientific-pipeline) has the setup. Install nothing unless the user asks.
- "does not know the sections": Python found another version of the pipeline. Compare the line `Checked with:` with the folder `workspace/perturbseq-pipeline/src`, and check `PYTHONPATH`. Do not remove sections from the request.

Known gap: input given under the pipeline section `samples` is not recognized and is reported as missing.

## Rules

- Do not change the experimental unit or the control to reach `COMPLETE` or `PASSED`.
- Never summarize the result as "ready to run" or "validated" without saying what was checked.
- If the user asks to run the analysis, explain that a run needs its own proposal and an approval by the researcher in a terminal, and use `perturbseq-run`.
