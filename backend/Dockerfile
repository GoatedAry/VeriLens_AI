FROM python:3.12.16-slim

ARG TORCH_VARIANT=cpu

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 \
    libglib2.0-0 \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.lock requirements-cpu.txt ./
RUN if [ "$TORCH_VARIANT" = "cpu" ]; then \
      grep -vE '^(torch|torchvision|triton|cuda-[a-z0-9-]+|nvidia-[a-z0-9-]+)==' requirements.lock > /tmp/requirements-no-cuda.lock && \
      pip install --no-cache-dir -r requirements-cpu.txt -r /tmp/requirements-no-cuda.lock && \
      rm -f /tmp/requirements-no-cuda.lock; \
    elif [ "$TORCH_VARIANT" = "cuda" ]; then \
      pip install --no-cache-dir -r requirements.lock; \
    else \
      echo "Unsupported TORCH_VARIANT: $TORCH_VARIANT (expected cpu or cuda)" >&2 && exit 1; \
    fi

COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app
COPY mcp_servers ./mcp_servers

RUN useradd --create-home --shell /bin/bash verilens && \
    mkdir -p /data/storage /data/chroma /data/hf_cache /data/easyocr && \
    chown -R verilens:verilens /app /data

USER verilens

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
