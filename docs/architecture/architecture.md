# Architecture

This page describes the planning prototype. It reads a structured request, checks it and proposes an analysis plan. It can translate the plan into a pipeline configuration. It cannot execute an analysis.

| Functional today | Planned |
|---|---|
| Structured JSON request | Natural-language questions through a language model |
| Metadata summary written by the researcher | Inspection of real dataset files |
| Capability registry with three analyses | More capabilities |
| Deterministic validation and planning | Agent reasoning and tool selection |
| Configuration preview, checked by the pipeline | Check of the input files |
| Workflow states up to `AWAITING_APPROVAL` | Approval, execution on SLURM, monitoring, recovery |
| Command line | MCP server |

The prototype contains no language model, and its behaviour does not depend on one.

## 1. Overall architecture

Solid boxes exist. Dashed boxes are planned.

```mermaid
flowchart TD
    R[Researcher] --> J[JSON request]
    J --> CLI[cli.py]
    CLI --> S[schemas.py<br>checks the structure]
    S --> O[orchestrator.py]
    O --> P[planner.py]
    O --> V[validation.py]
    O --> W[state.py]
    C[(capabilities.py<br>registry)] --> O
    O --> OUT[Plan, questions or refusal]
    OUT --> R
    OUT --> AD[pipeline_adapter.py]
    RT[Runtime JSON] --> AD
    AD <--> CFG[(Config class of<br>the pipeline)]
    AD --> PV[Configuration preview]
    PV --> R

    LLM[Language model]:::planned -.-> J
    INS[Dataset inspection]:::planned -.-> J
    MCP[MCP server]:::planned -.-> O
    PV -.-> EX[Execution after approval]:::planned

    classDef planned stroke-dasharray: 5 5
```

| Module | Responsibility |
|---|---|
| `schemas.py` | The objects that components exchange. Rejects malformed input and keeps unknown information as `None` |
| `capabilities.py` | What the pipeline offers: purpose, requirements, limitations, settings, entry point |
| `validation.py` | Checks one capability against one request |
| `planner.py` | Selects the necessary pipeline modules and builds the plan |
| `state.py` | Allowed workflow states and their history |
| `orchestrator.py` | Connects the steps and decides to ask, refuse or plan |
| `pipeline_adapter.py` | Translates a plan into the pipeline's configuration and asks the pipeline to check it |
| `cli.py` | Reads the files and prints the result |

## 2. From request to plan

```mermaid
flowchart TD
    A[Question and dataset summary] --> B{Is an analysis requested?}
    B -- no --> Q[NEEDS_CLARIFICATION]
    B -- yes --> C{Is it in the registry?}
    C -- no --> X[BLOCKED]
    C -- yes --> D[Find the necessary modules]
    D --> E[Validate each module]
    E --> F{Any check failed?}
    F -- yes --> X
    F -- no --> G{Any information missing?}
    G -- yes --> Q
    G -- no --> H[Build the plan]
    H --> I[AWAITING_APPROVAL]
```

Each check has one of four outcomes:

| Outcome | Meaning | Effect |
|---|---|---|
| `PASSED` | Fulfilled, according to the summary | None |
| `WARNING` | Possible, but the reader must know something | Listed as a limitation |
| `MISSING` | The researcher can supply it | A question, no plan |
| `FAILED` | Cannot be supported as stated | A refusal, no plan |

If the request is not planned, the result also names other analyses that pass the same checks. They are not added to a plan, because they answer a different question.

### Rules for experimental units

- The declared unit is used exactly. No other column replaces it.
- Without a declared unit, the researcher is asked. Lanes are never used automatically.
- Incomplete identifiers stop the analysis. No cells are dropped.
- Several lanes of one donor are one donor.
- A lane that is declared explicitly is accepted, with a warning that lanes are not biological replicates.
- A result across organoid pools is not described as reproducible across donors.

## 3. Boundary with the scientific pipeline

```mermaid
flowchart LR
    subgraph Agent[This repository]
        REG[Capability registry]
        PLAN[Plan with pipeline settings]
        TEST[Contract test]
    end
    subgraph Pipeline[perturbseq-pipeline]
        CFG[Configuration]
        SCI[Statistics and final feasibility]
        REP[Reports and module status]
    end
    TEST -- compares registry with --> CFG
    REG --> PLAN --> ADA[Adapter]
    ADA -- preview --> CFG
    ADA -. planned: approved run .-> SCI
    CFG -.-> SCI --> REP
    REP -. planned: read evidence .-> PLAN
```

