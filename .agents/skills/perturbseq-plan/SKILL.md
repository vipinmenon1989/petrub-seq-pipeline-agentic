---
name: perturbseq-plan
description: Check a structured Perturb-seq request (biological question plus dataset summary, as JSON) and propose a preliminary analysis plan with the planning command of this repository. Use to plan a perturbation analysis, to evaluate an example request, or to explain why a design such as one donor on several lanes is supported or refused. Not for running analyses or opening dataset files.
license: Apache-2.0
compatibility: Needs Python 3.10 or later and this repository. No other package and no network access.
---

# Plan a Perturb-seq analysis

Turn a structured request into a preliminary plan with the existing command, and explain the result. The command decides; you explain. **Never run an analysis.**

## 1. Get the request

A request is a JSON file with the sections `question` and `dataset`. The [request format](../../../docs/architecture/architecture.md#5-request-format) describes the fields.

| Demonstration | File |
|---|---|
| Three donors | `examples/01_donor_replicates.json` |
| Experimental unit not stated | `examples/02_missing_unit.json` |
| One donor on four lanes | `examples/03_one_donor.json` |
| Organoid pools | `examples/04_organoid_pools.json` |

**If the researcher has a `.h5ad` file,** use the skill `perturbseq-inspect`. It counts the metadata and writes the request after the researcher has confirmed the roles. Nobody has to write the dataset section by hand.

If the researcher has only a description in words, offer to write the JSON together:

- Use only facts that the researcher stated. Leave everything else `null`, and keep the question in the researcher's sense.
- Never fill in these fields by assumption: `experimental_unit`, `control_population`, `role`, and all counts.
- Show the complete file and wait for confirmation before you use it.
- Save it as a new file in `scratch/`, which Git ignores. Do not change the files in `examples/`.

## 2. Run the command

From the repository root:

```bash
PYTHONPATH="src" python -m perturbseq_agent.cli plan examples/01_donor_replicates.json --text
```

Replace the file name with that of the request. In PowerShell, first set `$env:PYTHONPATH = "src"`. If `python` is not found, try `python3`.

Exit code 0 means that a decision was reached, which can be a refusal. Code 2 means that the file could not be read: show the message and correct the file together.

## 3. Report the result

Show the actual output or quote its decisive lines. Then explain the state:

| State | Meaning | What to do |
|---|---|---|
| `AWAITING_APPROVAL` | A plan exists | Explain steps, experimental unit and limitations |
| `NEEDS_CLARIFICATION` | Information is missing | Ask the listed questions. Do not answer them yourself |
| `BLOCKED` | The design does not support the request | Explain the reason |

Always include:

- the experimental unit, and what the result could be generalized to;
- **all** listed limitations, and what is left to the pipeline;
- that the plan is preliminary and has not been run;
- where the metadata come from. If the request has a `source`, they were counted in that file, and the researcher confirmed their meaning. If not, nobody compared them with a dataset.

## Rules

- Do not change the unit, the control or the question to obtain a plan. If the researcher wants another unit, say what the new result can and cannot show, and let them decide.
- Several lanes of one donor are one donor. A refusal because of too few units is not evidence that there is no effect.
- If the output names other possible analyses, present them as options that answer a different question.
- If the command fails, report the failure. Do not write a plan from your own knowledge instead.

Next step, if the researcher wants it: the skill `perturbseq-preview`.
