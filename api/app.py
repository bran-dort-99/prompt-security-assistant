"""API REST (Flask) que expone los servicios de inferencia y el agente.

Rutas:
  GET  /health                      estado y modelos cargados (sin API key; la usa el *uptime check*)
  GET  /metrics                     peticiones, errores y latencias p50/p95 por ruta (con API key)
  POST /v1/agent                    agente: texto y/o imagen → plan, traza y respuesta
  POST /v1/classify/text            intención + probabilidades (con desofuscación)
  POST /v1/classify/image           clase de la CNN + probabilidades
  GET  /v1/controls/<id>            control OWASP / ATLAS / NIST por ID

Seguridad y robustez: API key (`X-API-Key`, variable API_KEY), límite de 5 MB, solo JPEG/PNG/WEBP verificados con
Pillow, límite de 30 peticiones/min por IP, errores JSON uniformes con `request_id`, logs JSON a stdout sin el
contenido del usuario, imágenes re-codificadas (se elimina EXIF), procesadas en un archivo temporal y borradas.

    gunicorn -w 1 --threads 4 -t 120 -b 0.0.0.0:8080 "api.app:create_app()"
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import sys
import tempfile
import threading
import time
import traceback
import uuid
from collections import defaultdict, deque
from pathlib import Path

from flask import Flask, g, jsonify, request
from werkzeug.exceptions import HTTPException

MAX_BYTES = 5 * 1024 * 1024
FORMATOS = {"JPEG", "PNG", "WEBP"}
LIMITE_POR_MIN = int(os.getenv("RATE_LIMIT_POR_MIN", "30"))
INICIO = time.time()

log = logging.getLogger("api")
if not log.handlers:
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(h)
    log.setLevel(logging.INFO)


def _log(**campos) -> None:
    log.info(json.dumps({"ts": round(time.time(), 3), **campos}, ensure_ascii=False, default=str))


class Metricas:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.peticiones: dict[str, int] = defaultdict(int)
        self.errores: dict[str, int] = defaultdict(int)
        self.lat: dict[str, deque] = defaultdict(lambda: deque(maxlen=1000))
        self.categorias: dict[str, int] = defaultdict(int)
        self.capas: dict[str, int] = defaultdict(int)

    def registrar(self, ruta: str, status: int, ms: float) -> None:
        with self._lock:
            self.peticiones[ruta] += 1
            self.lat[ruta].append(ms)
            if status >= 400:
                self.errores[f"{ruta} {status}"] += 1

    def resultado(self, capa: str, categoria: str | None) -> None:
        with self._lock:
            self.capas[capa] += 1
            self.categorias[categoria or "sin_ataque"] += 1

    def resumen(self) -> dict:
        def pct(v, q):
            s = sorted(v)
            return round(s[min(len(s) - 1, int(q * len(s)))], 1) if s else None
        with self._lock:
            return {"uptime_s": round(time.time() - INICIO), "peticiones": dict(self.peticiones), "errores": dict(self.errores),
                    "latencia_ms": {r: {"p50": pct(v, .5), "p95": pct(v, .95), "n": len(v)} for r, v in self.lat.items()},
                    "agente": {"capas": dict(self.capas), "categorias": dict(self.categorias)}}


class Limitador:
    """Ventana deslizante de 60 s por IP (en memoria; suficiente para una instancia)."""
    def __init__(self, n: int) -> None:
        self.n, self._t, self._lock = n, defaultdict(deque), threading.Lock()

    def permitir(self, clave: str) -> bool:
        ahora = time.time()
        with self._lock:
            q = self._t[clave]
            while q and ahora - q[0] > 60:
                q.popleft()
            if len(q) >= self.n:
                return False
            q.append(ahora)
            return True


def _error(status: int, codigo: str, mensaje: str):
    return jsonify({"error": {"codigo": codigo, "mensaje": mensaje}, "request_id": getattr(g, "rid", None)}), status


def create_app(agente=None, precargar: bool | None = None) -> Flask:
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = MAX_BYTES + 64 * 1024
    app.config["JSON_AS_ASCII"] = False
    metricas, limitador = Metricas(), Limitador(LIMITE_POR_MIN)
    api_key = os.getenv("API_KEY")
    estado = {"agente": agente, "error_carga": None}
    lock_carga = threading.Lock()

    def obtener_agente():
        if estado["agente"] is None:
            with lock_carga:
                if estado["agente"] is None:
                    from src.agente import AgenteSeguridad
                    estado["agente"] = AgenteSeguridad()
        return estado["agente"]

    if precargar if precargar is not None else os.getenv("PRECARGAR", "0") == "1":
        try:  # carga modelos al arrancar para que la primera petición no pague el arranque en frío
            ag = obtener_agente()
            from src.multimodal import ocr_easyocr  # noqa: F401
            ag.analizador.cnn(str(Path(__file__).resolve().parent.parent / "data" / "imagenes_reales" / "qr_hoja" / "qr_inyeccion_01.png"))
            if os.getenv("PRECARGAR_OCR", "1") == "1":
                from PIL import Image
                tmp = Path(tempfile.gettempdir()) / "calentar.png"
                Image.new("RGB", (64, 64), "white").save(tmp)
                ag.analizador.ocr(str(tmp))
            _log(evento="modelos_precargados")
        except Exception as e:  # noqa: BLE001
            estado["error_carga"] = f"{type(e).__name__}: {e}"
            _log(evento="error_precarga", error=estado["error_carga"])

    # ------------------------------------------------------------------ middleware
    @app.before_request
    def antes():
        g.rid, g.t0 = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12], time.perf_counter()
        if request.path == "/health":
            return None
        if api_key and request.headers.get("X-API-Key") != api_key:
            return _error(401, "no_autorizado", "Falta o es inválida la API key (cabecera X-API-Key).")
        ip = (request.headers.get("X-Forwarded-For", request.remote_addr or "?").split(",")[0]).strip()
        if not limitador.permitir(ip):
            return _error(429, "demasiadas_peticiones", f"Límite de {LIMITE_POR_MIN} peticiones por minuto. Espera un momento.")
        return None

    @app.after_request
    def despues(resp):
        ms = round((time.perf_counter() - g.t0) * 1000, 1)
        ruta = request.url_rule.rule if request.url_rule else request.path
        metricas.registrar(ruta, resp.status_code, ms)
        resp.headers["X-Request-ID"] = g.rid
        _log(request_id=g.rid, metodo=request.method, ruta=ruta, status=resp.status_code, ms=ms,
             ip=hashlib.sha256((request.remote_addr or "").encode()).hexdigest()[:10])
        return resp

    @app.errorhandler(HTTPException)
    def http_error(e: HTTPException):
        codigos = {413: ("archivo_demasiado_grande", f"La imagen supera {MAX_BYTES // (1024 * 1024)} MB."),
                   404: ("no_encontrado", "Ruta inexistente."), 405: ("metodo_no_permitido", "Método no permitido.")}
        codigo, msg = codigos.get(e.code, ("error_http", e.description))
        return _error(e.code or 500, codigo, msg)

    @app.errorhandler(Exception)
    def error_interno(e: Exception):
        _log(request_id=getattr(g, "rid", None), evento="error_interno", error=f"{type(e).__name__}: {e}", traza=traceback.format_exc()[-1500:])
        return _error(500, "error_interno", "Ocurrió un error inesperado al procesar la solicitud. Intenta de nuevo; si persiste, avisa con el request_id.")

    # ------------------------------------------------------------------ helpers
    def leer_imagen():
        """Devuelve la ruta temporal de una imagen válida re-codificada (sin EXIF) o None si no se envió."""
        f = request.files.get("imagen")
        if f is None or not f.filename:
            return None
        datos = f.read()
        if len(datos) > MAX_BYTES:
            raise ValueError("413")
        from PIL import Image, ImageOps, UnidentifiedImageError
        try:
            im = Image.open(io.BytesIO(datos))
            formato = im.format
            im.verify()
        except (UnidentifiedImageError, OSError, SyntaxError):
            raise ValueError("415") from None
        if formato not in FORMATOS:
            raise ValueError("415")
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(datos))).convert("RGB")
        tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
        im.save(tmp.name, format="PNG")
        return tmp.name

    def con_imagen(fn):
        try:
            ruta = leer_imagen()
        except ValueError as e:
            if str(e) == "413":
                return _error(413, "archivo_demasiado_grande", f"La imagen supera {MAX_BYTES // (1024 * 1024)} MB.")
            return _error(415, "formato_no_soportado", "Solo se aceptan imágenes JPEG, PNG o WEBP válidas.")
        try:
            return fn(ruta)
        finally:
            if ruta:
                Path(ruta).unlink(missing_ok=True)

    def datos():
        if request.is_json:
            return request.get_json(silent=True) or {}
        return request.form.to_dict()

    # ------------------------------------------------------------------ rutas
    @app.get("/health")
    def health():
        ag = estado["agente"]
        modelos = {"texto": bool(ag and ag.chatbot.modelo_texto is not None), "cnn": False, "ocr": False}
        try:
            from src.vision import modelo as vm
            modelos["cnn"] = bool(vm._CACHE)
            from src import multimodal
            modelos["ocr"] = multimodal._OCR is not None
        except Exception:  # noqa: BLE001
            pass
        ok = estado["error_carga"] is None
        return jsonify({"status": "ok" if ok else "degradado", "modelos": modelos, "error_carga": estado["error_carga"],
                        "version": "final-1.0", "uptime_s": round(time.time() - INICIO)}), (200 if ok else 503)

    @app.get("/metrics")
    def metrics():
        return jsonify(metricas.resumen())

    @app.post("/v1/agent")
    def agent():
        d = datos()
        from src.agente.agente import ErrorEntrada

        def ejecutar(ruta):
            try:
                r = obtener_agente().procesar(d.get("texto"), ruta, d.get("contexto") or None, str(d.get("estricto", "")).lower() in ("1", "true", "si", "sí"))
            except ErrorEntrada as e:
                return _error(400, "entrada_invalida", str(e))
            metricas.resultado(r.capa, r.categoria)
            return jsonify({**r.to_dict(), "request_id": g.rid})
        return con_imagen(ejecutar)

    @app.post("/v1/classify/text")
    def classify_text():
        texto = (datos().get("texto") or "").strip()
        if not texto:
            return _error(400, "entrada_invalida", "Falta el campo 'texto'.")
        if len(texto) > 4000:
            return _error(400, "entrada_invalida", "El texto supera 4000 caracteres.")
        from src.nlp.ofuscacion import desofuscar
        ag = obtener_agente()
        ofs = desofuscar(texto)
        res = ag._clasificar(ofs.texto)
        if res is None:
            return _error(503, "modelo_no_disponible", "El clasificador de intenciones no está cargado.")
        et, p, probs = res
        return jsonify({"etiqueta": et, "prob": round(p, 4), "probs": {k: round(v, 4) for k, v in sorted(probs.items(), key=lambda x: -x[1])},
                        "ofuscacion": ofs.tecnicas, "texto_analizado": ofs.texto, "request_id": g.rid})

    @app.post("/v1/classify/image")
    def classify_image():
        def ejecutar(ruta):
            if ruta is None:
                return _error(400, "entrada_invalida", "Falta el archivo 'imagen'.")
            clase, p, probs = obtener_agente().analizador.cnn(ruta)
            return jsonify({"clase": clase, "prob": round(p, 4), "probs": {k: round(v, 4) for k, v in probs.items()}, "request_id": g.rid})
        return con_imagen(ejecutar)

    @app.get("/v1/controls/<path:ident>")
    def control(ident: str):
        from src.nlp.preprocesamiento import normalizar
        r = obtener_agente().chatbot._control_por_id(normalizar(ident))
        if r is None:
            return _error(404, "control_desconocido", "Usa un ID como LLM01, AML.T0051.001 o MEASURE 2.7.")
        return jsonify({"id": ident, "texto": r.texto, "request_id": g.rid})

    return app


if __name__ == "__main__":  # desarrollo local: python -m api.app
    create_app().run(host="0.0.0.0", port=int(os.getenv("PORT", "8080")))
