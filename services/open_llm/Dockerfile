# Self-Contained Warsaw Open-Weight LLM Service (Ollama + Google Gemma 3 4B)
# Runs 100% on GCP Free Trial CPU credits (Cloud Run 4 vCPU / 8 GiB, scale-to-zero = $0 idle).
# Weights are baked into the image so Cloud Run cold starts are fast with zero runtime egress.

FROM ollama/ollama:latest

ENV OLLAMA_HOST=0.0.0.0:8080 \
    OLLAMA_MODELS=/models \
    OLLAMA_KEEP_ALIVE=-1 \
    OLLAMA_NUM_PARALLEL=2

RUN mkdir -p /models && \
    ollama serve >/tmp/ollama.log 2>&1 & \
    SERVER_PID=$! && \
    sleep 5 && \
    ollama pull gemma3:4b && \
    kill $SERVER_PID || true

EXPOSE 8080

ENTRYPOINT ["ollama", "serve"]
