FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/home/user \
    PATH="/app/.venv/bin:$PATH"

# Hugging Face Spaces 以非 root 用户 (uid=1000) 运行容器
RUN useradd -m -u 1000 user

WORKDIR /app

# 安装 uv，按锁文件精确安装生产依赖
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev

# 复制应用代码与静态前端页面，并赋予非 root 用户写权限（用于 w6_notes.json 与 logs/）
COPY w3_api.py w3_pg.py w3_common.py w4_auth.py w6_react.py ./
COPY static ./static
RUN mkdir -p /app/logs && chown -R user:user /app

USER user

EXPOSE 7860

CMD ["sh", "-c", "uvicorn w3_api:app --host 0.0.0.0 --port ${PORT:-7860}"]
