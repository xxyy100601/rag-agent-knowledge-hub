FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# 安装 uv，按锁文件精确安装生产依赖
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev

# 复制应用代码与静态前端页面
COPY w3_api.py w3_pg.py w3_common.py w4_auth.py w6_react.py ./
COPY static ./static

EXPOSE 8000

CMD ["sh", "-c", "uvicorn w3_api:app --host 0.0.0.0 --port ${PORT:-8000}"]
