"""Diagramas del proyecto final (docs/final/figuras/): arquitectura general y flujo de coordinación del agente.
Uso: python scripts/diagramas_final.py"""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from diagramas import AZUL, BLANCO, GRIS, LILA, NARANJA, VERDE, caja, flecha

SALIDA = Path(__file__).resolve().parent.parent / "docs" / "final" / "figuras"
AMARILLO = "#ffe699"


def arquitectura():
    fig, ax = plt.subplots(figsize=(12, 7.2)); ax.set_xlim(0, 24); ax.set_ylim(0, 14.4); ax.axis("off")
    # zonas
    for x, y, w, h, t in [(4.2, 0.4, 5.4, 13.4, "Streamlit Community Cloud"), (10.6, 0.4, 13.2, 13.4, "Google Cloud Run · contenedor Docker (API Flask + gunicorn)")]:
        ax.add_patch(plt.Rectangle((x, y), w, h, fc="#f3f6fa", ec=AZUL, lw=1, ls="--"))
        ax.text(x + 0.2, y + h - 0.45, t, fontsize=9, color=AZUL, fontweight="bold")
    caja(ax, 0.2, 6.2, 3.2, 2.2, "Usuario\n(analista de\nseguridad)", BLANCO, negrita=True)
    caja(ax, 4.6, 9.2, 4.6, 2.6, "Interfaz Streamlit\nchat · análisis de imagen\nmétricas · monitoreo · ética", NARANJA, negrita=True)
    caja(ax, 4.6, 5.6, 4.6, 2.6, "Cliente HTTP\ntimeouts · reintentos\nmensajes de error", BLANCO)
    caja(ax, 4.6, 1.2, 4.6, 3.4, "Modo degradado\n(API caída):\nreglas del Avance 1,\naviso al usuario", GRIS, tam=8)
    flecha(ax, (3.4, 7.3), (4.6, 10.2), "texto / imagen", desp=(-0.6, 0.2))
    flecha(ax, (6.9, 9.2), (6.9, 8.2)); flecha(ax, (6.9, 5.6), (6.9, 4.6), "si falla", desp=(0.9, -0.1))
    caja(ax, 11.0, 9.6, 3.9, 2.6, "API REST Flask\n/v1/agent · /v1/classify\n/v1/controls · /health\n/metrics", LILA, negrita=True, tam=8)
    caja(ax, 11.0, 5.6, 3.9, 3.2, "Seguridad y monitoreo\nAPI key · 5 MB · JPEG/PNG/WEBP\n30 pet./min · errores JSON\nlogs JSON + request_id", BLANCO, tam=7.5)
    flecha(ax, (9.2, 6.9), (11.0, 10.6), "HTTPS + X-API-Key", desp=(-0.3, 0.3))
    caja(ax, 15.8, 8.6, 3.6, 3.6, "Agente híbrido\n\ncapa reactiva\n+ capa deliberativa\n(planificador,\nre-planificación, traza)", AMARILLO, negrita=True, tam=8)
    flecha(ax, (14.9, 10.9), (15.8, 10.4))
    herramientas = [("Chatbot NLP\ndesofuscación · TF-IDF+SVM\n+ reglas (híbrido)", VERDE, 11.0), ("CNN EfficientNet-B0\nfoto / texto / QR", NARANJA, 8.2),
                    ("OCR (EasyOCR) · QR\n(OpenCV) · reglas URL", LILA, 5.4), ("Base de conocimiento\nOWASP · ATLAS · NIST\n+ guardrails", BLANCO, 2.6)]
    for t, c, y in herramientas:
        caja(ax, 20.2, y, 3.4, 2.3, t, c, tam=7.5)
        flecha(ax, (19.4, 10.4), (20.2, y + 1.15))
    caja(ax, 15.8, 1.2, 3.6, 3.6, "Respuesta JSON\ncategoría · controles\nguardrails · evidencia\nplan + traza", BLANCO, tam=8)
    flecha(ax, (17.6, 8.6), (17.6, 4.8))
    flecha(ax, (15.8, 2.4), (9.2, 6.2), "respuesta + traza", desp=(0.2, -0.9))
    ax.text(12.9, 1.0, "Cloud Logging · Uptime check /health\nmin-instances=1 en la ventana de calificación", ha="center", fontsize=7.5, color=AZUL, style="italic")
    ax.text(0.2, 0.2, "Desarrollo/respaldo: API local → Cloudflare Tunnel (trycloudflare.com) → Streamlit.  Código y despliegue: GitHub.", fontsize=8, color="#444")
    fig.tight_layout(pad=0.3); fig.savefig(SALIDA / "arquitectura_final.png", dpi=200); plt.close(fig)


