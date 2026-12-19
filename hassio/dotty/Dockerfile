ARG BUILD_ARCH=amd64
FROM ghcr.io/jcdietrich/dotty-base:${BUILD_ARCH}

# Copy synced Dotty application code (fast top layer built locally by HAOS)
COPY app /app

# Static assets for dotty-behaviour (purr.opus etc.) kept within http_server.py's
# DOTTY_PLAY_ASSET_ROOTS allowlist
RUN mkdir -p /var/lib/dotty-behaviour/assets \
    && cp -a /app/dotty-behaviour/assets/. /var/lib/dotty-behaviour/assets/

# Wire Xiaozhi custom providers, patches, personas, songs, and dances via symlinks
# to /app so optional startup repo_url live-pulls update Xiaozhi automatically
RUN rm -rf /opt/xiaozhi-esp32-server/core/providers/llm/openai_compat \
           /opt/xiaozhi-esp32-server/core/providers/llm/pi_voice \
           /opt/xiaozhi-esp32-server/personas \
           /opt/xiaozhi-esp32-server/config/assets/songs \
    && mkdir -p /opt/xiaozhi-esp32-server/core/providers/llm \
                /opt/xiaozhi-esp32-server/core/providers/tts \
                /opt/xiaozhi-esp32-server/core/providers/asr \
                /opt/xiaozhi-esp32-server/core/handle \
                /opt/xiaozhi-esp32-server/core/utils \
                /opt/xiaozhi-esp32-server/core/api \
                /opt/xiaozhi-esp32-server/config/assets \
    && ln -sfn /app/custom-providers/openai_compat /opt/xiaozhi-esp32-server/core/providers/llm/openai_compat \
    && ln -sfn /app/custom-providers/pi_voice /opt/xiaozhi-esp32-server/core/providers/llm/pi_voice \
    && ln -sfn /app/custom-providers/edge_stream/edge_stream.py /opt/xiaozhi-esp32-server/core/providers/tts/edge_stream.py \
    && ln -sfn /app/custom-providers/piper_local/piper_local.py /opt/xiaozhi-esp32-server/core/providers/tts/piper_local.py \
    && ln -sfn /app/custom-providers/openai_compat_tts/openai_compat_tts.py /opt/xiaozhi-esp32-server/core/providers/tts/openai_compat_tts.py \
    && ln -sfn /app/custom-providers/asr/fun_local.py /opt/xiaozhi-esp32-server/core/providers/asr/fun_local.py \
    && ln -sfn /app/custom-providers/asr/whisper_local.py /opt/xiaozhi-esp32-server/core/providers/asr/whisper_local.py \
    && ln -sfn /app/custom-providers/asr/sensevoice_onnx.py /opt/xiaozhi-esp32-server/core/providers/asr/sensevoice_onnx.py \
    && ln -sfn /app/custom-providers/asr/wyoming_asr.py /opt/xiaozhi-esp32-server/core/providers/asr/wyoming_asr.py \
    && ln -sfn /app/custom-providers/textUtils.py /opt/xiaozhi-esp32-server/core/utils/textUtils.py \
    && ln -sfn /app/custom-providers/xiaozhi-patches/device_command.py /opt/xiaozhi-esp32-server/core/utils/device_command.py \
    && ln -sfn /app/custom-providers/xiaozhi-patches/receiveAudioHandle.py /opt/xiaozhi-esp32-server/core/handle/receiveAudioHandle.py \
    && ln -sfn /app/custom-providers/xiaozhi-patches/connection.py /opt/xiaozhi-esp32-server/core/connection.py \
    && ln -sfn /app/custom-providers/xiaozhi-patches/portal_bridge.py /opt/xiaozhi-esp32-server/core/portal_bridge.py \
    && ln -sfn /app/custom-providers/xiaozhi-patches/websocket_server.py /opt/xiaozhi-esp32-server/core/websocket_server.py \
    && ln -sfn /app/custom-providers/xiaozhi-patches/http_server.py /opt/xiaozhi-esp32-server/core/http_server.py \
    && ln -sfn /app/custom-providers/xiaozhi-patches/textMessageHandlerRegistry.py /opt/xiaozhi-esp32-server/core/handle/textMessageHandlerRegistry.py \
    && ln -sfn /app/custom-providers/xiaozhi-patches/ota_handler.py /opt/xiaozhi-esp32-server/core/api/ota_handler.py \
    && ln -sfn /app/dances.py /opt/xiaozhi-esp32-server/core/handle/dances.py \
    && ln -sfn /app/personas /opt/xiaozhi-esp32-server/personas \
    && ln -sfn /app/songs /opt/xiaozhi-esp32-server/config/assets/songs \
    && ln -sfn /app/data/agent-base-prompt.txt /opt/xiaozhi-esp32-server/agent-base-prompt.txt

# Copy Home Assistant s6-overlay rootfs
COPY rootfs /

RUN chmod +x /usr/bin/dotty-init.sh /usr/bin/options_to_config.py /usr/bin/fetch_models.sh \
    && chmod +x /etc/s6-overlay/s6-rc.d/*/run /etc/s6-overlay/s6-rc.d/01-init/up

EXPOSE 8000 8003 8081 8090
