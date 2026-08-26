# VeriForge API image.
#
# prompts/, web/ and the golden dataset are bundled inside the veriforge
# package (package-data) and resolve via Path(__file__), so a wheel install
# works too; the editable install keeps the image trivially debuggable.
#
# The runtime is fully self-contained in mock mode (VF_MODEL_PROVIDER=mock):
# no external services are required. State lives in $VF_HOME (a volume).

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    VF_HOME=/data \
    VF_HOST=0.0.0.0 \
    VF_PORT=8000 \
    VF_MODEL_PROVIDER=mock

# Non-root runtime user.
RUN useradd --uid 1000 --create-home --shell /usr/sbin/nologin veriforge \
    && mkdir -p /data \
    && chown -R veriforge:veriforge /data

WORKDIR /app

# Editable install against the source tree.
COPY --chown=veriforge:veriforge pyproject.toml README.md ./
COPY --chown=veriforge:veriforge veriforge ./veriforge
RUN pip install -e .

USER veriforge

VOLUME /data
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/health')" || exit 1

CMD ["veriforge", "serve"]