- **The agent** checks whether a request is complete and consistent with the design. This is preliminary.
- **The pipeline** decides finally, because only it sees the cells. It computes every statistic.
- The pipeline is a separate dependency, pinned to an exact commit in the [README](../../README.md#local-setup-with-the-pipeline). Planning works without it.
- Planning never imports the pipeline. Only `preview` does, and only its configuration modules. The contract test compares settings, defaults and entry points with the pipeline source, so that a change there is noticed here.

The plan contains the settings that the requested analysis needs. It is not a complete configuration.

### Configuration preview

```mermaid
flowchart TD
    P[Plan] --> C{Do plan and runtime<br>settings agree?}
    R[Runtime settings] --> C
    C -- no --> X[CONFLICTING: nothing is replaced]
    C -- yes --> M{Input and output stated?}
    M -- no --> I[INCOMPLETE]
    M -- yes --> N[Nested configuration]
    N --> D{Pipeline importable?}
    D -- no --> U[NOT_CHECKED]
    D -- yes --> V[Config.from_dict, type check, Config.validate]
    V --> OK[PASSED or FAILED]
```

The preview makes six separate statements. None of them implies the next one.

| Statement | Question | Best value today |
|---|---|---|
| `biological_request` | Is there a plan? | `AWAITING_APPROVAL` |
| `configuration` | Is everything stated, without contradiction? | `COMPLETE` |
| `pipeline_validation` | Does the pipeline accept the settings? | `PASSED` |
| `input_files` | Do the files exist, with the stated columns? | `NOT_CHECKED` |
| `scientific_feasibility` | Can the data support the analysis? | `NOT_ESTABLISHED` |
| `execution` | May it be run? | `NOT_AUTHORIZED` |

The last three never change in this version.

- **The plan has priority.** A runtime setting that contradicts it is a conflict, and no configuration is built.
- **Runtime settings are grouped** into `inputs`, `outputs`, `resources` and `analysis_settings`. A scientific setting among the file paths is rejected. An analysis setting that the plan did not review is listed for confirmation.
- **Modules outside the plan are named,** including those that the pipeline enables by default. They are not switched off automatically.
- **Types are checked by the adapter,** because the pipeline accepts a wrong type in some sections without a message.
- **The pipeline copy is named** in the result, because several copies can be installed. The adapter does not compare its commit with the pinned one.

### Availability

| State | Meaning |
|---|---|
| `AVAILABLE` | Implemented, with the stated limitations |
| `RESTRICTED` | Usable for some designs only |
| `NOT_VERIFIED` | Exists, but is not planned by the agent |
| `UNSUPPORTED` | Does not exist |

Availability describes the software. Whether an analysis suits a dataset is a separate question, which validation answers for each request.

## 4. Workflow states

```mermaid
stateDiagram-v2
    [*] --> INITIALIZED
    INITIALIZED --> VALIDATING
    VALIDATING --> NEEDS_CLARIFICATION
    VALIDATING --> BLOCKED
    VALIDATING --> PLAN_READY
    PLAN_READY --> AWAITING_APPROVAL
    NEEDS_CLARIFICATION --> [*]
    BLOCKED --> [*]
    AWAITING_APPROVAL --> [*]
```

Any other transition raises an error. No state follows `AWAITING_APPROVAL`, so the prototype cannot start a computation. To answer a question, correct the JSON file and run the command again.

## 5. Request format

See the files in [`examples/`](../../examples). Unknown information is `null` or left out. Unknown field names are rejected, so a typing error is not mistaken for missing information.

| Column field | Meaning |
|---|---|
| `role` | `perturbation`, `cell_type`, `donor`, `replicate`, `organoid`, `organoid_pool`, `batch` or `lane` |
| `n_unique` | Number of different values |
| `n_missing` | Perturbed and control cells without a value |
| `values` | The values, if there are few |
| `n_units_with_both_groups` | Units that hold both perturbed and control cells |

### Runtime file

Keys are the setting names of the pipeline, for example `input.h5ad`. See [`examples/runtime/`](../../examples/runtime).

| Group | Sections of the pipeline configuration |
|---|---|
| `inputs` | `input`, `metadata` |
| `outputs` | `run`, `output`, `report` |
| `resources` | `compute`, `scaling`, `storage` |
| `analysis_settings` | All others |

Unknown values are left out. In `analysis_settings`, `null` is allowed, because the pipeline uses it to switch off a limit.

## 6. Current limits

- The agent trusts the metadata summary. It does not open the dataset.
- It does not check cell numbers, confounding or statistical power.
- A preview does not check whether input files exist.
- Screens with several perturbations per cell are not described by the request format.
- The minimum number of units is the default of the pipeline and cannot be changed in the request.
- Workflow state exists only while the command runs.
