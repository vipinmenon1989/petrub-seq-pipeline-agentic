"""Reads what an AnnData file (.h5ad) contains, and proposes what its columns could mean.

Observed facts and proposals are kept apart. A candidate is a reason to ask the researcher, never a decision:
roles, controls, units and populations are confirmed in ``confirmation.py``.

``inspect_dataset(path)`` is the only entry point. The command line uses it, and other interfaces should too: it prints
nothing, asks nothing, writes nothing, and keeps no state. Errors are ``InspectionError`` with a fixed ``code``.

The file is opened read-only. Metadata is read one column at a time. Of each expression matrix, only a small
sample of values is read. Needs ``h5py``, which the planning commands do not.
"""

from __future__ import annotations

import hashlib
import platform
import re
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

from . import __version__
from .capabilities import CAPABILITIES
from .schemas import Candidate, ColumnProfile, DatasetProfile, MatrixProfile

MAX_LISTED = 50  # columns with more values are counted, not listed
SAMPLE = 100_000  # expression values read from each matrix

#: Words in a column name that suggest a role. They say what a column is called, not what it is.
NAME_HINTS = {
    "perturbation": r"target|perturb|knock_?(out|down)|(^|_)ko(_|$)",
    "guide": r"guide|s?grna",
    "cell_type": r"cell_?(type|class|label|annotation)|annotation",
    "donor": r"donor|patient|subject|individual",
    "sample": r"sample|orig_ident|library|specimen",
    "replicate": r"replicate|(^|_)rep(_|\d|$)",
    "organoid": r"organoid(?!.*pool)",
    "organoid_pool": r"pool(?!ed_)",
    "batch": r"batch",
    "lane": r"(^|_)lane|gem_?(group|well)|flow_?cell",
    "condition": r"condition|treatment|stim|(^|_)dose|time_?point|(^|_)day(_|$)|genotype",
    "induction": r"induc|doxy|(^|_)dox(_|$)",
}
#: Roles whose identifiers are sometimes stored as numbers.
NUMERIC_ROLES = {"donor", "sample", "replicate", "organoid", "organoid_pool", "batch", "lane", "condition"}
UNIT_ROLES = ("donor", "replicate", "organoid", "organoid_pool", "sample")
TECHNICAL_ROLES = ("batch", "lane")
CONTROL_LABEL = re.compile(
    r"non[-_. ]?target|(^|[-_. ])(ntc|ctrl|neg|wt)([-_. ]|\d|$)|control|scramble|safe[-_. ]?harbou?r|aavs1"
    r"|wild[-_. ]?type",
    re.IGNORECASE,
)
#: Text that often stands for "no value". It is reported, and never turned into a missing value silently.
PLACEHOLDER = re.compile(
    r"\s*|n/?a|nan|none|null|unknown|unassigned|undefined|ambiguous|multiplet|doublet|[-?]+"
    r"|not[-_. ](recoverable|available|applicable|assigned|determined|recorded|known)",
    re.IGNORECASE,
)
GENE_NAME_COLUMNS = ("gene_symbol", "gene_symbols", "gene_name", "gene_names", "feature_name", "symbol")


#: Code -> meaning. Programs should use the code, because the message can change.
ERROR_CODES = {
    "MISSING_DEPENDENCY": "The optional package h5py is not installed",
    "FILE_NOT_FOUND": "The path is not an existing file",
    "FILE_NOT_READABLE": "The file exists, but this user may not read it",
    "NOT_HDF5": "The file is not HDF5, or it is damaged",
    "NOT_ANNDATA": "The HDF5 file does not have the structure of an AnnData file",
    "EXTERNAL_DATA": "Parts of the file are links to other files, which are not followed",
}


