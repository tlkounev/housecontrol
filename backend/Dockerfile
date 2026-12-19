FROM python:3.12-slim

LABEL org.opencontainers.image.source="https://github.com/tlkounev/housecontrol" \
      org.opencontainers.image.description="housecontrol backend – Midea ACs (SLWF-01pro) + Zigbee2MQTT sensors"

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/data HTTP_PORT=8000 TZ=Europe/Prague \
    TRUSTED_PROXIES=127.0.0.0/8,::1,172.16.0.0/12

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY VERSION .
COPY app ./app

VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=60s --timeout=5s CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:%s/api/auth/status' % os.environ.get('HTTP_PORT','8000'),timeout=4)" || exit 1
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${HTTP_PORT} --proxy-headers --forwarded-allow-ips=\"${TRUSTED_PROXIES}\""]
