# The one layer we add on top of each engine's image: Ubuntu's SSH server packages, installed when a machine starts,
# and the router with a Python of its own. No keys, no models and no private data. SSH host keys are made fresh on
# each machine, at install.
FROM ubuntu:24.04 AS build
COPY --from=astral/uv:0.11.32 /uv /usr/local/bin/uv
RUN apt-get update -q \
 && mkdir -p /layer/opt/ssh/partial \
 && apt-get install -yq --no-install-recommends --download-only -o Dir::Cache::archives=/layer/opt/ssh openssh-server \
 && rm -rf /layer/opt/ssh/partial /layer/opt/ssh/lock \
 && apt-get install -yq --no-install-recommends ca-certificates
COPY router/pyproject.toml router/uv.lock /opt/router/
# The secret is only for building behind a company proxy that has a certificate of its own.
RUN --mount=type=secret,id=ca \
 if [ -s /run/secrets/ca ]; then export SSL_CERT_FILE=/run/secrets/ca; fi; \
 export UV_PYTHON_INSTALL_DIR=/opt/router/python UV_PROJECT_ENVIRONMENT=/opt/router/venv; \
 uv sync --project /opt/router --locked --managed-python --compile-bytecode --no-cache --quiet \
 && mv /opt/router /layer/opt/ && chmod -R a+rX /layer
FROM scratch
COPY --from=build /layer /
