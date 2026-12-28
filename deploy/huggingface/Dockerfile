# Public demo of the Streamlit UI for a Hugging Face Space (Docker SDK).
# Copy this file and README.md from this folder into a new Space; the Space builds the
# app from the GitHub repository. Add GEMINI_API_KEY as a Space secret.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

# The code to build: a branch or tag name (set REF to a release tag to pin a version).
ARG REPO=https://github.com/Mayank5401/schema-extractor-mcp.git
ARG REF=main
RUN git clone --depth 1 --branch "$REF" "$REPO" /app
WORKDIR /app

RUN pip install ".[demo]" \
    && playwright install --with-deps chromium \
    && chmod -R a+rX /ms-playwright

# Spaces run the container as user 1000.
RUN useradd --create-home --uid 1000 user && chown -R user /app
USER user

# Public demo defaults; override any of them as Space variables.
ENV PUBLIC_DEMO=1 \
    PUBLIC_DEMO_BACKENDS=gemini \
    MODEL_BACKEND=gemini \
    PUBLIC_DEMO_SESSION_RUNS=10 \
    PUBLIC_DEMO_DAILY_RUNS=200 \
    PUBLIC_DEMO_SOURCE_URL=https://github.com/Mayank5401/schema-extractor-mcp \
    PYDANTIC_AI_NO_BANNER=1

EXPOSE 7860
CMD ["streamlit", "run", "src/schema_extractor/ui.py", \
     "--server.port=7860", "--server.address=0.0.0.0", "--server.headless=true", \
     "--browser.gatherUsageStats=false"]
