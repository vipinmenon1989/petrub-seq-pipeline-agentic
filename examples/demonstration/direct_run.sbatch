#!/bin/bash
# The pipeline in the image, WITHOUT the agent: Route A in docs/demonstration.md. Written by hand, for the comparison.
# Copy it to a private place, adapt the paths, and add the partition and account of your institution. Read it, and
# submit it yourself with 'sbatch direct_run.sbatch'.
#SBATCH --job-name=perturbseq-direct
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=2
#SBATCH --mem=8G
#SBATCH --time=00:30:00
#SBATCH --no-requeue
#SBATCH --export=NONE
#SBATCH --output=%x-%j.out
##SBATCH --partition=your_partition
##SBATCH --account=your_account
set -eu

APPTAINER=/path/to/bin/apptainer
IMAGE=/path/to/images/perturbseq-pipeline.sif
REPOSITORY=/path/to/petrub-seq-pipeline-agentic
DATASET=/path/to/datasets/demo_analysis.h5ad
OUTPUT=/path/to/results/direct # a new folder

SOURCE=$REPOSITORY/workspace/perturbseq-pipeline
test "$(git -C "$SOURCE" rev-parse HEAD)" = f276c2ad6b6132391b72dc208b053c4e28820a7f
test -z "$(git -C "$SOURCE" status --porcelain -- src)"
mkdir "$OUTPUT" "$OUTPUT.tmp"

# The same isolation, threads and folders for temporary files as in a run with the agent.
"$APPTAINER" exec --containall --no-home --cleanenv \
    --bind "$DATASET:/data/demo_analysis.h5ad:ro" \
    --bind "$SOURCE/src:/pipeline:ro" \
    --bind "$REPOSITORY/examples/demonstration/direct_config.yaml:/config.yaml:ro" \
    --bind "$OUTPUT:/output:rw" \
    --bind "$OUTPUT.tmp:/tmp:rw" \
    --pwd /output \
    --env PYTHONPATH=/pipeline --env PYTHONNOUSERSITE=1 --env PYTHONDONTWRITEBYTECODE=1 \
    --env OMP_NUM_THREADS=2 --env OPENBLAS_NUM_THREADS=2 --env SLURM_CPUS_PER_TASK=2 \
    --env MPLBACKEND=Agg --env LC_ALL=C.UTF-8 \
    --env MPLCONFIGDIR=/tmp --env NUMBA_CACHE_DIR=/tmp --env XDG_CACHE_HOME=/tmp \
    "$IMAGE" python -m perturbseq_pipeline.cli run --config /config.yaml --outdir /output
