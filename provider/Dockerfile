# Builds the provider standalone and as a Home Assistant OS add-on (config.yaml).
# The base image is fixed here on purpose. There is no build.yaml: Supervisor
# deprecates it, and when it cannot validate one it silently builds FROM its own
# Alpine base instead, which has neither Python nor useradd.
# The process starts as root only to read its secrets, then runs as uid 10001.
FROM docker.io/library/python:3.13-slim
RUN useradd --system --uid 10001 provider
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY hla_provider ./hla_provider
EXPOSE 8443
CMD ["python", "-m", "hla_provider.launch"]
