# A stand-in for a rented GPU pod: our own layer on Ubuntu, and engines that start the mock model server.
FROM ubuntu:24.04
RUN apt-get update -q && apt-get install -yq --no-install-recommends python3
COPY --from=super-local-test-layer / /
COPY mock_server.py /mock_server.py
COPY pod/engine /usr/local/bin/vllm
COPY pod/engine /app/llama-server
COPY pod/ollama /usr/local/bin/ollama
RUN chmod +x /usr/local/bin/* /app/llama-server
