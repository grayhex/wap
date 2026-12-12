FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends kannel && rm -rf /var/lib/apt/lists/*
COPY kannel.conf /etc/kannel/
USER kannel
