# Runner image for the Click task factory (standardised judge environment).
#
#   docker compose build
#   docker compose run --rm factory python -m taskfactory --llm replay run
#
# Contains Python, git, the Docker CLI + compose plugin (Docker's official apt
# repository) and Harbor 0.25.x. Harbor starts task containers on the host Docker
# daemon through the mounted socket; docker-compose.yml mounts the checkout at the
# SAME absolute path inside the container so paths Harbor passes to the daemon are
# valid on the host.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONUTF8=1

RUN apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates curl gnupg \
 && install -m 0755 -d /etc/apt/keyrings \
 && curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc \
 && echo "deb [signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian $(. /etc/os-release && echo $VERSION_CODENAME) stable" \
      > /etc/apt/sources.list.d/docker.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends docker-ce-cli docker-compose-plugin \
 && rm -rf /var/lib/apt/lists/*

RUN pip install "harbor==0.25.*" "anthropic>=1.0" "pytest>=8"

RUN git config --global --add safe.directory '*'
