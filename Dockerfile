# Cuadrano / facturas-app - imagen única para los dos servicios Cloud Run.
#   api (por defecto): la API v1 en $PORT (python -m api.main; la app web es estática, en Cloudflare)
#   bot:  --command python --args=-m,integrations.telegram_bot  (TELEGRAM_MODE=webhook)
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PORT=8080
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
RUN useradd --create-home --uid 10001 app && mkdir -p /app/datos && chown -R app /app/datos
USER app
EXPOSE 8080
CMD ["python", "-m", "api.main"]
