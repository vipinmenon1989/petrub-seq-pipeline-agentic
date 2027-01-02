# MCP tools: from a question to a plan

The [MCP server](../mcp-server.md) offers seven tools for planning. This page is their contract. The tools for executions, which are off by default, are described with the [execution](../execution.md#ai-clients). The exact JSON Schemas come from the server itself (`tools/list`); `scripts/mcp_demo.py FOLDER --show-messages` prints the messages.

## Tools

Each tool calls one method of `perturbseq_agent.workspace.Workspace` with the same name, and that method calls the functions that the command line also uses.

| Tool | Functions | Input | Result |
|---|---|---|---|
| `inspect_dataset` | `perturbseq_agent.inspector.inspect_dataset` | `path` | A [part of the profile](mcp-dataset-inspection.md) |
| `validate_intent` | `perturbseq_agent.intent.validate_intent` | `fields`, `words`, `dataset` | `valid` and `issues` |
| `propose_interpretation` | `perturbseq_agent.study.start_study`, `perturbseq_agent.study.propose` | `study`, then `question` for a new study or `message` for an existing one; `fields`, `questions`, `dataset` | State of the study |
| `identify_missing_information` | `perturbseq_agent.study.refreshed` | `study` | State of the study |
| `confirm_study_design` | `perturbseq_agent.study_text.confirmation_form`, `perturbseq_agent.study.confirm_decisions` | `study` only | `outcome`, `answer` and the state |
| `generate_analysis_plan` | `perturbseq_agent.study.planning_request`, `perturbseq_agent.orchestrator.run` | `study` | Plan, questions or refusal |
| `preview_configuration` | `perturbseq_agent.pipeline_adapter.preview` | `study`, `runtime` | Preview with six separate statements |

**State of a study:** `status`, `next_step`, `confirmed`, `to_confirm`, `open_questions`, `restrictions`, `limitations`, `other_possible_analyses`, `observed`, `cells`, and always `execution: NOT_AUTHORIZED`.

An interpretation has the form of `perturbseq_agent.intent.interpretation_schema`, or `study schema` on the command line.

## Order

The server keeps no session. The name of the study is the handle, and the record is a file, so a study can be continued after a restart. The possible steps follow from the state, which is calculated again in each call:

| State | `confirm_study_design` | `generate_analysis_plan`, `preview_configuration` |
|---|---|---|
| `BLOCKED` | Refused | Refused |
| `NEEDS_CLARIFICATION` | Possible for what was proposed | Refused |
| `NEEDS_CONFIRMATION` | Possible | Refused |
| `READY_FOR_PLANNING` | `NOTHING_TO_CONFIRM` | Possible |

## Confirmation

1. The model calls `confirm_study_design` with the name of the study.
2. The server writes the form from the record and returns it to the client as a question (*elicitation*).
3. The client shows it to the person and sends the answer.
4. The server compares the form with the present record. Only if they agree, it stores the answer.

| `outcome` | Answer of the person | Effect |
|---|---|---|
| `CONFIRMED` | Agreed, and wrote nothing | All values of the form are confirmed |
| `CHANGE_REQUESTED` | Wrote something, with or without agreement | Nothing is confirmed. The words are stored and can be quoted |
| `NOT_CONFIRMED` | Declined, closed the form or did not agree | Nothing changes |

The record says how each decision was made (`via`): `form of the MCP client`, `terminal`, or `written answer` for an answer that came as JSON through the command line. The server treats a written answer as a proposal, because an assistant could have written it. The [guide](../mcp-server.md#you-confirm-not-the-model) says what the server can and cannot enforce.

## Effects

| | |
|---|---|
| **Changes** | `propose_interpretation` and `confirm_study_design` write `NAME.study.json` and `NAME.profile.json` in the studies folder, readable by the user only. Nothing else is written |
| **Reading** | `.h5ad` files in approved folders |
| **Network** | None. Messages go through standard input and output |
| **Execution** | Not possible with these tools |
| **Privacy** | No donor or sample labels, no cell names, no complete paths, no fingerprints. At most 100 columns, and texts up to 2,000 characters. The form of `confirm_study_design` goes to the person, so it is complete and shows these labels |

## Errors

A failed call has `isError: true` and this content:

```json
{"error": {"code": "INTENT_REJECTED", "message": "...", "issues": [{"code": "QUOTE_NOT_FOUND", "field": "perturbation", "message": "..."}]}}
```

| Code | Meaning |
|---|---|
| `PATH_NOT_ALLOWED` | The path is not inside an approved folder, or is not a `.h5ad` file |
| `STUDY_NOT_FOUND` | There is no study with this name |
| `STUDY_EXISTS` | A question was given for a study that already has one |
| `STUDY_NOT_READY` | The step is not possible in the present state. The error lists what is missing |
| `NOTHING_TO_CONFIRM` | No proposal waits for the researcher |
| `LABELS_WITHHELD` | The column can identify people or specimens, so its labels cannot be used here |
| `CHANGED_MEANWHILE` | The study changed while the researcher was reading the form. Nothing was confirmed |
| `CONFIRMATION_UNAVAILABLE` | The client cannot ask the researcher. The error has the command for a terminal |
| `INTENT_REJECTED` | At least one issue from the table below. Nothing was stored |
| `INVALID_INPUT` | The record, the settings or the turn does not have the documented structure |
| `DATASET_CHANGED` | The file is not the one that was inspected |

The errors of [`inspect_dataset`](mcp-dataset-inspection.md#errors) can also occur. Input that does not fit the schema is refused by the SDK before a function is called.

| Issue | Meaning |
|---|---|
| `UNKNOWN_FIELD` | The field does not exist |
| `INVALID_VALUE` | Wrong type, or not one of the allowed values |
| `NOT_A_CONFIRMATION` | The source is neither `stated` nor `suggested` |
| `QUOTE_NOT_FOUND` | The researcher did not write the quoted words |
| `NOT_LITERAL` | A name is called `stated`, but the quote does not contain it |
| `REASON_MISSING` | A suggestion has no reason |
| `NO_DATASET` | The field needs an inspected file |
| `NOT_IN_DATASET` | The column, label or matrix is not in the file |
| `ALREADY_DECIDED` | The researcher has already decided this |
| `NOTHING_TO_ACCEPT` | There is no proposal for this field |
| `NO_ANSWER` | The answer of the researcher is missing |
