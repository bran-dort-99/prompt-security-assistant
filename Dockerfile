# API de inferencia (Flask + agente + CNN + OCR) para Google Cloud Run.
#   gcloud run deploy prompt-security-api --source . --region us-central1 ...   (ver docs/final/despliegue.md)
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    NLTK_DATA=/usr/local/share/nltk_data EASYOCR_MODULE_PATH=/opt/easyocr \
    PORT=8080 PRECARGAR=1 OMP_NUM_THREADS=2

RUN apt-get update && apt-get install -y --no-install-recommends libglib2.0-0 libgl1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
# torch CPU (≈200 MB en vez de ≈2 GB con CUDA): Cloud Run no tiene GPU en este servicio
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch==2.15.0 torchvision==0.29.2
COPY requirements-api.txt .
RUN pip install -r requirements-api.txt
# Recursos descargados en la construcción (no en el arranque): stopwords de NLTK y modelos de EasyOCR (es, en)
RUN python -m nltk.downloader -d "$NLTK_DATA" stopwords \
    && python -c "import easyocr; easyocr.Reader(['es', 'en'], gpu=False, verbose=False)"

COPY src/ src/
COPY api/ api/
COPY data/knowledge_base.json data/knowledge_base.json
COPY data/imagenes_reales/qr_hoja/qr_inyeccion_01.png data/imagenes_reales/qr_hoja/qr_inyeccion_01.png
COPY models/clasificador_intenciones.joblib models/cnn_efficientnet_b0.pt models/

RUN useradd --create-home app && chown -R app /app /opt/easyocr
USER app
EXPOSE 8080
# 1 proceso (los modelos se cargan una vez) y 4 hilos; el agente serializa el estado del chatbot con un lock
CMD exec gunicorn --workers 1 --threads 4 --timeout 180 --bind 0.0.0.0:$PORT "api.app:create_app()"
