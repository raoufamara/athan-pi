# Only Python and the libraries. The code is mounted from this folder (see docker-compose.yml).
FROM python:3.13.18-slim-trixie
# media-types gives .m4a files the right label (audio/mp4) for the speaker.
RUN apt-get update && apt-get install -y --no-install-recommends media-types && rm -rf /var/lib/apt/lists/*
COPY requirements.lock /tmp/requirements.lock
RUN pip install --no-cache-dir --disable-pip-version-check -r /tmp/requirements.lock
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
CMD ["python", "athan_pi.py"]