def agente():
    fig, ax = plt.subplots(figsize=(12, 6.6)); ax.set_xlim(0, 24); ax.set_ylim(0, 13.2); ax.axis("off")
    caja(ax, 0.2, 5.5, 2.8, 2.2, "Percibir\ntexto, imagen,\ncontexto", BLANCO, negrita=True)
    caja(ax, 3.8, 5.3, 3.4, 2.6, "Capa reactiva\nvalidar entrada\n¿ID de control?\n¿cortesía corta?", GRIS, negrita=True, tam=8)
    flecha(ax, (3.0, 6.6), (3.8, 6.6))
    caja(ax, 3.8, 10.0, 3.4, 2.0, "Respuesta inmediata\n(sin modelos)", BLANCO, tam=8)
    flecha(ax, (5.5, 7.9), (5.5, 10.0), "sí", desp=(0.4, 0))
    caja(ax, 3.8, 0.8, 3.4, 2.4, "Error 400\n(vacío, > 4000\ncaracteres)", BLANCO, tam=8)
    flecha(ax, (5.5, 5.3), (5.5, 3.2), "inválida", desp=(0.7, 0))
    caja(ax, 8.2, 5.3, 3.0, 2.6, "Capa deliberativa\nplanificador", AMARILLO, negrita=True, tam=8.5)
    flecha(ax, (7.2, 6.6), (8.2, 6.6), "no", desp=(0, 0.1))
    # rama texto
    ax.text(12.2, 12.4, "Plan para TEXTO", fontsize=9, color=AZUL, fontweight="bold")
    xs = [12.2, 15.0, 17.8, 20.6]
    for x, t, c in zip(xs, ["desofuscar", "clasificar\nintención (ML)", "chatbot\nhíbrido", "mapear\ncontroles"], [VERDE, VERDE, VERDE, BLANCO]):
        caja(ax, x, 10.2, 2.4, 1.8, t, c, tam=8)
    for a, b in zip(xs, xs[1:]):
        flecha(ax, (a + 2.4, 11.1), (b, 11.1))
    flecha(ax, (11.2, 7.4), (12.2, 11.0), "texto", desp=(-0.4, 0.2))
    # rama imagen
    ax.text(12.2, 9.0, "Plan para IMAGEN (con re-planificación)", fontsize=9, color=AZUL, fontweight="bold")
    caja(ax, 12.2, 5.6, 2.6, 2.0, "CNN\n¿foto/texto/QR?\n+ confianza", NARANJA, tam=8)
    flecha(ax, (11.2, 6.4), (12.2, 6.6), "imagen", desp=(0, 0.1))
    caja(ax, 15.8, 6.9, 2.6, 1.5, "leer QR\n+ reglas URL", LILA, tam=8)
    caja(ax, 15.8, 4.6, 2.6, 1.5, "OCR", LILA, tam=8)
    flecha(ax, (14.8, 7.0), (15.8, 7.6), "QR", desp=(-0.2, 0.15)); flecha(ax, (14.8, 6.2), (15.8, 5.4), "texto", desp=(-0.3, -0.5))
    caja(ax, 19.2, 5.6, 2.4, 2.0, "desofuscar\n+ clasificar\nintención (ML)", VERDE, tam=8)
    flecha(ax, (18.4, 7.6), (19.2, 6.9)); flecha(ax, (18.4, 5.4), (19.2, 6.2))
    caja(ax, 19.2, 2.6, 2.4, 2.0, "mapear controles\n(vector: imagen →\ninyección indirecta)", BLANCO, tam=7.5)
    flecha(ax, (20.4, 5.6), (20.4, 4.6))
    caja(ax, 12.2, 1.0, 5.4, 2.6, "Re-planificación\n• CNN < 0.60 → QR y OCR\n• QR ilegible → OCR\n• OCR vacío → QR\n• herramienta falla → se registra y sigue", BLANCO, tam=7.5)
    caja(ax, 22.0, 5.6, 1.9, 2.0, "Informar\nrespuesta\n+ traza", AMARILLO, tam=7.5, negrita=True)
    flecha(ax, (21.6, 6.6), (22.0, 6.6)); flecha(ax, (23.0, 10.2), (23.0, 7.6))
    ax.text(0.2, 0.2, "Estado: el cliente envía el contexto (última categoría) en cada petición → API sin estado, escalable horizontalmente.", fontsize=8, color="#444")
    fig.tight_layout(pad=0.3); fig.savefig(SALIDA / "agente_flujo.png", dpi=200); plt.close(fig)


if __name__ == "__main__":
    SALIDA.mkdir(parents=True, exist_ok=True); arquitectura(); agente(); print("OK:", SALIDA)
