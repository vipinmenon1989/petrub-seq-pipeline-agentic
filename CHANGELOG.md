# Changelog

The newest version is at the top. [docs/releasing.md](docs/releasing.md) explains the version numbers.

## 0.1.0b1 (not released)

The first version that others can test. It covers the whole way from a question to the list of results of an approved run.

**Verified on one SLURM cluster:** the container image was built and tested, and one small synthetic analysis was made twice in it, once by hand and once through this program after an approval in a terminal. Both runs gave the same tables.

**Not verified yet:** no conversation with an AI model that uses the tools was recorded. This is why the version is a beta. Larger data, GPUs and other clusters were not tried, and failures of a job were only simulated.

### What it can do

- Keep the record of a question: what was said, what was suggested, and what the researcher confirmed.
- Describe a `.h5ad` file without changing it, and propose the meaning of its columns.
- Check whether a design supports an analysis, and plan it or refuse it with a reason. Three analyses are known: effects inside each cell type, recurrence across independent samples, and composition of organoid pools.
- Translate a plan into the configuration of the scientific pipeline, which checks it.
- Prepare a run, submit it to SLURM after an approval in a terminal, follow it, and list its results.
- Offer these functions to AI clients through a local MCP server, and through skills for Codex and Claude Code.

### Compatibility

| Part | Version |
|---|---|
| Scientific pipeline | Commit `f276c2ad6b6132391b72dc208b053c4e28820a7f` of [perturbseq-pipeline](https://github.com/vipinmenon1989/perturbseq-pipeline) |
| Python | 3.10 to 3.14 for planning, 3.11 or later for the MCP server |
| Operating system | Linux. Planning may work elsewhere, but this was not tested |
| MCP Python SDK | 2.4 or later, below 3 |
| Cluster | SLURM with accounting (`sacct`), and Apptainer |

### Known limitations

- Input of a run is one `.h5ad` file with one perturbation for each cell. Cells cannot be selected by the pipeline.
- Runs are CPU only, because the image has no GPU packages. There are no job arrays, and a stopped calculation is not continued.
- For one researcher on one computer. There are no user accounts, no remote server and no permissions for groups.
- An approval protects against mistakes. It is no proof that a person gave it, see [the execution guide](docs/execution.md#approval).
- In the tested version of the pipeline, some links to figures in `report.md` are broken. `report.html` is complete.
- The tests of the scientific pipeline have one known difference in a reference file. It is not hidden, and not resolved here.
- Not for clinical use or for regulated data.
