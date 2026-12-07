# Ristretto: the image for Umbrel (linux/amd64 and linux/arm64).
#
# Stage 1 fetches Espresso Systems' PQSB at a pinned commit and builds its two native tools: the solver (C++) and the
# consensus verifier (Rust, Bitcoin Core's libbitcoinconsensus). Stage 2 is the app: Python, no framework.

ARG PQSB_COMMIT=d021ad902931f606430276268941856df11f1415

FROM rust:1-bookworm AS build
ARG PQSB_COMMIT
RUN apt-get update && apt-get install -y --no-install-recommends g++ git ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /src
RUN git clone https://github.com/EspressoSystems/PQSB.git pqsb \
 && cd pqsb && git checkout --detach "$PQSB_COMMIT" \
 && test "$(git rev-parse HEAD)" = "$PQSB_COMMIT"
WORKDIR /src/pqsb/pqai-btc-everything/implementation-app
# every CPU build; the app picks the one this CPU can run when it starts (pqwallet.engine.pick_solver)
RUN g++ -O2 -std=gnu++17 -x c++ -DQSB_HOST_BUILD -pthread -o solver/search_cpu solver/search.cu \
 && case "$(uname -m)" in \
      x86_64) g++ -O2 -std=gnu++17 -x c++ -DQSB_HOST_BUILD -DQSB_X86_SHA -msha -msse4.1 -pthread -o solver/search_shani_cpu solver/search.cu ;; \
      aarch64) g++ -O2 -std=gnu++17 -x c++ -DQSB_HOST_BUILD -DQSB_ARM_SHA -march=armv8-a+crypto -pthread -o solver/search_armsha_cpu solver/search.cu ;; \
    esac
RUN cargo build --release --locked --manifest-path verifier/Cargo.toml
RUN mkdir -p /out/upstream/solver /out/upstream/verifier/target/release \
 && cp -r qsb2 /out/upstream/qsb2 && rm -rf /out/upstream/qsb2/__pycache__ \
 && cp solver/search_*cpu /out/upstream/solver/ \
 && cp verifier/target/release/qsb_verify /out/upstream/verifier/target/release/ \
 && echo "$PQSB_COMMIT" > /out/upstream/COMMIT

FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends libstdc++6 tini && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir "cryptography>=43,<47"
COPY --from=build /out/upstream /app/upstream
COPY app /app/app
ENV PQSB_UPSTREAM=/app/upstream \
    PQSB_DATA=/data \
    PQSB_PORT=3210 \
    PQSB_HOST=0.0.0.0 \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
RUN mkdir -p /data && chown 1000:1000 /data \
 && python3 -c "import sys; sys.path.insert(0, '/app/app'); import pqwallet.engine" \
 && /app/upstream/verifier/target/release/qsb_verify < /dev/null
USER 1000:1000
WORKDIR /app/app
EXPOSE 3210
HEALTHCHECK --interval=60s --timeout=5s CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:3210/api/status', timeout=4)"
# `--offline` after the image name makes it the offline signer
ENTRYPOINT ["tini", "--", "python3", "-m", "pqwallet.server"]
