# Releasing

A release gives one tested state of the program a number that never changes its meaning. The [changelog](../CHANGELOG.md) says which versions were released: they have a date. The process below was rehearsed on one computer. It has not been used on GitHub yet.

## Version numbers

The number is in one place: `__version__` in `src/perturbseq_agent/__init__.py`. It follows [semantic versioning](https://semver.org), in the form that Python packages use.

| Change | Example | New number |
|---|---|---|
| Correction, nothing else changes | A wrong message | `0.1.1` |
| New function, or a changed interface while the first number is 0 | A new analysis, another pinned pipeline commit | `0.2.0` |
| Interfaces are stable and used by others | | `1.0.0` |
| Not complete or not tested enough, for testers | | `0.2.0b1`, then `0.2.0b2` |

An *interface* is what other people or files depend on: commands and their options, the request, study, settings and runtime files, the names, inputs and error codes of the MCP tools, and the pinned commit of the pipeline.

| Planned | When |
|---|---|
| `0.1.0b1` | Now. Everything is implemented. The image was built and tested, and one small run went through this program on a real cluster. No conversation with a model was recorded |
| `0.1.0` | After one recorded conversation with a model. The other condition, one run through this program on a real cluster, is fulfilled |
| `1.0.0` | After other people have used it, and the interfaces did not have to change |

## What a release contains

| File | Content |
|---|---|
| `perturbseq_agent-VERSION-py3-none-any.whl` | The installable program (wheel) |
| `perturbseq_agent-VERSION.tar.gz` | Its source (sdist) |
| `SHA256SUMS` | Checksums of both |
| Release notes | The section of this version in the [changelog](../CHANGELOG.md), and how to install it |

It never contains datasets, settings, study records, conversations, results or container images. The skills, examples and guides are in the repository at the tag.

## Make a release

Steps 5 to 7 publish something, so only the maintainer does them.

**1. Prepare** on a branch `release/VERSION`: set `__version__`, and give the section in `CHANGELOG.md` the date, for example `## 0.1.0b1 (2027-01-31)`. State what was not tested, and correct the status in the README if it changed.

**2. Rehearse** on your computer. This builds the package, compares all versions and writes the files:

```text
python scripts/check_quality.py
python scripts/check_quality.py --only package --dist dist
python scripts/prepare_release.py --dist dist --output release
```

Read the files, and do not upload them: the source archive contains the name of your account. The workflow builds its own.

**3. Merge** the branch through a pull request, when CI has passed.

**4. Rehearse on GitHub:** *Actions*, *Release*, *Run workflow*, branch `main`. No release is created. The files stay at the run for 14 days. In a public repository, everybody who is signed in to GitHub can download them there.

**5. Tag** the merged commit:

```text
git switch main
git pull
git tag --annotate v0.1.0b1 --message "Version 0.1.0b1"
git push origin v0.1.0b1
```

The workflow runs all checks again for this commit, and refuses a tag that is not in `main`, that has another number than the program, or that has no dated section in the changelog. It then creates a **draft**, which only maintainers can see.

**6. Read the draft.** Download the files, compare the checksums, and install them in a new environment as the notes say.

**7. Publish** the draft on GitHub. A version with `a`, `b` or `rc` is marked as a prerelease.

Never move or reuse a tag. If something is wrong, correct it in the next version, and say so in the notes of the old one.

## What the workflow may do

| | |
|---|---|
| Starts | By a tag `v…`, or by hand. Never by an ordinary push |
| Rights | Read only. One job, which runs only after the push of a tag, may write, because a draft needs it |
| Secrets | None. It uses the temporary token of GitHub |
| Publishes | Nothing. A person publishes the draft |

**The package is not on PyPI.** If this is wanted later, it needs an account of the maintainer, a free name, and [trusted publishing](https://docs.pypi.org/trusted-publishers/), which needs no stored password. That is a separate decision.

## After a release

- Problems are reported as issues. A correction gets its own branch and the next number.
- Security updates of packages in the image need a [new image](container.md#change-the-packages), not only a new release.
- If the pinned pipeline commit changes, say in the changelog what this means for results, and repeat the [demonstration](demonstration.md).
- Old versions stay available, so that an old result can be repeated.
