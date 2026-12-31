"""What the scientific pipeline offers, as data.

Every entry describes an existing pipeline stage. The settings, defaults and
entry points are compared with the pipeline in ``tests/test_pipeline_contract.py``.
"""

from __future__ import annotations

from typing import Dict

from .schemas import Availability, PipelineCapability

CELL_TYPE = "cell_type_analysis"
REPLICATE = "replicate_pseudobulk"
COMPOSITION = "organoid_composition"

_QUESTION = ("objective", "perturbation", "comparison_population", "control_population")

CAPABILITIES: Dict[str, PipelineCapability] = {
    capability.id: capability
    for capability in (
        PipelineCapability(
            id=CELL_TYPE,
            purpose="Compare perturbed with control cells inside each annotated cell type.",
            availability=Availability.AVAILABLE,
            config_section="cell_type",
            entry_point="perturbseq_pipeline.cell_type.workflow:run_cell_type_stage",
            required_information=_QUESTION,
            required_columns=("perturbation", "cell_type"),
            supported_controls=("non_targeting", "other_cells"),
            supported_designs=("paired", "blocked"),
            evidence_level="cell level, exploratory",
            limitations=(
                "Cell-level tests treat cells as independent. They do not show that an effect recurs across samples.",
                "Cell types come from the supplied annotation; clusters are never used as cell types.",
            ),
            settings={"cell_type.enabled": True, "cell_type.annotation.column": "$cell_type"},
        ),
        PipelineCapability(
            id=REPLICATE,
            purpose="Test whether an expression response recurs across independent experimental units.",
            availability=Availability.RESTRICTED,
            config_section="replicate",
            entry_point="perturbseq_pipeline.cell_type.replicate_workflow:run_replicate_stage",
            required_information=(*_QUESTION, "cell_type_specific", "experimental_unit"),
            required_columns=("perturbation",),
            supported_controls=("non_targeting",),
            supported_designs=("paired",),
            evidence_level="replicate level, across the declared unit",
            limitations=(
                "Planned here only for designs in which units hold both perturbed and control cells.",
                "A result that is not significant can mean low power. It does not show that there is no effect.",
                "After a run, confirm in the pseudobulk sample table that the declared unit was used.",
            ),
            settings={"replicate.enabled": True, "replicate.unit_column": "$unit"},
            needs_raw_counts=True,
            min_units=3,
            needs_if_cell_type_specific=(CELL_TYPE,),
        ),
        PipelineCapability(
            id=COMPOSITION,
            purpose="Test whether a perturbation changes the proportions of cell types across organoid pools.",
            availability=Availability.RESTRICTED,
            config_section="organoid",
            entry_point="perturbseq_pipeline.organoid.workflow:run_organoid_stage",
            required_information=(*_QUESTION, "experimental_unit"),
            required_columns=("perturbation", "cell_type"),
            supported_controls=("non_targeting",),
            supported_designs=("paired",),
            evidence_level="pool level, across the declared organoid pools",
            limitations=(
                "Results describe pools. They do not show reproducibility across donors or single organoids.",
                "Proportions are relative: one cell type can increase only because another decreases. "
                "They do not show proliferation, death or differentiation.",
                "Pool-level p-values have not been verified for designs in which a cell type is absent from "
                "some pools.",
                "The stratified test treats cells as independent within a pool and is exploratory.",
            ),
            settings={"organoid.enabled": True, "organoid.design.pool_column": "$unit"},
            min_units=3,
            unit_roles=("organoid_pool",),
            needs=(CELL_TYPE,),
        ),
    )
}
