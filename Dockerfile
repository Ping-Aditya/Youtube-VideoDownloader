# Install Deno JavaScript runtime
FROM denoland/deno:bin AS deno

FROM python:3.11-slim

# Copy Deno into the Python container
COPY --from=deno /deno /usr/local/bin/deno

# Install FFmpeg and certificates
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python dependencies
COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

RUN deno --version
RUN python -m yt_dlp --version
# Copy application files
COPY . .

# Create download directory
RUN mkdir -p downloads

ENV PYTHONUNBUFFERED=1

# Start Flask through Gunicorn
CMD ["sh", "-c", "gunicorn --bind 0.0.0.0:${PORT:-10000} --workers 1 --threads 4 --timeout 3600 app:app"]
