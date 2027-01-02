# Architecture

This page describes the program. It records the interpretation of a question, inspects a dataset file, reads a structured request, checks it and proposes an analysis plan. It can translate the plan into a pipeline configuration. People use it on the command line, and AI clients also through a local MCP server. After an approval by the researcher, it can submit the analysis to a SLURM cluster. This last part has its own page: [execution](../execution.md).

| Implemented | Not implemented |
|---|---|
| Questions in ordinary language, interpreted by the model of an assistant such as Codex or Claude Code and checked by the code | Direct use of a language model through an API |
| Structured JSON request | |
| Read-only inspection of `.h5ad` files; the researcher confirms the roles | Other file formats |
| Capability registry with three analyses | The other analyses of the pipeline, see [extending](../extending-the-workflow.md) |
| Deterministic validation and planning | |
| Configuration preview, checked by the pipeline | |
| Study record that can be resumed; planning states up to `AWAITING_APPROVAL` | |
| [Execution](../execution.md): proposal, approval, one SLURM job, states, inventory. Tested with a simulated cluster, and once on a real one | Larger data, GPUs, other clusters |
| Command line; skills for Codex and Claude Code; local [MCP server](../mcp-server.md) for these and other clients | [Remote server](../portability.md#local-and-remote-mcp-servers) for several users |

The program contains no language model. An assistant can use it through skills ([section 6](#6-use-through-an-ai-assistant)) or through the MCP server ([section 7](#7-the-mcp-server)), but the checks and refusals of the code do not depend on a model.

## 1. Overall architecture

```mermaid
flowchart TD
    D[(Dataset .h5ad)] --> INS[inspector.py]
    INS --> PR[Profile: facts and proposals]
    PR --> R[Researcher]
    R --> ST[Study file: question and confirmed roles]
    ST --> CO[confirmation.py]
    PR --> CO
    CO --> J[JSON request]
    R --> J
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

    R --> AI[Assistant with a language model]
    AI --> IN[intent.py<br>checks the interpretation]
    IN --> SR[(study.py<br>study record)]
    PR --> IN
    SR -- questions, proposals --> AI
    SR -- confirmed values only --> CO
    AI <--> MCP[mcp_server.py<br>tools]
    MCP --> WS[workspace.py<br>approved folders]
    WS --> INS
    WS --> IN
    WS --> O
    WS --> AD
    MCP -- form --> R
    PV --> EX[execution.py<br>proposal, approval, states]
    R -- approves in a terminal --> EX
    MCP -- only if enabled --> EX
    EX --> SL[slurm.py]
    SL --> JOB[Job: pipeline in Apptainer]
```

| Module | Responsibility |
|---|---|
| `schemas.py` | The objects that components exchange. Rejects malformed input and keeps unknown information as `None` |
| `inspector.py` | Reads a file and proposes roles. `inspect_dataset(path)` returns a `DatasetProfile` |
| `confirmation.py` | Applies the decisions of the researcher to the file and builds a request |
| `inspection_text.py` | Readable output of the two modules above |
| `intent.py` | The border to a language model: accepts or refuses an interpretation |
| `study.py`, `study_text.py` | The record of a conversation: proposals, decisions, questions, state, and its readable output |
| `capabilities.py` | What the pipeline offers: purpose, requirements, limitations, settings, entry point |
| `validation.py` | Checks one capability against one request |
| `planner.py` | Selects the necessary pipeline modules and builds the plan |
| `state.py` | Allowed workflow states and their history |
| `orchestrator.py` | Connects the steps and decides to ask, refuse or plan |
| `pipeline_adapter.py` | Translates a plan into the pipeline's configuration and asks the pipeline to check it |
| `workspace.py` | The border for AI clients: approved folders, private records, what may leave the program |
| `mcp_server.py` | Registers the operations of `workspace.py` as MCP tools, and asks the researcher. The only module that needs the MCP SDK |
| `launch.py` | Execution settings, limits, identity of the environment, job script |
| `execution.py`, `execution_text.py` | Proposal, approval, states and inventory of a run; its readable output and the view for AI clients |
| `slurm.py` | The only module that talks to the scheduler |
| `job_runner.py` | Runs inside the job: compares the files with the approved ones, then starts the pipeline |
| `cli.py` | Reads the files and prints the result. Starts the server |

### Inspection

The steps are separate, because a program can count but cannot know what a label means.

| Step | Who | Result |
|---|---|---|
| `inspect` | Program | **Observed** facts, and **candidates** with their reasons |
| Study file | Researcher | **Confirmed** question, roles, controls, population and count matrix |
| `confirm` | Program | Cells per group, units with both groups, and questions for everything left open |
| `plan`, `preview` | Program | As for a request written by hand |

- **Reading.** `h5py` opens the file read-only. Only one metadata column at a time is in memory, and a sample of each matrix in five blocks: at most 100,000 values, or five complete cells of a dense matrix with more than 20,000 genes.
- **Same content, other name.** Columns that divide the cells in the same way are shown as one candidate.
- **Placeholders** such as `not_available` are reported. They are not changed to missing values.
- **Changed files.** The profile has a fingerprint of each column. `confirm` refuses a confirmed column that has changed since the inspection (`DATASET_CHANGED`).
- **Traceable.** Profile and request name the program version, the file with size and date, and the times. There is no checksum of the complete file, because this would read all of a large file. An [execution](../execution.md#how-files-are-compared) compares files more strictly.
- **Untrusted content.** Links to other files are refused, and the readable output replaces control characters. A column with a different value for each cell is counted, but not listed.

The study file has two parts: `question`, as in a [request](#5-request-format), and `confirmed`:

| Field | Value | If left out |
|---|---|---|
| `columns` | Column and its role. Any column can have any role, also against a proposal | The planner asks for the roles that it needs |
| `control_labels` | Labels of the non-targeting controls | A question |
| `raw_counts` | `X` or `layers/<name>`; `false` if there are none | A question |
| `population` | `all_cells`, or a column with the values to keep | A question, if the compared cells differ in condition or induction |

### From words to a study

A language model interprets, the code checks, the researcher decides. The program has no model of its own. Codex or Claude Code reads the question and returns fields in a [fixed form](mcp-study-tools.md), and any other model could do the same.

```mermaid
flowchart LR
    W[Words of the researcher] --> M[Language model]
    M -->|fields with quote or reason| V{intent.py}
    V -- refused --> M
    V -- accepted --> P[Proposals]
    P --> A[Answer of the researcher]
    A --> D[Decisions]
    D --> C[confirm, plan, preview]
    D -- changed --> P
```

Each value in a study has a source, and the sources are never mixed:

| Source | Meaning | Who sets it | Checked by the code |
|---|---|---|---|
| Stated | The researcher's words say it | Assistant, with a quote | The quote exists. A name occurs in it literally |
| Suggested | Somebody concluded it | Assistant, with a reason | The value is allowed, and a column, label or matrix exists in the file |
| Observed | It was counted in the file | `inspect`, `confirm` | It cannot be written by an assistant |
| Confirmed | The researcher agreed | An answer after the proposal | The answer is stored with the value |
| Unknown | Nobody said it | Left out | Becomes a question if the analysis needs it |

- **All or nothing.** If one field of a step is refused, nothing of the step is stored.
- **Calculated, not remembered.** Status, questions, limitations and cell numbers are calculated again after each step, by the same `confirm`, `validate` and `build_plan` functions as for a request written by hand.
- **Changes.** A new value is a proposal beside the old decision until the researcher agrees. Other decisions stay. Only free texts that depend on the change must be confirmed again, because a program cannot see whether a text is still right.
- **Contradictions become questions,** for example donors in the question and pools as the unit, or five donors in words and three in the file.
- **One study, one record.** Decisions are never taken over into another study. If other data are connected, all decisions about the file must be confirmed again.

| Status | Meaning |
|---|---|
| `BLOCKED` | Not supported as stated |
| `NEEDS_CLARIFICATION` | A question is open |
| `NEEDS_CONFIRMATION` | Only the agreement of the researcher is missing |
| `READY_FOR_PLANNING` | `study request` can write the input of `plan`. This is not an approval |

### One function, several interfaces

| Interface | How it reaches `inspect_dataset` | State |
|---|---|---|
| Python | Direct call. The result is a `DatasetProfile` | Available |
| Command line | `cli.py` calls it and prints text or JSON | Available |
| Skill for Codex and Claude Code | Tells the assistant to run the command line | Available |
| MCP tool | `workspace.py` checks the path, calls it and returns a [part of the result](mcp-dataset-inspection.md) | Available |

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
    ADA -- approved run --> SCI
    CFG --> SCI --> REP
    REP -- inventory, no interpretation --> RES[Results of the run]
```

- **The agent** checks whether a request is complete and consistent with the design. This is preliminary.
- **The pipeline** decides finally, because only it sees the cells. It computes every statistic.
- The pipeline is a separate dependency, pinned to an [exact commit](../installation.md#the-scientific-pipeline). Planning works without it.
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

| Statement | Question | Best value in a preview |
|---|---|---|
| `biological_request` | Is there a plan? | `AWAITING_APPROVAL` |
| `configuration` | Is everything stated, without contradiction? | `COMPLETE` |
| `pipeline_validation` | Does the pipeline accept the settings? | `PASSED` |
| `input_files` | Do the files exist, with the stated columns? | `NOT_CHECKED` |
| `scientific_feasibility` | Can the data support the analysis? | `NOT_ESTABLISHED` |
| `execution` | May it be run? | `NOT_AUTHORIZED` |

The last three never change in a preview. An [execution](../execution.md) checks that the input file exists and is the approved one, and it has its own approval.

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

Any other transition raises an error. No state follows `AWAITING_APPROVAL`, so planning cannot start a computation. A run has its [own states](../execution.md#states) and its own approval. To answer a question, correct the JSON file and run the command again.

## 5. Request format

See the files in [`examples/`](../../examples). Unknown information is `null` or left out. Unknown field names are rejected, so a typing error is not mistaken for missing information.

| Column field | Meaning |
|---|---|
| `role` | `perturbation`, `cell_type`, `donor`, `replicate`, `organoid`, `organoid_pool`, `sample`, `batch`, `lane`, `guide`, `condition` or `induction` |
| `n_unique` | Number of different values |
| `n_missing` | Perturbed and control cells without a value |
| `values` | The values, if there are few |
| `n_units_with_both_groups` | Units that hold both perturbed and control cells |

`confirm` also fills `source`, `counts_location`, `control_labels`, `population`, `n_excluded`, `open_questions`, `remarks` and `provenance`. Leave them out of a request written by hand.

### Runtime file

Keys are the setting names of the pipeline, for example `input.h5ad`. See [`examples/runtime/`](../../examples/runtime).

| Group | Sections of the pipeline configuration |
|---|---|
| `inputs` | `input`, `metadata` |
| `outputs` | `run`, `output`, `report` |
| `resources` | `compute`, `scaling`, `storage` |
| `analysis_settings` | All others |

Unknown values are left out. In `analysis_settings`, `null` is allowed, because the pipeline uses it to switch off a limit.

## 6. Use through an AI assistant

```mermaid
flowchart TD
    R[Researcher] --> A[Codex or Claude Code]
    A --> K[Agent Skill]
    K --> C[Existing command line]
    subgraph Code[Deterministic Python code]
        C --> V[Biological validation]
        V --> AD[Pipeline adapter]
        AD --> P[Configuration preview]
    end
    P --> A
    A --> R
```

| | AI assistant with a skill | Python code |
|---|---|---|
| **Role** | Find the right command, ask for missing facts, explain the output | Check the design, build the plan, detect conflicts, ask the pipeline |
| **Same answer every time** | No | Yes |
| **Typical error** | Misunderstands, omits or invents something | A defect that a test can find |
| **Enforces the scientific rules** | No, it is only told to respect them | Yes |

An assistant can ignore an instruction. With correct metadata, it cannot make the command accept one donor as three. It could, however, write a wrong number into a request. Therefore a request that an assistant helped to write needs the researcher's confirmation.

### Files

| File | Read by | Content |
|---|---|---|
| `AGENTS.md` | Codex; Claude Code through the import | Project rules, stored once |
| `CLAUDE.md` | Claude Code | One line: `@AGENTS.md` |
| `.agents/skills/<name>/SKILL.md` | Codex; Claude Code through the pointer | The complete skill, stored once |
| `.claude/skills/<name>/SKILL.md` | Claude Code | The same metadata, and the instruction to read the complete skill |

The clients look for skills in different folders. Symbolic links would avoid the second file, but Git on Windows can check them out as plain text files. Small pointer files do not have this problem. Only the metadata exists twice, and a test compares it. The price: Claude Code has to open one more file, and it does so only if the model follows the pointer.

### What is portable

| Needs only Python and the repository | Needs local infrastructure |
|---|---|
| Instructions, skills, planning, conflict detection | Check by the pipeline: its clone and its Python environment |
| Preview without the check by the pipeline | Dataset inspection: the package `h5py` and access to the file. Execution: SLURM, Apptainer and an image |

### Skills and MCP

A skill is text that tells an assistant *how* to do a task. The Model Context Protocol (MCP) connects an assistant to a program that offers *functions* with defined inputs and outputs. The [MCP server](../mcp-server.md) offers inspection, conversation, planning and preview as such functions. The skills remain useful, because they explain when to use a function and how to report its result. Both call the same Python code.

## 7. The MCP server

```mermaid
sequenceDiagram
    actor R as Researcher
    participant H as Host with client<br>(Claude Code, Codex, Antigravity)
    participant M as Language model<br>(provider)
    participant S as MCP server<br>(local process)
    participant P as Python functions
    H->>S: start process, server/discover, tools/list
    S-->>H: tools with schemas
    R->>H: question
    H->>M: question and tool descriptions
    M-->>H: call propose_interpretation
    H->>S: tools/call (JSON-RPC, standard input)
    S->>P: check path, quotes and design
    P-->>S: state of the study
    S-->>H: result (standard output)
    H->>M: result
    M-->>H: call confirm_study_design
    H->>S: tools/call
    S-->>H: form, written from the record
    H->>R: show the form
    R-->>H: agree, or write what is wrong
    H->>S: answer
    S->>P: store the answer
    S-->>H: CONFIRMED
```

| Decision | Reason |
|---|---|
| Official Python SDK, version 2 | It follows the protocol, old and new. Writing the protocol again would add code that is not about biology |
| Optional, in its own environment | Planning needs no package, and the SDK needs a newer Python |
| Standard input and output only | One user, one computer. No port, no account, no encryption to manage. The operating system already decides which user may read which file |
| `workspace.py` without MCP code | The border can be tested without a client, and another protocol could use it |
| No session in the server | The name of a study is the handle and the record is a file. A restart loses nothing |
| No orchestrator with its own plan | The model of the client chooses the tool. The state of the study decides whether the step is possible, and each result names the next one |
| The form is written by the server | A model can describe a proposal wrongly. The researcher confirms the text of the program, not that of the model |

**On a cluster** these are four different things. The server is a small program next to the client, on a login or development node. SLURM distributes long calculations to compute nodes. Apptainer packs the software for such a calculation. A remote server would serve several people over a network, with accounts and encryption. The first one exists. The second and third are used by an [approved execution](../execution.md), which was tested with a simulation and used once on a real cluster. The last one does not exist.

### Execution

The main target is an institutional cluster with SLURM, and **Apptainer is the preferred container runtime**. [Portability](../portability.md) explains what another system would need.

| Decision | Reason |
|---|---|
| A run has its own approval | The confirmation of a study is about biology, not about the use of a cluster |
| The approval belongs to a checksum, and the proposal is built again before the submission | An approval cannot be used for something that the researcher has not seen |
| The job compares dataset, configuration and image again | It can wait for days |
| Each job gets a copy of the source of the approved commit | A later change in the clone cannot reach a waiting job |
| The intention is written down before `sbatch` is called, and each job has a unique name | After an interruption, the job can be found instead of submitted twice |
| States and manifests are JSON files | One researcher, few runs. A database would add a service and no certainty |
| No execution tools by default, and never an approval tool | A model can prepare and explain. It cannot decide |
| A missing image stops the run | Another environment would silently change the result |

## 8. Current limits

- A request written by hand is trusted. Only `confirm` compares metadata with the file.
- Whether samples are independent cannot be read from a file. It rests on the statement of the researcher.
- Only AnnData files since version 0.7 are read. Candidates are found by English names and by gene names.
- It reports cell numbers of inspected files, but does not judge them. It does not check confounding or statistical power.
- A preview does not check whether input files exist. An execution does.
- The [execution](../execution.md#limitations) was used only once on a real cluster, with a small synthetic dataset. Failures were only simulated.
- Input given under the pipeline section `samples` is not recognized and is reported as missing.
- The skills have not been tested in conversations with a model.
- The code cannot see whether a sentence was understood correctly, or whether a person gave a recorded answer. The MCP server asks through the client, and a client can be set up to answer automatically.
- A study has one requested analysis. A second question needs a second study.
- Screens with several perturbations per cell are not described by the request format.
- The minimum number of units is the default of the pipeline and cannot be changed in the request.
- The workflow state of a plan exists only while the command runs. The study record is kept, but it does not know which requests were written from it.
