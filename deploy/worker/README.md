# Reproducible import worker container

The image packages the existing continuous SQLite-backed import worker, not a
new ingestion implementation. The supported build target is Linux AMD64 with
Python 3.12. The base image is pinned by OCI index digest; the complete runtime
dependency version set is committed in `requirements-worker.txt`, a pip
requirements file that Dependabot can update. Installation is wheel-only,
without dependency resolution or bytecode compilation. The build also checks
dependency consistency, including agreement with the repository's direct
requirements.

The repository's Dependency and supply-chain security workflow audits the
base, optional PostgreSQL, connection-pool, and worker requirements with a
pinned `pip-audit` release on pull requests, pushes to `main`, and weekly.
Pull requests fail on any known Python dependency vulnerability or dependency
resolution error. A scheduled OpenSSF Scorecard run publishes a supply-chain
assessment and retains its SARIF report as a workflow artifact. Dependabot
checks Python requirements, the worker Docker base image, and GitHub Actions
weekly. GitHub's native Dependency Review action is currently unavailable
because this repository's dependency graph is disabled; the blocking
`pip-audit` job scans the declared Python requirements directly.

From a clean, reviewed checkout, use Docker with Buildx and BuildKit 0.13 or
later. From the repository root:

```sh
docker buildx create --driver docker-container --name archive-worker --use
docker buildx inspect --bootstrap
docker buildx build --platform linux/amd64 --pull --no-cache \
  --build-arg SOURCE_DATE_EPOCH=0 --provenance=false --sbom=false \
  --output type=oci,dest=worker.tar,rewrite-timestamp=true \
  -f deploy/worker/Dockerfile .
tar -xOf worker.tar index.json
```

Compare the platform image manifest digest recorded in the OCI index for
independent builds of the same source revision using the same builder version.
The archive tar wrapper is not the comparison unit. This checks repeatability
of the image manifest, config, and layers, not the provenance or safety of
upstream packages. PyPI wheels are pinned by version, not by individual file
hash; an unavailable wheel fails the build rather than compiling a new one.
Refresh the base digest and full lock deliberately when updating dependencies,
then rerun the independent builds and smoke tests.

For a local smoke test, load an equivalent image into Docker:

```sh
docker buildx build --platform linux/amd64 --load \
  --build-arg SOURCE_DATE_EPOCH=0 --provenance=false --sbom=false \
  -t testnet-archive-worker:local -f deploy/worker/Dockerfile .
docker run --rm --network none --read-only \
  --tmpfs /state:rw,uid=10001,gid=10001,mode=0700 \
  --tmpfs /tmp testnet-archive-worker:local \
  --database /state/import-jobs.sqlite --archive /state/backups
```

An empty queue should report `null` and exit successfully. By default the
image starts the continuous worker as UID/GID 10001. Production operation needs
a persistent writable directory mounted at `/state`, owned by that identity,
with the existing queue and archive paths coordinated with other services.
Do not store credentials, databases, or collected archives in the build
context. The Dockerfile-specific ignore file excludes non-Python source and
all non-required files from the context. Keep credentials in the runtime
environment or the SDK's configured credential provider, not image layers.

This build does not deploy or configure the production worker.
