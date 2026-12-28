# `inference-image.yml`: what it does and why

## The 30-second answer

> "It is a CI/CD pipeline for the inference service. Every relevant change is built and smoke-tested. Changes on `main`, release tags and manual runs publish the image to GitHub Container Registry with signed provenance. A release tag also deploys that image to Modal, referenced by its digest."

```mermaid
flowchart LR
    T[Trigger] --> S[Stage context] --> B[Build] --> K[Smoke test]
    K --> P{Publish?}
    P -- yes --> G[Push to GHCR] --> A[Attest] --> D{Deploy?}
    D -- yes --> M[Modal] --> H[Health check]
```

| Event | Build and test | Publish | Deploy |
|---|---|---|---|
| PR into `main` or `dev` | yes | no | no |
| Push to `dev` | yes | no | no |
| Push to `main` | yes | yes | no |
| Tag `inference-v*` | yes | yes | yes |
| Manual run | yes | yes | only if ticked |

The "why" lines below are the engineering arguments for each choice. If your real reason was different, say yours.

## 1. Triggers

**Branches and PRs.** PRs catch breakage before merge. Pushes to `main` publish what was merged.

**Path filters.** The image only rebuilds when the service, `requirements.txt` or the workflow changes. The alternative (build on every commit) wastes minutes on unrelated edits. Path filters are **not evaluated for tag pushes**, so a release tag always runs [1].

**Release tags.** Deploying is a deliberate act with a version number. Deploying on every merge (continuous deployment) is also valid, but it needs stronger tests than one smoke test.

**`workflow_dispatch`.** workflow_dispatch allows you to manually trigger the GitHub Actions workflow from GitHub.. It defaults to `false`, so you can't deploy by accident.

## 2. Concurrency and variables

**`concurrency`.** One active run per branch or tag. A newer commit cancels the older run, because its result is already stale.

**`env`.** Registry, image name and nnU-Net version are defined once. Pinning `NNUNET_VERSION` matters because inference should use the version the model was trained with. The comment "replace with..." should go once you have confirmed `2.8.1`.

## 3. The `build` job

