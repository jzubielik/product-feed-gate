# Single source of tool versions for commit hooks, `make ci` and CI.
# Linux x86_64 only: the binary checksums below are for that platform.
FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b AS tools

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

# hadolint ignore=DL3008
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl git \
    && rm -rf /var/lib/apt/lists/*

RUN curl -fsSL -o /tmp/gitleaks.tgz \
      https://github.com/gitleaks/gitleaks/releases/download/v8.30.1/gitleaks_8.30.1_linux_x64.tar.gz \
    && echo "551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb  /tmp/gitleaks.tgz" | sha256sum -c - \
    && tar -xzf /tmp/gitleaks.tgz -C /usr/local/bin gitleaks \
    && rm /tmp/gitleaks.tgz \
    && curl -fsSL -o /usr/local/bin/hadolint \
      https://github.com/hadolint/hadolint/releases/download/v2.15.1/hadolint-linux-x86_64 \
    && echo "c7187db94eeeeca956519a6af171adc31453941a1e777961f6e680f697c8c507  /usr/local/bin/hadolint" | sha256sum -c - \
    && chmod 0755 /usr/local/bin/hadolint

# Runs the JavaScript of n8n Code nodes in tests.
RUN curl -fsSL -o /tmp/node.tgz \
      https://nodejs.org/dist/v22.22.3/node-v22.22.3-linux-x64.tar.gz \
    && echo "c7a10d6816da8eaaa7534dd73c71c6e2b2c391dbbf845e364902d156615dd1b8  /tmp/node.tgz" | sha256sum -c - \
    && tar -xzf /tmp/node.tgz -C /usr/local/bin --strip-components=2 node-v22.22.3-linux-x64/bin/node \
    && rm /tmp/node.tgz

COPY .ci/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --require-hashes -r /tmp/requirements.txt

# Hook environments are baked in so hooks work offline and start fast.
# World-writable because hooks run as the host user, who needs pre-commit's lock.
ENV PRE_COMMIT_HOME=/opt/pre-commit
WORKDIR /tmp/hooks
COPY .pre-commit-config.yaml .
RUN git init -q \
    && pre-commit install-hooks \
    && chmod -R a+rwX /opt/pre-commit
WORKDIR /
RUN rm -rf /tmp/hooks

# The repo is copied, not mounted, because bind mounts fail on Docker-in-Docker runners.
FROM tools AS ci
WORKDIR /src
COPY . .
CMD [".ci/check.sh"]
