# build from the repository root: docker build -f backend/Dockerfile .
FROM python:3.12-slim

LABEL org.opencontainers.image.source="https://github.com/tlkounev/housecontrol" \
      org.opencontainers.image.description="housecontrol backend – heating, air conditioning and sensors, vendors added by plugins"

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/data HTTP_PORT=8000 TZ=Europe/Prague

WORKDIR /app
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/VERSION .
COPY backend/app ./app
COPY plugins ./plugins
RUN groupadd -g 10001 hc && useradd -u 10001 -g 10001 -M -d /data -s /usr/sbin/nologin hc

VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=60s --timeout=5s CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:%s/api/auth/status' % os.environ.get('HTTP_PORT','8000'),timeout=4)" || exit 1
# starts as root only to hand /data over to the user hc, then drops privileges (see app/entrypoint.py)
ENTRYPOINT ["python", "-m", "app.entrypoint"]
# trusted proxies: TRUSTED_PROXIES, else loopback + this container's gateway (cloudflared on the host), see app/config.py
CMD ["sh", "-c", "TP=\"${TRUSTED_PROXIES:-$(python -c 'from app.config import default_proxies; print(default_proxies())')}\"; exec uvicorn app.main:app --host 0.0.0.0 --port ${HTTP_PORT} --timeout-graceful-shutdown 3 --proxy-headers --forwarded-allow-ips=\"$TP\""]