**Permissions.** `GITHUB_TOKEN` gets only what the job needs: read code, push packages, write attestations (a digital record of the image's origin and build process information - Prove how your Docker image was built.), and `id-token` to prove the workflow's identity when signing [3].

**`outputs`.** Jobs run on separate machines, so `deploy-modal` needs the image name and digest passed to it.

**Stage build context.** It copies `services/inference/` and the root `requirements.txt` into `build-ctx/`. Docker can't `COPY` files from outside its context. Alternative: use the repo root as context with a `.dockerignore`. Staging keeps the context small and explicit, at the cost that a local build needs the same two copy commands.

**Lowercase name.** Image names must be lowercase and your username has capitals. `${VAR,,}` is Bash for "lowercase this".

**Publish flag.** The rule is computed once and reused by later `if:` lines, so it can't drift between steps.

When to publish? 
- GITHUB_REF == refs/heads/main: Push is to main.
- GITHUB_REF == refs/tags/inference-v*: A matching inference release tag was pushed.
- GITHUB_EVENT_NAME == workflow_dispatch: Workflow was manually triggered.

> the `id` in each step:
> it is a unique nae for it, to refer to it from other steps
> GITHUB_OUTPUT: each step put it's output on it

**Buildx.** Docker's extended builder. It is needed here for the GitHub Actions layer cache (`type=gha`).

**GHCR login.** It uses the automatic `GITHUB_TOKEN`, which expires with the job. Alternatives are a personal access token (long-lived, you rotate it) or Docker Hub (another account and secret).

**Metadata (tags).**

| Tag | Purpose |
|---|---|
| `latest` | convenience pointer to the default branch |
| `sha-abc1234` | traces an image to its commit |
| `1.2.0` | human-readable release |
| `pr-12` | label for PR builds (never pushed) |

**First build (`load: true`).** Puts the image into the runner's Docker so you can run it before anything is published.

**Smoke test.** CI has no model weights. The test starts the container and expects HTTP 503 **and** the specific "missing `/model/dataset.json`" error. This shows that the server boots, listens, and fails for the one reason you expect. It retries 30 times with 2 s pauses.

- It proves: the image starts and its startup imports work.
- It does not prove: that the model loads or predicts. A wrong nnU-Net version or a missing custom trainer class can pass this test.
- Alternatives: real weights in CI (slow, needs storage credentials) or a tiny dummy model (the best next step).

**Build and push.** The second build reuses the cached layers. `mode=max` caches intermediate layers too. `push:` is true only when publishing.

**Attestation.** A signed statement: "this digest was built by this workflow, from this repo and commit" [3][4]. It shows origin, not that the image is safe [3]. Public repos can use it on all current plans; private repos need Enterprise Cloud [3]. Check it with:

```bash
gh attestation verify oci://ghcr.io/sarahabuirmeileh/medbridge-inference:latest \
  -R SarahAbuirmeileh/MedBridge
```

## 4. The `deploy-modal` job

**`needs: build`.** No deploy if build or smoke test fails.

**`if:`.** Release tag, or a manual run with the box ticked.

**`environment: production`.** A place for production secrets and variables, plus protection rules such as required reviewers [5]. The line alone blocks nothing until you configure rules in the repo settings.

**Modal tokens.** They authenticate the Modal CLI and come from secrets, never from the file.

**Deploy by digest.** `image@sha256:...` identifies exact content. A tag like `latest` can be moved later. This relies on `modal_app.py` reading `IMAGE_REF`, for example with `modal.Image.from_registry(...)` [6]. **Check this.** If it doesn't, Modal is building a different image from the one you tested. A private GHCR package also needs a registry secret in Modal [6].

**Why Modal?** On-demand compute without running your own servers. Alternatives: a GPU VM (full control, you pay while idle and patch it) or a managed cloud container service (more setup). Compare current GPU support and prices before quoting them.

**Health check.** If `MODAL_URL` is set, it calls `/health` with retries to ride out cold starts. A failure turns the run red. It does **not** roll back.

## 5. Weak spots (this is what impresses interviewers)

Say these before they do.

| # | Problem | Fix |
|---|---|---|
| 1 | The tested image and the pushed image come from two builds. Cache makes them very likely equal, not guaranteed. | Build once, push that image (below) |
| 2 | `type=match` also moves `latest` on release tags by default [2], so a tag on an old commit can overwrite it | Add `flavor: latest=false` |
| 3 | A manual run from **any** branch can publish and deploy | Restrict the `production` environment to `main` and `inference-v*` tags |
| 4 | A tag on an unmerged commit deploys it | Same restriction helps for branches; also check the commit is in `main` |
| 5 | `cancel-in-progress` can cancel a run in the middle of a deploy | Cancel only PR runs |
| 6 | Actions use movable tags (`@v6`) and `pip install modal` is unpinned | Pin actions to commit SHAs [7] and pin Modal's version |
| 7 | The signature is created but never checked | Run `gh attestation verify` before deploying |
| 8 | Smoke test depends on an exact error string | Return a structured "weights missing" status and test for that |

### Fix for 1: build once

In the first build step, add the registry tags and labels:

```yaml
          tags: |
            medbridge-inference:ci
            ${{ steps.meta.outputs.tags }}
          labels: ${{ steps.meta.outputs.labels }}
```

Then replace the "Build and push" step with:

```yaml
      - name: Push the tested image
        id: push
        if: steps.publish.outputs.enabled == 'true'
        env:
          IMAGE: ${{ steps.ref.outputs.image }}
        run: |
          docker push --all-tags "$IMAGE"
          ref=$(docker inspect --format '{{index .RepoDigests 0}}' medbridge-inference:ci)
          echo "digest=${ref#*@}" >> "$GITHUB_OUTPUT"
```

I have not run this. Try it on a branch first.

### Fix for 5

```yaml
concurrency:
  group: inference-${{ github.ref }}
  cancel-in-progress: ${{ github.event_name == 'pull_request' }}
```

## 6. Interview drill

**Why not build on the server at deploy time?** Build once, then promote the same artifact. What you tested is what runs.

**Tag or digest?** A tag is a movable name. A digest is a hash of the content.

**Why are the weights not in the image?** Code and model change at different speeds. Separate weights keep the image smaller and let you swap models without a rebuild. The cost: the image alone doesn't tell you which model is serving, so version the weights too.

**Why does a 503 count as success?** In CI the weights are absent on purpose. The test also matches the error text, so an unrelated crash fails.

**How do you roll back?** This file has no rollback step. A manual run on an older ref rebuilds it, which is not guaranteed to give the same image. Better: add an input that takes an existing digest and deploys it without building.

**Is this CI or CD?** Build and smoke test are CI. Publishing is continuous delivery. Deployment is triggered by a human (tag or button), so it is not continuous deployment.

**What would you add next?** Unit tests, a dummy-model inference test, an image vulnerability scan and automatic rollback.

**Is it ready for real patient data?** No claim like that follows from this file. It covers build and deployment, not access control, audit logging, privacy law or clinical validation.

## 7. What this explanation does not cover

I did not have your `Dockerfile`, `modal_app.py` or app code. Claims about them are marked or worded as expectations. Newer major versions of some actions exist, so check release notes before upgrading.

## References

1. GitHub, workflow syntax (path filters and tags): https://docs.github.com/en/enterprise-server@3.18/actions/reference/workflow-syntax-for-github-actions
2. docker/metadata-action README (`latest` behaviour): https://github.com/docker/metadata-action
3. GitHub, artifact attestations: https://docs.github.com/actions/security-guides/using-artifact-attestations-to-establish-provenance-for-builds
4. actions/attest README: https://github.com/actions/attest
5. GitHub, secure use (required reviewers): https://docs.github.com/en/actions/reference/security/secure-use
6. Modal, existing images and private registries: https://modal.com/docs/guide/existing-images
7. GitHub, secure use (SHA pinning): https://docs.github.com/en/actions/reference/security/secure-use

Points without a number (Buildx, Bash syntax, Docker context, concurrency) come from general knowledge that I did not re-check for this document.
