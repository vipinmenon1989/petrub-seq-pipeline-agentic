# Planned MCP tool: dataset inspection

**This is a contract, not a server.** No MCP server exists in this repository yet. The page fixes what a later server will offer, so that it only has to call the existing function.

The Model Context Protocol (MCP) lets an AI client call functions with defined inputs and outputs. The tool will be a thin wrapper around one Python function, which the command line already uses:

```python
from dataclasses import asdict

from perturbseq_agent.inspector import inspect_dataset

profile = inspect_dataset("study/screen.h5ad")  # DatasetProfile, or InspectionError with a code
result = asdict(profile)                        # ready for JSON
```

## Definition

```json
{
  "name": "inspect_dataset",
  "title": "Inspect a Perturb-seq dataset",
  "description": "Describe an AnnData file (.h5ad): size, metadata columns, expression matrices, and proposals for perturbation, control, cell-type and unit columns. Proposals are not decisions: the researcher must confirm them. Reads the file only. Runs no analysis.",
  "inputSchema": {
    "type": "object",
    "properties": {
      "path": {
        "type": "string",
        "description": "Path of the .h5ad file on the computer of the server. It must be inside a folder that the server was allowed to read."
      }
    },
    "required": ["path"],
    "additionalProperties": false
  },
  "outputSchema": {
    "type": "object",
    "properties": {
      "profile_version": {"type": "integer", "description": "Changes if the structure of the profile changes"},
      "status": {"type": "string", "description": "States that nothing is confirmed"},
      "provenance": {"type": "object", "description": "Program, versions, settings and time"},
      "source": {"type": "string", "description": "The inspected file"},
      "size_bytes": {"type": "integer"},
      "modified": {"type": "string", "description": "UTC, ISO 8601"},
      "n_cells": {"type": "integer"},
      "n_genes": {"type": "integer"},
      "columns": {"type": "object", "description": "OBSERVED. Column -> kind, n_unique, n_missing, values with cell numbers (at most 50, else null), placeholders, grouping, fingerprint"},
      "unreadable_columns": {"type": "array", "items": {"type": "string"}},
      "var_columns": {"type": "array", "items": {"type": "string"}},
      "matrices": {"type": "array", "items": {"type": "object"}, "description": "OBSERVED. Location, shape, storage and the result of a sample of values"},
      "has_raw": {"type": "boolean"},
      "embeddings": {"type": "object"},
      "other_keys": {"type": "object"},
      "candidates": {"type": "array", "items": {"type": "object"}, "description": "INFERRED. Role, column and reason"},
      "control_labels": {"type": "object", "description": "INFERRED. Column -> label -> cells"},
      "missing": {"type": "array", "items": {"type": "string"}},
      "ambiguous": {"type": "array", "items": {"type": "string"}},
      "capabilities": {"type": "object", "description": "INFERRED from metadata only. Not a feasibility decision"}
    },
    "required": ["profile_version", "status", "provenance", "source", "n_cells", "n_genes", "columns", "matrices", "candidates", "missing", "ambiguous", "capabilities"]
  },
  "annotations": {
    "readOnlyHint": true,
    "destructiveHint": false,
    "idempotentHint": true,
    "openWorldHint": false
  }
}
```

A test compares the output fields with `DatasetProfile`, and the codes below with the program.

## Errors

The tool returns a result with `isError: true` and this content. The command line prints the same object if `--text` is not used.

```json
{"error": {"code": "FILE_NOT_FOUND", "message": "study/screen.h5ad is not a file"}}
```

| Code | Meaning |
|---|---|
| `MISSING_DEPENDENCY` | The optional package h5py is not installed |
| `FILE_NOT_FOUND` | The path is not an existing file |
| `FILE_NOT_READABLE` | The file exists, but this user may not read it |
| `NOT_HDF5` | The file is not HDF5, or it is damaged |
| `NOT_ANNDATA` | The HDF5 file does not have the structure of an AnnData file |
| `EXTERNAL_DATA` | Parts of the file are links to other files, which are not followed |

## Effects and data access

| | Already true for the function | Task of the later server |
|---|---|---|
| **Changes** | None. The file is opened read-only, nothing is written, no state is kept | Keep it so. Exporting a profile is a separate action |
| **Network** | None | Local transport first. A remote server needs authentication |
| **Which files** | Exactly the named file. Links to other files are refused | **Accept only approved folders,** after symbolic links are resolved. The function itself has no such list |
| **What is returned** | Totals for each column, and the labels of columns with at most 50 values. No column with a different value for each cell, and no expression values except the smallest and largest of a sample | Labels can contain donor identifiers, and the result contains the path. Decide whether the client may see them |
| **Content of the file** | Returned as data | Mark it as untrusted. A label is never an instruction |
| **Effort** | Reads the metadata columns and at most 100,000 values of each matrix | Set a time limit |

## Example

Request:

```json
{"name": "inspect_dataset", "arguments": {"path": "scratch/synthetic_screen.h5ad"}}
```

Response, shortened. The file is the synthetic one of `scripts/make_demo_dataset.py`:

```json
{
  "profile_version": 1,
  "status": "PROPOSALS ONLY: no role, control, unit or population is confirmed",
  "n_cells": 600,
  "n_genes": 40,
  "columns": {
    "donor_id": {"kind": "category", "n_unique": 3, "n_missing": 0, "values": {"D1": 200, "D2": 200, "D3": 200}}
  },
  "candidates": [{"role": "donor", "column": "donor_id", "reason": "its name contains 'donor'"}],
  "control_labels": {"target_gene": {"non-targeting": 200}},
  "capabilities": {"replicate_pseudobulk": "NEEDS CONFIRMATION"}
}
```

Confirmation and planning can become tools in the same way: `confirm` and `run` are also functions without terminal input. Their contracts belong to the phase that builds the server.
