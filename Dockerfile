FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg espeak-ng && rm -rf /var/lib/apt/lists/*
WORKDIR /app
ENV PYTHONUNBUFFERED=1 HF_HOME=/app/.hf
COPY requirements*.txt ./
ARG WITH_LOCAL_MODELS=0
ARG WITH_AWS=0
# WITH_KOKORO=1: server-side Kokoro voice only (CPU torch, no local Whisper) - used for Cloud Run
ARG WITH_KOKORO=0
# torch pinned: 2.16 removed torch.jit.script, which spacy-curated-transformers (pulled in by misaki) still uses
RUN pip install --no-cache-dir -r requirements.txt \
 && if [ "$WITH_KOKORO" = "1" ]; then pip install --no-cache-dir "torch==2.14.1" --index-url https://download.pytorch.org/whl/cpu \
      && pip install --no-cache-dir "kokoro==0.9.4" "misaki==0.9.4" "transformers==5.20.2" "soundfile>=0.12"; fi \
 && if [ "$WITH_LOCAL_MODELS" = "1" ]; then pip install --no-cache-dir -r requirements-local-models.txt; fi \
 && if [ "$WITH_AWS" = "1" ]; then pip install --no-cache-dir -r requirements-aws.txt; fi
COPY . .
RUN python -m scripts.load_bank && python -m scripts.build_kb
RUN if [ "$WITH_KOKORO" = "1" ] || [ "$WITH_LOCAL_MODELS" = "1" ]; then python -m scripts.warm_kokoro; fi
EXPOSE 8000
# Cloud Run / Render pass the port in $PORT
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --ws-ping-interval 20"]
