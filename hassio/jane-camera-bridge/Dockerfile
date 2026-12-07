ARG PYTHON_IMAGE=python:3.12-slim
FROM ${PYTHON_IMAGE}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app

RUN groupadd --system bridge && useradd --system --gid bridge --home-dir /app bridge

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY camera_bridge /app/camera_bridge
COPY rootfs/usr/bin/run-camera-bridge.sh /usr/local/bin/run-camera-bridge.sh
RUN chmod +x /usr/local/bin/run-camera-bridge.sh && chown -R bridge:bridge /app

USER bridge

ENTRYPOINT ["/usr/local/bin/run-camera-bridge.sh"]
