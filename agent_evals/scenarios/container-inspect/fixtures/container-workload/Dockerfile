FROM docker.io/library/nginx:1.27.5 AS multiarch-base

RUN python3 -m pip install --no-cache-dir intel-openmp onednn-cpu-iomp

FROM docker.io/library/nginx@sha256:fafd5f55296511cd0f1c991efa0cb85f323449bf643f3b6d760c6542f020d6e5 AS amd64-only

COPY --from=multiarch-base /usr/share/nginx/html /usr/share/nginx/html
