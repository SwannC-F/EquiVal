# One image: the web app is built with Node, then served by the Python API.

FROM node:24-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    EQUIVAL_WEB_DIR=/app/web/dist
WORKDIR /app
COPY pyproject.toml README.md ./
COPY equival/ equival/
RUN pip install .
COPY --from=web /web/dist web/dist
RUN useradd --create-home equival && chown -R equival /app
USER equival
EXPOSE 8000
# Render sets PORT; 8000 elsewhere.
CMD ["sh", "-c", "uvicorn equival.api.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers"]
