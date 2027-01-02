"""Write a small synthetic Perturb-seq file (.h5ad), to try 'inspect' without real data. Needs h5py.

    python scripts/make_demo_dataset.py scratch/synthetic_screen.h5ad [VARIANT]

600 cells, 40 genes, 3 donors on 6 lanes. All values are invented. Like real files, it has problems on purpose:
an older annotation with gaps, an organoid column without information, cells before induction, and normalized
values in X while the counts are in a layer. The variants differ in one point each; see VARIANTS.

The variant 'analysis' has the same columns, but 900 cells and 2,000 genes, so that the scientific pipeline can
analyse it with its default quality limits. It is the dataset of docs/demonstration.md.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, Iterable

import h5py
import numpy as np

TARGETS = ("GENE_A", "GENE-B2", "non-targeting")
CELLS, GENES = 600, 40
ANALYSIS_CELLS, ANALYSIS_GENES = 900, 2000
VARIANTS = {
    "complete": "as described above",
    "no_unit": "no donor column, only lanes",
    "two_units": "donors, and pools that divide the cells in another way",
    "unclear_label": "the possible controls are called CTRL_2, without an explanation",
    "analysis": "large enough for a run of the pipeline, with invented effects of both perturbations",
}


def columns(variant: str = "complete") -> Dict[str, Any]:
    """Every donor, lane and cell type holds all targets."""
    if variant not in VARIANTS:
        raise ValueError(f"unknown variant {variant!r}; known: {sorted(VARIANTS)}")
    cells = ANALYSIS_CELLS if variant == "analysis" else CELLS
    cell = np.arange(cells)
    cell_type = np.array(["progenitor", "neuron"])[cell // 3 % 2]
    data = {
        "target_gene": np.array(TARGETS)[cell % 3],
        "cell_type": cell_type,
        "cell_type_old": np.where(cell % 5 == 0, None, cell_type),
        "donor_id": np.array(["D1", "D2", "D3"])[cell * 3 // cells],
        "lane_id": np.array([f"L{n}" for n in range(1, 7)])[cell * 6 // cells],
        "organoid_id": np.full(cells, "not_available"),
        "induction": np.where(cell % 100 < 90, "induced", "uninduced"),
        "n_counts": np.zeros(cells),  # replaced by the real sums below
    }
    if variant == "no_unit":
        del data["donor_id"]
    elif variant == "two_units":
        data["pool_id"] = np.array(["P1", "P2", "P3", "P4"])[cell // 150]
    elif variant == "unclear_label":
        data["target_gene"] = np.array([*TARGETS[:2], "CTRL_2"])[cell % 3]
    return data


def _expected_counts(obs: Dict[str, Any], rng: np.random.Generator) -> np.ndarray:
    """Cells x genes for the variant 'analysis'. Genes 0 and 1 are the two targets. The effects are invented."""
    cells = len(obs["cell_type"])
    gene = rng.gamma(0.8, 3.0, ANALYSIS_GENES) + 0.2
    gene[:60] = 4.0  # the targets and the genes with an effect are well measured
    mean = np.tile(gene, (cells, 1)) * rng.lognormal(0, 0.15, (cells, 1))
    mean[obs["cell_type"] == "neuron", 100:300] *= 3  # the two cell types can be told apart
    for donor in ("D1", "D2", "D3"):
        mean[obs["donor_id"] == donor] *= rng.lognormal(0, 0.05, ANALYSIS_GENES)
    for number, target in enumerate(TARGETS[:2]):
        mean[obs["target_gene"] == target, number] *= 0.2
    lost = obs["target_gene"] == "GENE_A"
    mean[np.ix_(lost & (obs["cell_type"] == "neuron"), range(2, 22))] *= 2.0
    mean[np.ix_(lost, range(22, 42))] *= 0.5
    return mean


def _encode(node: Any, kind: str, version: str = "0.2.0", **attributes: Any) -> Any:
    node.attrs.update({"encoding-type": kind, "encoding-version": version, **attributes})
    return node


def _strings(parent: Any, name: str, values: Iterable[str]) -> Any:
    return _encode(parent.create_dataset(name, data=list(values), dtype=h5py.string_dtype()), "string-array")


def _frame(file: Any, name: str, index: Iterable[str], data: Dict[str, Any]) -> None:
    group = _encode(file.create_group(name), "dataframe", _index="_index")
    group.attrs["column-order"] = np.array(list(data), dtype=h5py.string_dtype())
    _strings(group, "_index", index)
    for column, values in data.items():
        if np.asarray(values).dtype.kind == "f":
            _encode(group.create_dataset(column, data=values), "array")
            continue
        labels = sorted({value for value in values if value is not None})
        category = _encode(group.create_group(column), "categorical", ordered=False)
        _strings(category, "categories", labels)
        codes = np.array([-1 if value is None else labels.index(value) for value in values], dtype="int8")
        _encode(category.create_dataset("codes", data=codes), "array")


def write(path: Path, variant: str = "complete") -> Path:
    """Create the file. An existing file is never replaced."""
    rng, obs = np.random.default_rng(0), columns(variant)
    mean = _expected_counts(obs, rng) if variant == "analysis" else np.full((CELLS, GENES), 2.0)
    counts = rng.poisson(mean).astype("float32")
    cells, genes = counts.shape
    obs["n_counts"] = counts.sum(axis=1).astype("float64")
    with h5py.File(path, "x") as file:
        _encode(file, "anndata", "0.1.0")
        _frame(file, "obs", (f"cell_{n}" for n in range(cells)), obs)
        _frame(file, "var", [*TARGETS[:2], *(f"GENE_{n}" for n in range(genes - 2))], {})
        _encode(file.create_dataset("X", data=np.log1p(counts)), "array")
        layers = _encode(file.create_group("layers"), "dict", "0.1.0")
        _encode(layers.create_dataset("counts", data=counts), "array")
        _encode(file.create_group("obsm"), "dict", "0.1.0").create_dataset("X_pca", data=counts[:, :5])
    return path


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    target = Path(sys.argv[1])
    target.parent.mkdir(parents=True, exist_ok=True)
    print(f"Wrote {write(target, *sys.argv[2:])}")
