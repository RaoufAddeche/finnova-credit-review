FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# The FinNova API (case/) and the review app share one image.
COPY case ./case
COPY review ./review
COPY fixtures ./fixtures
COPY samples ./samples

RUN useradd --create-home app && mkdir -p .cache .data && chown app .cache .data
USER app
