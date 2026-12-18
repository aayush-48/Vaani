FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg espeak-ng && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements*.txt ./
ARG WITH_LOCAL_MODELS=0
ARG WITH_AWS=0
RUN pip install --no-cache-dir -r requirements.txt \
 && if [ "$WITH_LOCAL_MODELS" = "1" ]; then pip install --no-cache-dir -r requirements-local-models.txt; fi \
 && if [ "$WITH_AWS" = "1" ]; then pip install --no-cache-dir -r requirements-aws.txt; fi
COPY . .
RUN python -m scripts.load_bank && python -m scripts.build_kb
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
