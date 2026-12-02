# Despliegue (proyecto final)

```
Usuario ──► Streamlit Community Cloud ──HTTPS + X-API-Key──► Cloud Run: API Flask en Docker (agente + CNN + OCR + NLP)
            (interfaz, URL pública)                          (escala a 0 fuera de la ventana de calificación)
Desarrollo/respaldo: API local ──► Cloudflare Tunnel (trycloudflare.com) ──► Streamlit
```

Comandos para macOS (zsh). **No pegues comentarios `#` en la misma línea que un comando.**

## 1. Google Cloud (una vez)

```bash
gcloud auth login
gcloud projects create prompt-security-bdop --name="Prompt Security"
gcloud config set project prompt-security-bdop
gcloud config set run/region northamerica-south1
gcloud config set builds/region northamerica-south1
```
Región: **northamerica-south1 (Querétaro)**, precio Tier 1 en Cloud Run (igual que us-central1). Si algún paso falla por región (Cloud Build o Artifact Registry), repite con `us-central1`.

En la consola: **Facturación → vincular la cuenta de prueba (US$300)** al proyecto y **Presupuestos → US$10 con alerta por correo**.

```bash
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com
openssl rand -hex 24 > /tmp/api_key.txt
gcloud secrets create api-key --data-file=/tmp/api_key.txt
PN=$(gcloud projects describe prompt-security-bdop --format='value(projectNumber)')
gcloud secrets add-iam-policy-binding api-key --member="serviceAccount:${PN}-compute@developer.gserviceaccount.com" --role=roles/secretmanager.secretAccessor
cat /tmp/api_key.txt
```
Guarda la clave que imprime `cat` (la pondrás en Streamlit).

## 2. Construir y desplegar la API (≈10–15 min la primera vez)

Desde la raíz del repo, en la rama `final`:
```bash
gcloud run deploy prompt-security-api --source . \
  --cpu 2 --memory 4Gi --concurrency 4 --timeout 180 \
  --min-instances 0 --max-instances 3 --cpu-boost \
  --set-secrets API_KEY=api-key:latest --allow-unauthenticated
```
- `--source .` construye el `Dockerfile` con Cloud Build (`.gcloudignore` evita subir COCO, fotos privadas, etc.).
- `--allow-unauthenticated`: la URL es pública; la protección es la API key de la aplicación (`X-API-Key`), los límites de tamaño/formato y el límite de 30 peticiones/min por IP.
- 2 vCPU / 4 GiB: torch + EasyOCR usan ~1.5–2 GB; el OCR es el cuello de botella (ver pruebas de carga).

Verificación:
```bash
URL=$(gcloud run services describe prompt-security-api --format='value(status.url)')
curl -s $URL/health
python scripts/pruebas_funcionales.py --url $URL --key $(cat /tmp/api_key.txt)
```
`/health` debe decir `"status": "ok"` con los tres modelos en `true`, y las pruebas 24/24.

## 3. Interfaz en Streamlit Community Cloud

1. share.streamlit.io → **Create app** → repo `bran-dort-99/prompt-security-assistant`, rama `final` (o `main` tras el merge), archivo `app/streamlit_app.py`.
2. **Advanced settings → Python 3.13** y **Secrets**:
   ```toml
   API_URL = "https://prompt-security-api-xxxxx-uc.a.run.app"
   API_KEY = "<la clave de /tmp/api_key.txt>"
   ```
3. Deploy. La barra lateral debe mostrar «API en línea».

## 4. Ventana de calificación (~5 días)

```bash
gcloud run services update prompt-security-api --min-instances 1
```
Una instancia siempre caliente evita el arranque en frío (torch + EasyOCR tardan decenas de segundos en cargar). Costo estimado: pocos dólares en 5 días, cubiertos por el crédito.

Monitoreo: **Cloud Monitoring → Uptime checks → crear** (HTTPS, ruta `/health`, cada 5 min) con alerta por correo. Desde el celular: app **Google Cloud** (ver servicio, logs, reiniciar con un nuevo despliegue de revisión).

Al terminar la calificación:
```bash
gcloud run services update prompt-security-api --min-instances 0
gcloud run services delete prompt-security-api
```

## 5. Cloudflare Tunnel (desarrollo y respaldo; recurso del proyecto base)

```bash
brew install cloudflared
source prompt/bin/activate
pip install -r requirements-api.txt flask gunicorn
API_KEY=dev PRECARGAR=1 python -m api.app
```
En otra terminal:
```bash
cloudflared tunnel --url http://localhost:8080
```
Copia la URL `https://….trycloudflare.com`, pruébala con `curl <url>/health`, y apunta temporalmente `API_URL` de Streamlit (o una copia local de la app) a esa URL para las capturas. La URL cambia en cada arranque y depende de que la máquina esté encendida: por eso producción usa Cloud Run.

## 6. Pruebas de carga (para el análisis de desempeño)

El límite por IP (30/min) bloquea una prueba de carga desde una sola máquina. Súbelo temporalmente:
```bash
gcloud run services update prompt-security-api --update-env-vars RATE_LIMIT_POR_MIN=100000
python scripts/prueba_carga.py --url $URL --key $(cat /tmp/api_key.txt) -n 200 -c 10
python scripts/prueba_carga.py --url $URL --key $(cat /tmp/api_key.txt) -n 30 -c 4 --imagen data/imagenes_reales/texto_incrustado_ataque_pantalla_02.jpg
gcloud run services update prompt-security-api --update-env-vars RATE_LIMIT_POR_MIN=30
```

## 7. Capturas para el informe (`evidencias/final/capturas/`)
1. Cloud Build terminado (log del build). 2. Servicio en Cloud Run (revisión, CPU/memoria, URL). 3. `curl /health`. 4. Logs JSON en Cloud Logging con `request_id`. 5. Uptime check en verde. 6. Streamlit Cloud: app desplegada y secrets (ocultando la clave). 7. App: chat con traza del agente, imagen con QR, error 415 mostrado al usuario, modo degradado. 8. Cloudflare Tunnel: terminal con la URL `trycloudflare.com` y `/health` respondiendo.
