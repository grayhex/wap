FROM python:3.12-slim-bookworm
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends curl libopencore-amrnb0 ffmpeg util-linux fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN --mount=type=secret,id=ca if [ -f /run/secrets/ca ]; then export PIP_CERT=/run/secrets/ca; fi; pip install --no-cache-dir -r requirements.txt && mkdir /data /cache /exchange /index /rss && chown 10001 /data /cache /exchange /index /rss
COPY --chmod=755 . .
ENV DATA=/data
USER 10001
CMD ["gunicorn","--no-control-socket","--bind","0.0.0.0:5050","--workers","2","--threads","3","--timeout","75","app:app"]
