FROM python:3.12-slim-bookworm
WORKDIR /app
COPY requirements.txt .
RUN --mount=type=secret,id=ca if [ -f /run/secrets/ca ]; then export PIP_CERT=/run/secrets/ca; fi; pip install --no-cache-dir -r requirements.txt && mkdir /data && chown 10001 /data
COPY logos.py links.json app.py catalog.py ./
COPY templates templates
COPY static static
COPY seed seed
RUN chmod -R a+rX /app
ENV DATA=/data
USER 10001
CMD ["gunicorn","--no-control-socket","--bind","0.0.0.0:5050","--workers","2","--threads","3","--timeout","75","app:app"]
