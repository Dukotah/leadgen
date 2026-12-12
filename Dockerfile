# leadgen — runs the Flask GUI server in a container.
#
# Scraping happens entirely at runtime against live, no-key data sources; this
# image bundles NO lead data. Generated CSV/XLSX files are written inside the
# container (/data/exports) per run; mount a volume on /data to keep them:
#
#   docker build -t leadgen .
#   docker run --rm -p 5000:5000 -v "$PWD/lead-engine:/data" leadgen
#   then open http://localhost:5000
#
FROM python:3.12-slim

# Avoid .pyc files and force unbuffered, UTF-8 stdout (progress lines use glyphs).
# LEADGEN_HOST: inside a container the server must bind all interfaces for -p to work.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    LEADGEN_HOST=0.0.0.0 \
    LEADGEN_DATA_DIR=/data

# Published to ghcr.io/dukotah/leadgen on every release (see .github/workflows/publish.yml).
# The io.modelcontextprotocol label is how the MCP Registry verifies this image belongs
# to the server entry in server.json; the value must match its "name" exactly.
LABEL org.opencontainers.image.title="Lead Engine" \
      org.opencontainers.image.description="Free, no-key local-business lead generation: GUI, CLI and MCP server" \
      org.opencontainers.image.source="https://github.com/Dukotah/leadgen" \
      org.opencontainers.image.licenses="MIT" \
      io.modelcontextprotocol.server.name="io.github.Dukotah/leadgen"
WORKDIR /app

COPY pyproject.toml README.md LICENSE ./
COPY leadgen ./leadgen
RUN pip install ".[gui,mcp]" \
 && useradd --create-home --uid 10001 leadgen \
 && mkdir -p /data \
 && chown -R leadgen:leadgen /data
VOLUME /data
USER leadgen

# Flask GUI listens on 5000.
EXPOSE 5000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5000/health', timeout=3)" || exit 1

# Default: serve the web GUI. Override CMD to run the CLI, e.g.:
#   docker run --rm leadgen python -m leadgen --vertical web_design --market austin_tx
# Default: the web app on :5000. For an MCP client instead:
#   docker run --rm -i -v "$PWD/lead-engine:/data" ghcr.io/dukotah/leadgen leadgen-mcp
CMD ["python", "-m", "leadgen.gui", "--serve", "--port", "5000"]
