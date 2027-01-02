# The container image

An analysis runs in an Apptainer image, so that it uses the same Python packages on every computer. This page explains how to build the image, test it and identify it.

> **State: built and tested on one cluster.** On 1 January 2027, the image was built in a job on a compute node with Apptainer 1.3.6. All 11 checks of this page passed there, and one small synthetic analysis ended normally in it, once started by hand and once [through this program](demonstration.md#our-result). **It is not scientifically validated,** and nobody has tried it on another cluster. No image is published, so you build your own. After this build, one line of the import test at the end of the definition was corrected. The corrected line works in the image, but no image was built from the corrected file yet.

| State of an image | Shown by |
|---|---|
| Proposed | The definition file |
| Built | `apptainer build` ends without an error |
| Tested | `check_container.py` reports only `PASSED`, and a small analysis ends normally |
| Scientifically validated | The complete tests and reference results of the pipeline agree in this image |

## What is in it

| Part | In the image? |
|---|---|
| Python 3.11.15 on Debian 12, as a fixed version of the official Python image | Yes |
| 60 Python packages, each with its version and checksum: [`requirements.lock`](../containers/requirements.lock) | Yes |
| The scientific pipeline | **No.** Each job gets the source of the approved commit as a read-only folder |
| This program, your data, your settings | No |
| GPU packages | No. The image is for CPUs |

The pipeline stays outside because it changes more often than its packages. One image can serve several commits, as long as their dependencies are the same. Both are recorded for each run: the commit of the pipeline and the checksum of the image.

The versions are those of an environment in which the pipeline has been used. They were not chosen because they are the newest.

## Before you build

You need Apptainer on Linux (x86-64), access to Docker Hub and PyPI, and space:

| | Size |
|---|---|
| Downloads: base image and packages | About 265 MB |
| Temporary folder during the build | About 3 GB |
| Finished image | 323 MB |

Building needs no administrator rights if the computer allows user namespaces. This is the default on most clusters with a current Apptainer. **Ask your institution where builds are allowed.** On many clusters the login node is not for this, so build in a job. Ours had 2 CPUs and 8 GB, and the build took two minutes. The compute node must reach Docker Hub and PyPI.

By default, Apptainer writes its cache to your home folder and temporary files to `/tmp`. On a login node, both are often too small. The best place is a large **local** disk of the compute node, because a network file system often cannot store all attributes of the files.

## Build

From the root of the repository, because the definition copies a file from `containers/`:

```text
export APPTAINER_CACHEDIR=/path/to/large/storage/apptainer-cache
export APPTAINER_TMPDIR=/path/to/large/storage/apptainer-tmp
mkdir -p "$APPTAINER_CACHEDIR" "$APPTAINER_TMPDIR" /path/to/images

env -i PATH="$PATH" HOME="$HOME" APPTAINER_CACHEDIR="$APPTAINER_CACHEDIR" APPTAINER_TMPDIR="$APPTAINER_TMPDIR" \
    apptainer build /path/to/images/perturbseq-pipeline.sif containers/perturbseq-pipeline.def
```

`env -i` keeps the variables of your shell out. Apptainer gives them to the last step of the build, the import of the packages. There, a variable such as `TMPDIR` can name a folder that does not exist inside the image.

The build installs only the packages of the lock file and compares each with its checksum. At the end it imports the main packages. If one step fails, there is no image.

Keep the image outside Git, in a folder that the compute nodes can read at the same path. You can delete the two temporary folders afterwards.

## Test it

Write your [execution settings](execution.md#settings) with the path of the image first. Then:

```text
.venv-mcp/bin/python scripts/check_container.py SETTINGS
```

The test starts the image with the same mounts and options as a real job. It needs about a minute and makes no analysis.

| Check | Shows |
|---|---|
| `container` | Apptainer can start the image on this computer |
| `python`, `packages` | Python and all packages have the versions of the lock file |
| `imports` | The main packages can be loaded |
| `pipeline`, `command_line` | The mounted source of the approved commit is used, and its command answers |
| `configuration` | The pipeline reads and accepts a configuration |
| `input_read_only`, `job_read_only` | A job cannot change your data or its own job files |
| `output` | The output, log and temporary folders can be written |
| `isolation` | Variables of your shell and other folders are not visible |

**This does not show that an analysis succeeds or that its results are right.** It also says nothing about the compute nodes, if you start it on a login node. The [demonstration](demonstration.md) is the next step.

## Which image was used

The test prints the checksum of the image, and every proposal of a run contains it. `submit` and the job compare it again. So a run uses exactly the image that you approved, or none.

```text
sha256sum /path/to/images/perturbseq-pipeline.sif
apptainer exec /path/to/images/perturbseq-pipeline.sif cat /opt/installed-packages.txt
```

Two builds of the same definition contain the same packages, but the files differ, because they contain times. **Therefore keep the image file itself for as long as you need to repeat its results.** The definition alone gives an equal environment, not the same file.

## A missing image stops the run

If the image is missing or was changed, the run stops. Nothing else is used instead, for example not a Conda environment, because other package versions can change a result without a message. To use another environment, you have to select it in your settings, and it becomes part of the proposal that you approve.

## Change the packages

Build a new image when the pipeline needs other packages, or when a package has a security problem that matters for you. A new commit of the pipeline alone does not need one.

1. Change [`requirements.txt`](../containers/requirements.txt), which lists the direct dependencies.
2. Write the lock file again, with Python 3.11 on Linux. This asks PyPI and installs nothing: `python3.11 scripts/lock_container.py`. All other packages keep their version. To renew one of them, or if `pip` finds no suitable versions, copy the lock file, delete the line of this package in the copy, and name the copy: `python3.11 scripts/lock_container.py COPY`
3. Build the image under a **new name**, and test it.
4. [Run the tests of the pipeline](#run-the-tests-of-the-pipeline) in it, and compare the results with those of the old image.

Step 4 decides. An image that starts can still give other numbers.

## Run the tests of the pipeline

The image has no test program, because a run does not need one. Put a copy of the source and `pytest` beside the image:

```text
mkdir -p /path/to/tests/source /path/to/tests/tmp
git -C workspace/perturbseq-pipeline archive HEAD | tar -x -C /path/to/tests/source
python -m pip install --target /path/to/tests/pytest pytest
```

The tests compute for about half an hour. Start them inside a job, for example with 4 CPUs, 32 GB and 90 minutes:

```text
apptainer exec --containall --no-home --cleanenv --pwd /source \
    --bind /path/to/tests/source:/source --bind /path/to/tests/pytest:/pytest:ro --bind /path/to/tests/tmp:/tmp \
    --env PYTHONPATH=/source/src:/pytest --env PYTHONNOUSERSITE=1 --env OMP_NUM_THREADS=4 --env SLURM_CPUS_PER_TASK=4 \
    --env MPLBACKEND=Agg --env MPLCONFIGDIR=/tmp --env NUMBA_CACHE_DIR=/tmp \
    /path/to/images/perturbseq-pipeline.sif python -m pytest -p no:cacheprovider tests
```

**One failure is known:** `test_golden_file_is_current` compares with a reference file from another environment. The reason of the difference is not known. Do not write this file again to hide it. Every other failure is new: find its reason before you use the image.

## Troubleshooting

| Problem | Solution |
|---|---|
| `no space left on device`, `disk quota exceeded` | Set both variables above to a larger storage |
| The build stops with a message about user namespaces, `fakeroot` or `subuid` | The computer does not allow builds without more rights. Build on another Linux computer and copy the file |
| Errors about attributes or owners of files while packages are unpacked | The temporary folder is on a network file system that cannot store them. Use a local disk |
| `THESE PACKAGES DO NOT MATCH THE HASHES` | A download was changed or damaged. Do not remove the checksums. Try again, and then look for a proxy that changes downloads |
| No access to PyPI or Docker Hub | Build on a computer with access and copy the file |
| `failed to mount`, or a very slow start on a compute node | The node cannot mount the image directly and unpacks it. Ask your institution about `squashfuse` |
| `packages: not as in requirements.lock` | The image was built from another lock file. Build it again |
| `isolation: a folder that was not mounted is visible` | Another program or an old version answers as `apptainer`. Check the path in your settings |

[Portability](portability.md#apptainer-and-docker) explains what changes if you need a Docker image.
