# Keep the interpreter and OS layers immutable; update this digest deliberately.
FROM python:3.15.3-slim-bookworm@sha256:d774b04182cb28e408cc2857045ca7de23fcd4e813e901ea7c7038c0f43c8017

WORKDIR /opt/archive
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOME=/state

COPY requirements.txt deploy/worker/requirements-worker.txt /tmp/worker-requirements/
RUN PYTHONHASHSEED=0 python -m pip install --no-cache-dir --no-compile --only-binary=:all: --no-deps \
      -r /tmp/worker-requirements/requirements.txt -r /tmp/worker-requirements/requirements-worker.txt \
    && python -m pip check \
    && mkdir -m 0700 /state \
    && chown 10001:10001 /state

COPY tools/ /opt/archive/tools/

USER 10001:10001
ENTRYPOINT ["python", "-u", "/opt/archive/tools/imports/job-worker.py"]
CMD ["--continuous", "--database", "/state/import-jobs.sqlite", "--archive", "/state/backups"]
