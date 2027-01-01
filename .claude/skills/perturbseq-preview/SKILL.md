---
name: perturbseq-preview
description: Translate a Perturb-seq request and a runtime JSON file (input files, output folder, resources) into a configuration preview for the scientific pipeline, and report conflicts, missing information and default modules. Use when a plan exists and the user wants to see or check the pipeline configuration. Not for running the pipeline, submitting jobs or checking data files.
license: Apache-2.0
compatibility: Needs Python 3.10 or later and this repository. Validation by the pipeline also needs the separate pipeline clone and its Python environment.
---

# Preview a pipeline configuration

The instructions are shared with other assistants and stored once. Before any other step, read this file completely and follow it: [`.agents/skills/perturbseq-preview/SKILL.md`](../../../.agents/skills/perturbseq-preview/SKILL.md), relative to the repository root.

If you cannot read it, stop and say so. Do not continue from memory.

A preview never authorizes a run. Never start the pipeline.
