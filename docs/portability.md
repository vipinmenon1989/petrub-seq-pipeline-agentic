# Portability

What would change if you move a part of this project to another place? **Everything here is an explanation, not a tested setup.** Only the move to another SLURM cluster should need no new code, and it was not tried either. The project runs its checks on GitHub, is made for SLURM with Apptainer, and has a local MCP server. There is no second version for GitLab, AWS or Docker.

| Part | Depends on | To move it |
|---|---|---|
| Planning, inspection, study records | Python | Nothing |
| MCP server | Python, and a client on the same computer | Nothing; each client has its own [configuration file](mcp-server.md) |
| Runs | SLURM, Apptainer, shared folders | Another cluster: [settings only](#another-slurm-cluster). Another system: [new code](#slurm-and-batch-services-of-a-cloud) |
| Checks (CI) | One Python script | [A short file](#github-actions-and-gitlab-cicd) for the other service |

## Another SLURM cluster

Nothing in the code names an institution. You write another [settings file](execution.md#settings), copy or build the [image](container.md), and run `check_container.py` and the [demonstration](demonstration.md) there. Differences that matter:

- whether unprivileged users may start and build containers;
- whether `sacct` works, because the state of finished jobs comes from it;
- which folders the compute nodes see, and whether locks (`flock`) work in the folder `runs` where you type the commands;
- whether the login node may reach the provider of your assistant.

## GitHub Actions and GitLab CI/CD

All checks are in `scripts/check_quality.py`. The service only installs Python and starts it. So little depends on GitHub:

| Idea | GitHub Actions, used here | GitLab CI/CD |
|---|---|---|
| File | `.github/workflows/*.yml` | `.gitlab-ci.yml` |
| Proposal for a change | Pull request | Merge request |
| When it runs | `on: push, pull_request` | `workflow: rules`, with `$CI_PIPELINE_SOURCE` |
| Computer | `runs-on: ubuntu-24.04` | A runner, with an `image` |
| Prepared steps | `uses: actions/…@commit` | Commands in `script`, or CI/CD components |
| Order | `needs` | `stages`, `needs` |
| Files between jobs and for download | `upload-artifact`, `retention-days` | `artifacts: paths`, `expire_in` |
| Rights of the job | `permissions`, `GITHUB_TOKEN` | `CI_JOB_TOKEN` and its settings |
| Draft of a release | `gh release create --draft` | The keyword `release`; a manual job can keep the decision with a person |
| Protection of `main` | Branch protection, required checks | Protected branches, "pipelines must succeed" |
| Runner in your institution | Self-hosted runner | GitLab Runner |

The same checks could start like this. *An example, not tested and not part of this repository:*

```yaml
# .gitlab-ci.yml
variables:
  GIT_DEPTH: "0" # the check of new commits compares them with main
workflow:
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH
standalone:
  image: python:3.11
  script:
    - git fetch origin main
    - python -m pip install --upgrade pip
    - python -m pip install --group dev
    - python scripts/check_quality.py --mode standalone --dist dist
  artifacts:
    paths: [dist/]
    expire_in: 2 weeks
```

A runner inside an institution sees its network. Never let it run changes of strangers, and never give CI the right to submit jobs to the cluster.

## SLURM and batch services of a cloud

| Idea | SLURM, used here | AWS Batch, as an example |
|---|---|---|
| Where a job waits | Partition | Job queue with a compute environment |
| Description of a job | Script with `#SBATCH` lines | Job definition |
| Submit, ask, cancel | `sbatch`, `squeue` and `sacct`, `scancel` | `submit-job`, `describe-jobs`, `terminate-job` |
| CPUs, memory, time | `--cpus-per-task`, `--mem`, `--time` | `resourceRequirements`, `timeout` |
| Software | Apptainer image, one file | OCI image in a registry (Amazon ECR) |
| Data | Shared folders | Objects in Amazon S3, copied to the job and back; or a network file system |
| Messages | `slurm.out` in the folder of the run | CloudWatch Logs |
| Who may do what | Your user and account | IAM roles |
| Price | Usually a share of the cluster | Each job costs money |

What this means for the code: a module beside `slurm.py` with the [same four functions and the same form of reports](extending-the-workflow.md#another-execution-system-concept), another job script, and another way to identify files, because a path is not enough in an object store. The proposal should then also name the highest cost, because the researcher approves that too.

**If you only need more computers, a SLURM cluster in the cloud is the shorter way.** AWS offers one as a managed service ([Parallel Computing Service](https://aws.amazon.com/blogs/hpc/thoughts-on-the-differences-between-aws-parallel-computing-service-and-aws-parallelcluster/)) and as a tool that you operate yourself ([ParallelCluster](https://docs.aws.amazon.com/parallelcluster/latest/ug/what-is-aws-parallelcluster.html)). With Apptainer and a shared folder there, the present code could be used. This was not tried. Whether your data may leave the institution is the first question, before any technical one.

## Apptainer and Docker

| | Apptainer (SIF) | Docker and other OCI tools |
|---|---|---|
| Image | One file, which is easy to copy, keep and check | Layers in a registry, named by a digest |
| Runs as | Your own user, without a service in the background | Often through a service with administrator rights |
| Typical place | Shared clusters | Cloud services, CI, single servers |

Most clusters do not allow Docker for users. This project therefore never needs it. If a cloud service needs an OCI image, write a small Dockerfile with the same Python image (the digest in `perturbseq-pipeline.def`) and the same `requirements.lock`. Then both contain the same packages. Test it like a new image, because it is one. Apptainer can read OCI images, for example with `apptainer build image.sif docker://…`.

## Local and remote MCP servers

A model in a data centre never contacts your computer. Your client asks the model, the model answers "call this tool", and the client calls the local server and sends the result back. The client always starts the connection, so the server needs no open port:

```mermaid
flowchart LR
    subgraph computer["Your computer or login node"]
        R[You] <--> H[Client:<br>Claude Code, Codex,<br>Antigravity]
        H <-->|standard input<br>and output| S[MCP server]
        S --> D[(Approved folders)]
    end
    H -->|HTTPS, outbound only| M[Provider of<br>the model]
```

With a remote server, several people could use one installation. Then it needs everything that the operating system does for a local one. *A concept, which does not exist here:*

```mermaid
flowchart LR
    H[Client of a<br>researcher] -->|HTTPS| G
    subgraph institution["Network of the institution"]
        G[Gateway:<br>certificate, login,<br>limits, records] --> S[MCP server<br>Streamable HTTP]
        S --> A{What may<br>this person do?}
        A --> D[(Folders of<br>this person)]
        A --> C[Cluster, under the<br>account of this person]
    end
    H -->|HTTPS| M[Provider of<br>the model]
```

| | Local, standard input and output | Remote, HTTPS |
|---|---|---|
| Suits | One researcher, one computer, data that stay where they are | Several people or computers, one maintained installation |
| Who may use it | Whoever may start a program under your account | Needs a login (authentication) and rules for each person (authorization) |
| Network | No port | An open port behind a gateway, a certificate, updates, monitoring |
| Files | Permissions of your user | Must be separated for each person |
| Runs | Under your account | Must be submitted under the account of the right person |
| Data sent to the provider | The same | The same. **A remote server does not change this** |

Changing the transport is a small step. The users, rights, records and the operation are the real work, and the institution has to agree first. **Do not make the local server reachable with a tunnel or an open port.** It trusts everybody who can talk to it.
