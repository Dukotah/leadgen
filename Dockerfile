# leadgen — runs the Flask GUI server in a container.
#
# Scraping happens entirely at runtime against live, no-key data sources; this
# image bundles NO lead data. Generated CSV/XLSX files are written inside the
# container (gui/_output) per run — mount a volume there if you want to keep them:
#
#   docker build -t leadgen .
#   docker run --rm -p 5000:5000 -v "$PWD/out:/app/gui/_output" leadgen
#
FROM python:3.12-slim

# Avoid .pyc files and force unbuffered, UTF-8 stdout (progress lines use glyphs).
# LEADGEN_HOST: inside a container the server must bind all interfaces for -p to work.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    LEADGEN_HOST=0.0.0.0

WORKDIR /app

COPY pyproject.toml README.md LICENSE ./
COPY leadgen ./leadgen
COPY gui ./gui
RUN pip install ".[gui]" \
 && useradd --create-home --uid 10001 leadgen \
 && mkdir -p /app/gui/_output \
 && chown -R leadgen:leadgen /app/gui/_output
USER leadgen

# Flask GUI listens on 5000.
EXPOSE 5000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5000/', timeout=3)" || exit 1

# Default: serve the web GUI. Override CMD to run the CLI, e.g.:
#   docker run --rm leadgen python -m leadgen --vertical web_design --market austin_tx
CMD ["python", "gui/app.py"]
