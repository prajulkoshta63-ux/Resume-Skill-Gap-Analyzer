# ==================================================
# Backend Dockerfile — Resume Skill Gap Analyzer
# ==================================================
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    ENVIRONMENT=production

WORKDIR /app

# System dependencies for building C-extensions
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# Install Python requirements
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy backend application source
COPY . .

# Ensure persistent storage mount points exist
RUN mkdir -p /app/uploads/resumes /app/data /app/backups

EXPOSE 8000

# SINGLE-WORKER DEPLOYMENT REQUIRED:
# SQLite uses process-level file locking. To prevent database lock contention
# and ensure ACID transaction integrity, run exactly 1 Uvicorn worker process.
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --proxy-headers --forwarded-allow-ips=\"${FORWARDED_ALLOW_IPS:-127.0.0.1}\""]
