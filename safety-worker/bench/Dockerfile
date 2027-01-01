# The safety worker's benchmark (internal #534, the internal design notes
# section 12.3): whisper.cpp for video transcripts and llama.cpp's bench
# for the box's text model, built from pinned commits. Models and the
# test audio are fetched at run time into a volume, each checked against
# its SHA-256 (manifest.txt).
FROM debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e AS build

ARG WHISPER_TAG=v1.9.5
ARG WHISPER_COMMIT=d1be6fde11ac6e0407606b4e42fe72d34add8037
ARG LLAMA_TAG=b12193
ARG LLAMA_COMMIT=a2654ec43148b8ae827d956276ce2c1eacfd3853

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential cmake git ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Portable x86-64 with AVX2 (the N100 has it, and no AVX-512), so an image
# built on another machine runs on the box.
ENV GGML_PORTABLE="-DGGML_NATIVE=OFF -DGGML_AVX=ON -DGGML_AVX2=ON -DGGML_FMA=ON -DGGML_F16C=ON -DBUILD_SHARED_LIBS=OFF"

WORKDIR /src

RUN git clone --depth 1 --branch "$WHISPER_TAG" https://github.com/ggml-org/whisper.cpp.git whisper \
    && test "$(git -C whisper rev-parse HEAD)" = "$WHISPER_COMMIT" \
    && cmake -S whisper -B whisper/build $GGML_PORTABLE -DCMAKE_BUILD_TYPE=Release -DWHISPER_BUILD_TESTS=OFF \
    && cmake --build whisper/build --config Release -j "$(nproc)" --target whisper-cli

RUN git clone --depth 1 --branch "$LLAMA_TAG" https://github.com/ggml-org/llama.cpp.git llama \
    && test "$(git -C llama rev-parse HEAD)" = "$LLAMA_COMMIT" \
    && cmake -S llama -B llama/build $GGML_PORTABLE -DCMAKE_BUILD_TYPE=Release \
        -DLLAMA_OPENSSL=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_BUILD_SERVER=OFF \
    && cmake --build llama/build --config Release -j "$(nproc)" --target llama-bench

FROM debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 ffmpeg libgomp1 time ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY --from=build /src/whisper/build/bin/whisper-cli /usr/local/bin/whisper-cli
COPY --from=build /src/llama/build/bin/llama-bench /usr/local/bin/llama-bench
COPY --from=build /src/whisper/samples/jfk.wav /opt/bench/jfk.wav
COPY manifest.txt fetch.py bench.py /opt/bench/

# Runs unprivileged; the volume starts out owned by this user.
RUN useradd --uid 10001 --create-home bench \
    && mkdir -p /data \
    && chown bench /data

USER bench

VOLUME /data

ENTRYPOINT ["python3"]
