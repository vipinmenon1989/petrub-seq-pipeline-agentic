# Planned MCP tools: from a question to a plan

**This is a contract, not a server.** It continues the page about [`inspect_dataset`](mcp-dataset-inspection.md). Each tool will call one existing Python function, which the command line already uses. None of the functions prints, asks, saves or starts anything.

## Tools

| Planned tool | Function | Input | Output |
|---|---|---|---|
| `inspect_dataset` | `perturbseq_agent.inspector.inspect_dataset` | Path | `DatasetProfile` |
| `validate_intent` | `perturbseq_agent.intent.validate_intent` | Fields, words of the researcher, profile | List of issues; empty if the fields can be shown |
| `propose_interpretation` | `perturbseq_agent.study.propose`, or `perturbseq_agent.study.start_study` for a new study | Record, turn, profile | New record |
| `identify_missing_information` | `perturbseq_agent.study.assess_study` | Record, profile | Status, questions with choices, restrictions, limitations, cell numbers |
| `confirm_study_design` | `perturbseq_agent.study.confirm_decisions` | Record, turn with the exact answer, profile | New record |
| `generate_analysis_plan` | `perturbseq_agent.study.planning_request`, then `perturbseq_agent.orchestrator.run` | Record, profile | Plan, questions or refusal |
| `preview_configuration` | `perturbseq_agent.pipeline_adapter.preview` | Result of the plan, runtime settings | Preview with six separate statements |

The input schema of an interpretation is produced by `perturbseq_agent.intent.interpretation_schema`, or `study schema` on the command line. It is ordinary JSON Schema and belongs to no provider. Some providers accept only a part of JSON Schema for structured output, so an adapter may have to simplify it, above all the open names `columns.NAME`. The check in `validate_intent` stays the same.

## Effects

| | Functions today | Task of the later server |
|---|---|---|
| **Changes** | None. A step returns a new record. Only the command line saves it, as a file `*.study.json` | Decide where records are kept, and who may read them |
| **Reading** | `propose`, `confirm_study_design`, `identify_missing_information` and `generate_analysis_plan` read the confirmed columns of the inspected file | Accept only approved folders |
| **Network** | None | Local transport first |
| **Execution** | Not possible. No state after `READY_FOR_PLANNING` exists in a study, and none after `AWAITING_APPROVAL` in a plan | Keep it so until an approval exists |
| **Privacy** | A record contains the words of the researcher, labels and the path of the file. It contains no cells | Treat records as confidential |

**Confirmation.** The function can check that an answer was given after a proposal and which fields it covers. It cannot check that a person wrote it. A server should therefore let the client ask the person directly before it calls `confirm_study_design`, and not leave this to the model.

## Errors

```json
{"error": {"code": "INTENT_REJECTED", "message": "...", "issues": [{"code": "QUOTE_NOT_FOUND", "field": "perturbation", "message": "..."}]}}
```

| Code | Meaning |
|---|---|
| `INTENT_REJECTED` | At least one issue from the table below. Nothing was stored |
| `STUDY_NOT_READY` | A request was asked for before everything was confirmed |
| `INVALID_INPUT` | The record, the profile or the turn does not have the documented structure |
| `DATASET_CHANGED` | The file is not the one that was inspected |

The errors of [`inspect_dataset`](mcp-dataset-inspection.md#errors) can also occur, because the file is read again.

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
