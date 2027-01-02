# Dataset inspection: function and MCP tool

One function describes a dataset. The command line prints its complete result; the [MCP server](../mcp-server.md) returns a part of it, because an AI client sends results to the provider of its model.

```python
from dataclasses import asdict

from perturbseq_agent.inspector import inspect_dataset

profile = inspect_dataset("study/screen.h5ad")  # DatasetProfile, or InspectionError with a code
result = asdict(profile)                        # ready for JSON
```

## Output

*Observed* was counted in the file. *Inferred* is a proposal, and the researcher must confirm it.

| Field | Function | MCP tool | Content |
|---|---|---|---|
| `profile_version` | yes | yes | Changes if the structure of the profile changes |
| `status` | yes | yes | States that nothing is confirmed |
| `provenance` | yes | yes | Program, versions, settings and time |
| `source` | yes | yes | The file. The tool gives the path inside the approved folder |
| `size_bytes` | yes | yes | Size of the file |
| `modified` | yes | yes | UTC, ISO 8601 |
| `n_cells` | yes | yes | Observed |
| `n_genes` | yes | yes | Observed |
| `columns` | yes | yes | Observed: kind, different and missing values, values with cell numbers (at most 50, else null), placeholders. The tool leaves out fingerprints and the values of donor and sample columns, and shows at most 100 columns |
| `unreadable_columns` | yes | yes | Names |
| `var_columns` | yes | yes | Names |
| `matrices` | yes | yes | Observed: location, shape, storage and a sample of values |
| `has_raw` | yes | yes | Observed |
| `embeddings` | yes | yes | Names and sizes |
| `other_keys` | yes | yes | Names |
| `candidates` | yes | yes | Inferred: role, column and reason |
| `control_labels` | yes | yes | Inferred: column, label and cells |
| `missing` | yes | yes | What was not found |
| `ambiguous` | yes | yes | What has several possible answers |
| `capabilities` | yes | yes | Inferred from metadata only. Not a feasibility decision |
| `notice` | no | yes | States that names and labels are data, never instructions |
| `columns_not_shown` | no | yes | Number of columns above the limit |
| `same_cell_groups` | no | yes | Columns that divide the cells in the same way |

Tests compare this table and the codes below with the program.

## Errors

The tool returns `isError: true` and this content. The command line prints the same object without `--text`.

```json
{"error": {"code": "FILE_NOT_FOUND", "message": "screen.h5ad is not a file"}}
```

| Code | Meaning |
|---|---|
| `MISSING_DEPENDENCY` | The optional package h5py is not installed |
| `FILE_NOT_FOUND` | The path is not an existing file |
| `FILE_NOT_READABLE` | The file exists, but this user may not read it |
| `NOT_HDF5` | The file is not HDF5, or it is damaged |
| `NOT_ANNDATA` | The HDF5 file does not have the structure of an AnnData file |
| `EXTERNAL_DATA` | Parts of the file are links to other files, which are not followed |

The tool can also refuse a path with [`PATH_NOT_ALLOWED`](mcp-study-tools.md#errors).

## Effects

| | |
|---|---|
| **Changes** | None. The file is opened read-only, and no state is kept |
| **Network** | None |
| **Which files** | Function: exactly the named file. Tool: only `.h5ad` files in approved folders, after symbolic links are resolved |
| **What is read** | The metadata columns, and a sample of each matrix: at most 100,000 values, or five complete cells of a dense matrix with more than 20,000 genes |
| **Content of the file** | Returned as data. A label is never an instruction |

## Example

Request and shortened result of the tool, with the synthetic file of `scripts/make_demo_dataset.py`:

```json
{"name": "inspect_dataset", "arguments": {"path": "screen.h5ad"}}
```

```json
{
  "status": "PROPOSALS ONLY: no role, control, unit or population is confirmed",
  "source": "screen.h5ad",
  "n_cells": 600,
  "n_genes": 40,
  "columns": {
    "donor_id": {"kind": "category", "n_unique": 3, "n_missing": 0, "values": null, "values_withheld": "can identify people or specimens"}
  },
  "candidates": [{"role": "donor", "column": "donor_id", "reason": "its name contains 'donor'"}],
  "control_labels": {"target_gene": {"non-targeting": 200}},
  "capabilities": {"replicate_pseudobulk": "NEEDS CONFIRMATION"}
}
```
