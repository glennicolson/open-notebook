# Image for the Open Notebook code-run sandbox (data analysis).
# Runs AI-written Python. The runtime restrictions (no network, read-only root,
# no capabilities, limits, no mounts) are applied by `docker run`, see
# open_notebook/sandbox/service.py. Rebuild from Settings after editing: the
# tag is a hash of this file and requirements.txt.
FROM python:3.12-slim

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1

COPY requirements.txt /tmp/requirements.txt

RUN groupadd --gid 10001 sandbox \
    && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /tmp \
       --shell /usr/sbin/nologin sandbox \
    && pip install --no-cache-dir --only-binary=:all: -r /tmp/requirements.txt \
    && rm /tmp/requirements.txt

USER 10001:10001
WORKDIR /work
CMD ["python"]
