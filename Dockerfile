FROM node:22-slim AS web-build

WORKDIR /app/apps/web
COPY apps/web/package.json apps/web/package-lock.json ./
RUN npm ci
COPY apps/web/ ./
RUN npm run build

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TRISHUL_REPOSITORY=/app \
    TRISHUL_ALLOWED_ROOT=/app \
    TRISHUL_LLM_PROVIDER=mock

WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY apps ./apps
COPY scripts ./scripts
COPY examples ./examples
COPY .trishul.yml .env.example README.md ./
COPY --from=web-build /app/apps/web/dist ./apps/web/dist

EXPOSE 8000
CMD ["uvicorn", "apps.api.trishul.main:app", "--host", "0.0.0.0", "--port", "8000"]
