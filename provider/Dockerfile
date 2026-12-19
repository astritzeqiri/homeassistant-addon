# Builds the provider standalone and as a Home Assistant OS local add-on (config.yaml).
# The process starts as root only to read its secrets, then runs as uid 10001.
ARG BUILD_FROM=python:3.13-slim
FROM ${BUILD_FROM}
RUN useradd --system --uid 10001 provider
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY hla_provider ./hla_provider
EXPOSE 8443
CMD ["python", "-m", "hla_provider.launch"]