class InspectionError(ValueError):
    """The file cannot be inspected. ``code`` is one of ERROR_CODES."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass
class Column:
    """One metadata column in memory: a code for each cell, -1 for a missing value."""

    kind: str  # 'category', 'text', 'boolean', 'integer' or 'number'
    codes: Any
    labels: List[str]

    def counts(self) -> List[int]:
        import numpy as np

        return np.bincount(self.codes[self.codes >= 0], minlength=len(self.labels)).tolist()

    def fingerprint(self) -> str:
        """Changes if a value of any cell changes."""
        return _digest("\0".join(self.labels).encode(), self.codes.astype("int64").tobytes())

    def grouping(self) -> str:
        """Equal for two columns that divide the cells in the same way, whatever the groups are called."""
        import numpy as np

        _, first, inverse = np.unique(self.codes, return_index=True, return_inverse=True)
        order = np.empty(len(first), dtype="int64")
        order[np.argsort(first)] = np.arange(len(first))
        groups = np.where(self.codes < 0, -1, order[inverse.reshape(-1)])
        return _digest(groups.astype("int64").tobytes())


def _digest(*parts: bytes) -> str:
    return hashlib.sha256(b"\1".join(parts)).hexdigest()[:16]


# --- Reading HDF5 ----------------------------------------------------------------


@contextmanager
def open_dataset(path: Path) -> Iterator[Any]:
    """Open an AnnData file read-only."""
    try:
        import h5py
    except ImportError:
        message = "reading .h5ad files needs the Python package 'h5py'; see the README"
        raise InspectionError("MISSING_DEPENDENCY", message) from None
    if not Path(path).is_file():
        raise InspectionError("FILE_NOT_FOUND", f"{path} is not a file")
    try:
        file = h5py.File(path, "r")
    except PermissionError:
        raise InspectionError("FILE_NOT_READABLE", f"no permission to read {path}") from None
    except OSError as error:
        raise InspectionError("NOT_HDF5", f"{path} cannot be read as HDF5: {error}") from None
    with file:
        _refuse_external_data(file)
        if not {"obs", "var"} <= set(file) or not all(isinstance(file[name], h5py.Group) for name in ("obs", "var")):
            raise InspectionError(
                "NOT_ANNDATA",
                f"{path} has no 'obs' and 'var' groups. It is not an AnnData file, or it comes from a version before "
                "0.7; then read it once with a current anndata and save a copy.",
            )
        yield file


def _refuse_external_data(group: Any, depth: int = 3) -> None:
    """HDF5 can include data from other files. Following that would read files which nobody named.

    Three levels cover everything that is read here, for example obs/<column>/codes.
    """
    import h5py

    for name in group:
        link = group.get(name, getlink=True)
        node = None if isinstance(link, h5py.ExternalLink) else group.get(name)
        if isinstance(link, h5py.ExternalLink) or (
            isinstance(node, h5py.Dataset) and (node.external or node.is_virtual)
        ):
            place = f"{group.name.rstrip('/')}/{name}"
            raise InspectionError("EXTERNAL_DATA", f"{place!r} is stored in another file, which is not opened")
        if depth > 1 and isinstance(node, h5py.Group):
            _refuse_external_data(node, depth - 1)


def column_names(frame: Any) -> List[str]:
    return [_as_text(name) for name in frame.attrs.get("column-order", [])]


def _as_text(value: Any) -> str:
    return value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)


def _index_name(frame: Any) -> str:
    return _as_text(frame.attrs.get("_index", "_index"))


def read_column(file: Any, name: str, frame: str = "obs") -> Column:
    """Read one column. Missing values stay missing."""
    import h5py
    import numpy as np

    node = file[frame][name]
    categories = None
    if isinstance(node, h5py.Group) and "categories" in node:
        codes, categories = node["codes"][()], node["categories"]
    elif isinstance(node, h5py.Dataset) and "categories" in node.attrs:  # anndata 0.7
        codes, categories = node[()], file[node.attrs["categories"]]
    if categories is not None:
        labels, used = _texts(categories), np.unique(codes[codes >= 0])
        position = np.full(len(labels) + 1, -1, dtype="int64")  # the last entry serves the code -1
        position[used] = np.arange(len(used))
        return Column("category", position[codes], [labels[i] for i in used])  # without unused categories

    if isinstance(node, h5py.Group):
        if not {"values", "mask"} <= set(node):
            encoding = node.attrs.get("encoding-type")
            raise InspectionError("NOT_ANNDATA", f"column {name!r} has the unknown encoding {encoding!r}")
        missing, node = node["mask"][()].astype(bool), node["values"]
    else:
        missing = None
    if node.dtype.kind in "OS":
        values, kind = np.asarray(_texts(node), dtype=object), "text"
    else:
        values = node[()]
        kind = {"b": "boolean", "i": "integer", "u": "integer"}.get(values.dtype.kind, "number")
    if missing is None:
        missing = np.isnan(values) if values.dtype.kind == "f" else np.zeros(len(values), dtype=bool)
    if values.dtype.kind == "b" or str(node.attrs.get("encoding-type", "")) == "nullable-boolean":
        kind, values = "boolean", values.astype(bool)
    codes = np.full(len(values), -1, dtype="int64")
    unique, codes[~missing] = np.unique(values[~missing], return_inverse=True)
    if kind == "number" and len(unique) <= MAX_LISTED and np.all(np.mod(unique, 1) == 0):
        kind, unique = "integer", unique.astype("int64")  # whole numbers become decimal when a value is missing
    return Column(kind, codes, [str(value) for value in unique.tolist()])


def _texts(dataset: Any) -> List[str]:
    return [_as_text(value) for value in dataset[()].tolist()]


def _matrix(file: Any, location: str) -> MatrixProfile:
    """Size and storage of a matrix, and a look at a sample of its values."""
    import h5py
    import numpy as np

    node = file[location]
    if isinstance(node, h5py.Group):
        storage = _as_text(node.attrs.get("encoding-type", node.attrs.get("h5sparse_format", "sparse")))
        shape = node.attrs.get("shape", node.attrs.get("h5sparse_shape"))
        data, step = node["data"], SAMPLE // 5
    else:
        storage, shape, data = "dense", node.shape, node
        step = max(1, SAMPLE // 5 // max(1, int(np.prod(node.shape[1:]))))
    # Five blocks spread over the file, because the first cells can come from a single sample.
    starts = sorted({max(0, int(start)) for start in np.linspace(0, max(0, data.shape[0] - step), 5)})
    if data.shape and data.shape[0] <= 5 * step:
        starts, step = [0], data.shape[0]  # small enough to read completely
    blocks = [np.asarray(data[start : start + step]).reshape(-1) for start in starts] if data.size else []
    values = np.concatenate(blocks) if blocks else np.empty(0)
    return MatrixProfile(
        location=location,
        shape=tuple(int(n) for n in shape),
        storage=storage,
        dtype=str(data.dtype),
        stored_values=int(data.size),
        sampled_values=int(values.size),
        whole_numbers=bool(np.all(np.mod(values, 1) == 0)) if values.size else None,
        minimum=float(values.min()) if values.size else None,
        maximum=float(values.max()) if values.size else None,
    )


# --- Proposals ------------------------------------------------------------------------


def _profile(column: Column) -> ColumnProfile:
    counts = column.counts()
    # A different value for every cell is an identifier of cells, which is never listed.
    listed = column.kind != "number" and len(column.labels) <= MAX_LISTED and max(counts, default=0) > 1
    pairs = sorted(zip(column.labels, counts), key=lambda pair: -pair[1])
    return ColumnProfile(
        kind=column.kind,
        n_unique=len(column.labels),
        n_missing=int((column.codes < 0).sum()),
        values=dict(pairs) if listed else None,
        placeholders={} if column.kind == "number" else {v: n for v, n in pairs if PLACEHOLDER.fullmatch(v)},
        grouping=column.grouping(),
        fingerprint=column.fingerprint(),
    )


def _candidates(name: str, column: ColumnProfile, n_cells: int, genes: Set[str]) -> List[Candidate]:
    """Roles that the name or the values of a column suggest, each with its reason."""
    if column.kind == "number" or not column.n_unique:
        return []
    simple, found = re.sub(r"\W+", "_", name.lower()), []
    for role, hint in NAME_HINTS.items():
        match = re.search(hint, simple)
        if not match or (column.kind == "integer" and (role not in NUMERIC_ROLES or column.n_unique > n_cells / 2)):
            continue
        found.append(Candidate(role, name, f"its name contains {match[0].strip('_')!r}"))
    labels = [value for value in column.values or () if not PLACEHOLDER.fullmatch(value)]
    known = sum(value in genes for value in labels)
    if known >= 2 and known >= len(labels) / 2:
        reason = f"{known} of its {len(labels)} values are names of genes in this file"
        if any(candidate.role == "perturbation" for candidate in found):
            reason = f"{next(c.reason for c in found if c.role == 'perturbation')}, and {reason}"
        found = [c for c in found if c.role != "perturbation"] + [Candidate("perturbation", name, reason)]
    return found


def distinct(profile: DatasetProfile, role: str) -> List[List[str]]:
    """Candidate columns of a role. Columns that divide the cells in the same way are one group."""
    groups: Dict[str, List[str]] = {}
    for candidate in profile.candidates:
        if candidate.role == role:
            groups.setdefault(profile.columns[candidate.column].grouping, []).append(candidate.column)
    complete_first = sorted(groups.values(), key=lambda names: (profile.columns[names[0]].n_missing, names[0]))
    return complete_first


def only_placeholders(column: ColumnProfile) -> bool:
    return bool(column.placeholders) and len(column.placeholders) == column.n_unique


def _open_points(profile: DatasetProfile) -> Tuple[List[str], List[str]]:
    """What the file does not contain, and what it leaves open."""
    missing, ambiguous = [], []
    for role in NAME_HINTS:
        groups, label = distinct(profile, role), role.replace("_", " ")
        empty = [names[0] for names in groups if only_placeholders(profile.columns[names[0]])]
        for name in empty:
            value = next(iter(profile.columns[name].placeholders))
            missing.append(f"{label}: column {name!r} exists, but holds only {value!r}.")
        if not groups:
            missing.append(f"{label}: no candidate column.")
        elif len(groups) - len(empty) > 1:
            total = sum(len(names) for names in groups)
            ambiguous.append(f"{label}: {total} candidate columns divide the cells in {len(groups)} different ways.")
    if not any(m.looks_like_counts for m in profile.matrices):
        missing.append("raw counts: no matrix with whole numbers was found.")
    for column, labels in profile.control_labels.items():
        if len(labels) > 1:
            ambiguous.append(f"control: column {column!r} has several labels that could be controls: {list(labels)}.")
    complete = {c: sum(v.values()) for c, v in profile.control_labels.items() if not profile.columns[c].n_missing}
    first = {total: column for column, total in reversed(complete.items())}
    if len(first) > 1:
        found = ", ".join(f"{total:,} in {column!r}" for total, column in sorted(first.items()))
        ambiguous.append(f"control: complete columns disagree on the number of control cells: {found}.")
    return missing, ambiguous


def _capabilities(profile: DatasetProfile) -> Dict[str, str]:
    """What the metadata could support, if the researcher confirms it. Not a feasibility decision."""
    result = {}
    for capability in CAPABILITIES.values():
        gaps = [
            f"no candidate for the role {role!r}" for role in capability.required_columns if not distinct(profile, role)
        ]
        if capability.needs_raw_counts and not any(m.looks_like_counts for m in profile.matrices):
            gaps.append("no candidate for raw counts")
        if capability.min_units:
            units = [
                names[0]
                for role in capability.unit_roles or UNIT_ROLES
                for names in distinct(profile, role)
                if profile.columns[names[0]].n_unique >= capability.min_units
            ]
            if not units:
                gaps.append(f"no candidate unit with at least {capability.min_units} values")
        result[capability.id] = f"NOT SUPPORTED BY THE METADATA: {'; '.join(gaps)}" if gaps else "NEEDS CONFIRMATION"
    return result


# --- Inspection -------------------------------------------------------------------------


def inspect_dataset(path: Path) -> DatasetProfile:
    """Describe an AnnData file (.h5ad). Opens it read-only and changes nothing.

    The result has observed facts, proposals (``candidates``, ``control_labels``, ``capabilities``) and open points
    (``missing``, ``ambiguous``). ``dataclasses.asdict`` makes it ready for JSON. Raises ``InspectionError``.
    """
    path = Path(path).resolve()
    try:
        return _inspect(path)
    except InspectionError:
        raise
    except (AttributeError, IndexError, KeyError, OSError, TypeError, ValueError) as error:
        raise InspectionError("NOT_ANNDATA", f"{path} has an unexpected structure or is damaged: {error}") from error


def _provenance() -> Dict[str, Any]:
    import h5py

    return {
        "tool": f"perturbseq-agent {__version__}",
        "python": platform.python_version(),
        "h5py": h5py.__version__,
        "inspected_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "settings": {"max_listed_values": MAX_LISTED, "sampled_values_per_matrix": SAMPLE},
    }


def _inspect(path: Path) -> DatasetProfile:
    with open_dataset(path) as file:
        obs, var = file["obs"], file["var"]
        n_cells, n_genes = (len(frame[_index_name(frame)]) for frame in (obs, var))
        var_columns = column_names(var)
        genes = set(_texts(var[_index_name(var)]))
        for name in var_columns:
            if name.lower() in GENE_NAME_COLUMNS:
                genes.update(read_column(file, name, "var").labels)

        columns, skipped, candidates = {}, [], []
        for name in column_names(obs):
            try:
                columns[name] = _profile(read_column(file, name))
            except InspectionError as error:
                skipped.append(str(error))
                continue
            candidates += _candidates(name, columns[name], n_cells, genes)

        locations = ["X"] if "X" in file else []
        locations += [f"layers/{name}" for name in file.get("layers", ())]
        locations += ["raw/X"] if "raw" in file and "X" in file["raw"] else []
        profile = DatasetProfile(
            source=str(path),
            size_bytes=path.stat().st_size,
            modified=datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(timespec="seconds"),
            n_cells=n_cells,
            n_genes=n_genes,
            columns=columns,
            unreadable_columns=skipped,
            var_columns=var_columns,
            matrices=[_matrix(file, location) for location in locations],
            has_raw="raw" in file,
            embeddings={name: _shape(node) for name, node in file.get("obsm", {}).items()},
            other_keys={
                part: sorted(file[part]) for part in ("uns", "obsp", "varm", "varp") if len(file.get(part, ()))
            },
            candidates=candidates,
            provenance=_provenance(),
        )
    for role in ("perturbation", "guide"):
        for names in distinct(profile, role):
            for name in names:
                values = profile.columns[name].values or {}
                labels = {value: n for value, n in values.items() if CONTROL_LABEL.search(value)}
                if labels:
                    profile.control_labels[name] = labels
    profile.missing, profile.ambiguous = _open_points(profile)
    profile.capabilities = _capabilities(profile)
    return profile


def _shape(node: Any) -> Optional[List[int]]:
    shape = getattr(node, "shape", None)
    if shape is None:
        shape = node.attrs.get("shape")
    return None if shape is None else [int(n) for n in shape]
