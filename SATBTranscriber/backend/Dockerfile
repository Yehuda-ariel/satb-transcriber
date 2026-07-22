FROM python:3.11-slim

# MuseScore is needed for MusicXML -> PDF rendering.
RUN apt-get update && apt-get install -y --no-install-recommends \
    musescore3 \
    libsndfile1 \
    && rm -rf /var/lib/apt/lists/*

ENV MUSESCORE_BIN=mscore3

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
