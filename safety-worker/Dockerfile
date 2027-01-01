# The safety worker (internal #534 step 4d, the internal design notes 7.3):
# transcribes a flagged video's sound with whisper.cpp small.en and reads
# its words with the app's word list and the box's abuse model; and judges
# the conversations the phones' filters let through with IBM Granite
# Guardian on llama.cpp (internal #535 step 7, design note 11.5). Built from the
# repository root (docker-compose.yml). whisper.cpp and llama.cpp are built
# from pinned commits, and each model is checked against its SHA-256 (the
# whisper pins are safety-worker/bench's, measured on the box in 12.3): the
# build fails if any differs. It runs with no network at all.
FROM debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e AS build

ARG WHISPER_TAG=v1.9.5
ARG WHISPER_COMMIT=d1be6fde11ac6e0407606b4e42fe72d34add8037
ARG MODEL_URL=https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small.en-q8_0.bin
ARG MODEL_SHA256=67a179f608ea6114bd3fdb9060e762b588a3fb3bd00c4387971be4d177958067
ARG LLAMA_TAG=v1.1.1
ARG LLAMA_COMMIT=1579b02545274244eb159d204218d8dfab37baf0
# IBM's own 4-bit build of the model (Apache-2.0), at a pinned revision.
ARG GUARDIAN_URL=https://huggingface.co/ibm-granite/granite-guardian-3.3-8b-GGUF/resolve/8c87479a2dc329e4e362a6e5dda7e7de3e0372b2/granite-guardian-3.3-8b-Q4_K_M.gguf
ARG GUARDIAN_SHA256=b4fa861b5163373413d9659c22e344e6206baad824ead17226b2058e54d14587

# Plain HTTP here: this image has no CA certificates until this installs
# them, and apt checks every package's signature either way. Only the
# build stage; the image that runs uses HTTPS.
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential cmake git ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*

# Portable x86-64 with AVX2 (the N100 has it, and no AVX-512), so an image
# built on another machine runs on the box.
ENV GGML_PORTABLE="-DGGML_NATIVE=OFF -DGGML_AVX=ON -DGGML_AVX2=ON -DGGML_FMA=ON -DGGML_F16C=ON -DBUILD_SHARED_LIBS=OFF"

WORKDIR /src

RUN git clone --depth 1 --branch "$WHISPER_TAG" https://github.com/ggml-org/whisper.cpp.git whisper \
    && test "$(git -C whisper rev-parse HEAD)" = "$WHISPER_COMMIT" \
    && cmake -S whisper -B whisper/build $GGML_PORTABLE -DCMAKE_BUILD_TYPE=Release -DWHISPER_BUILD_TESTS=OFF \
    && cmake --build whisper/build --config Release -j "$(nproc)" --target whisper-cli

RUN curl -fsSL --proto '=https' -o /src/model.bin "$MODEL_URL" \
    && echo "$MODEL_SHA256  /src/model.bin" | sha256sum -c -

RUN git clone --depth 1 --branch "$LLAMA_TAG" https://github.com/ggml-org/llama.cpp.git llama \
    && test "$(git -C llama rev-parse HEAD)" = "$LLAMA_COMMIT" \
    && cmake -S llama -B llama/build $GGML_PORTABLE -DCMAKE_BUILD_TYPE=Release -DLLAMA_CURL=OFF \
        -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF \
    && cmake --build llama/build --config Release -j "$(nproc)" --target llama-server

RUN curl -fsSL --proto '=https' -o /src/guardian.gguf "$GUARDIAN_URL" \
    && echo "$GUARDIAN_SHA256  /src/guardian.gguf" | sha256sum -c -

FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64

# ffmpeg for the sound; libgomp for whisper.cpp's threads. util-linux
# (essential) gives `ionice`.
RUN sed -i 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list.d/debian.sources \
    && apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY safety-worker/requirements.txt /opt/worker/requirements.txt
RUN pip install --no-cache-dir --require-hashes -r /opt/worker/requirements.txt

COPY --from=build /src/whisper/build/bin/whisper-cli /usr/local/bin/whisper-cli
COPY --from=build /src/model.bin /opt/worker/ggml-small.en-q8_0.bin
COPY --from=build /src/llama/build/bin/llama-server /usr/local/bin/llama-server
COPY --from=build /src/guardian.gguf /opt/worker/granite-guardian-3.3-8b-Q4_K_M.gguf
# The app's own word list, so the box judges a video's words as the phone judges a picture's.
COPY android/app/src/main/assets/safety/words.txt /opt/worker/words.txt
COPY safety-worker/safety_worker /opt/worker/safety_worker

# The dashboard's user (Debian's `proxy`, uid 13): the vault's files are its
# own and owner-only, and the job folder is shared with it.
USER proxy
WORKDIR /opt/worker
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

CMD ["python3", "-m", "safety_worker.main"]
