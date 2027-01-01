---
name: perturbseq-plan
description: Check a structured Perturb-seq request (biological question plus dataset summary, as JSON) and propose a preliminary analysis plan with the planning command of this repository. Use to plan a perturbation analysis, to evaluate an example request, or to explain why a design such as one donor on several lanes is supported or refused. Not for running analyses or opening dataset files.
license: Apache-2.0
compatibility: Needs Python 3.10 or later and this repository. No other package and no network access.
---

# Plan a Perturb-seq analysis

The instructions are shared with other assistants and stored once. Before any other step, read this file completely and follow it: [`.agents/skills/perturbseq-plan/SKILL.md`](../../../.agents/skills/perturbseq-plan/SKILL.md), relative to the repository root.

If you cannot read it, stop and say so. Do not continue from memory.

The planning command decides, and you explain its result. Never invent missing information, and never run an analysis.
