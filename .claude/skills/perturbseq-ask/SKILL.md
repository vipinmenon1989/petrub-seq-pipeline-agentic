---
name: perturbseq-ask
description: Turn a biological question in ordinary language into a checked Perturb-seq analysis plan, in a conversation. Use when a researcher describes what they want to find out about a gene, perturbation, cell type, donor or organoid, changes an earlier decision, or wants to continue a study, and has no request file. Records what was said, suggested and confirmed, asks for what is missing, and uses the inspection, planning and preview commands. Not for running analyses or statistics.
license: Apache-2.0
compatibility: Needs Python 3.10 or later and this repository. A dataset file also needs the Python package h5py. No network access.
---

# From a question to a plan

The instructions are shared with other assistants and stored once. Before any other step, read this file completely and follow it: [`.agents/skills/perturbseq-ask/SKILL.md`](../../../.agents/skills/perturbseq-ask/SKILL.md), relative to the repository root.

If you cannot read it, stop and say so. Do not continue from memory.

You interpret the question, the command checks it, and only the researcher confirms it. Never invent a quote or an answer, and never run an analysis.
