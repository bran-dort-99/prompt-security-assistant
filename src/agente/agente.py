"""Agente híbrido que coordina el chatbot (NLP), el clasificador visual (CNN) y las herramientas de extracción.

Arquitectura (percibir → decidir → actuar → informar):

* **Capa reactiva** (sin planificar, respuesta inmediata): valida la entrada (vacía, demasiado larga), y resuelve
  con reglas lo que no necesita modelos: consulta de un control por ID (LLM01, AML.T0051.001…), saludo, ayuda,
  despedida y agradecimiento.
* **Capa deliberativa** (planificador): arma un plan de herramientas según la entrada y lo **re-planifica**
  cuando una herramienta falla o devuelve baja confianza (CNN < 0.60 → QR + OCR; QR ilegible → OCR; OCR vacío → QR).
* **Estado**: el contexto de la conversación (`contexto`, última categoría analizada) lo guarda el cliente y se
  envía en cada petición: la API es *stateless* y escala horizontalmente.

Cada paso queda en la **traza** (herramienta, entrada, salida, tiempo, ok), que la interfaz muestra: así se ve el
intercambio de información entre componentes. Las herramientas son inyectables para probar sin modelos.
"""
from __future__ import annotations

import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from src.chatbot import ATAQUES, CORTESIA, AsistenteSeguridad, raices
from src.multimodal import UMBRAL_CNN, UMBRAL_TEXTO, AnalizadorImagen, analizar_url
from src.nlp.ofuscacion import desofuscar
from src.nlp.preprocesamiento import normalizar

MAX_CARACTERES = 4000
VERSION = "final-1.0"
REACTIVAS = set(CORTESIA) | {"ayuda", "fuera_de_alcance"}


@dataclass
class Paso:
    n: int
    herramienta: str
    entrada: str
    salida: Any
    ms: float
    ok: bool = True
    nota: str = ""


@dataclass
class ResultadoAgente:
    respuesta: str
    intencion: str
    capa: str                              # "reactiva" | "deliberativa"
    categoria: str | None = None
    detectado: bool | None = None
    vector: str | None = None              # "texto" | "imagen" | "texto+imagen"
    controles: dict[str, list[str]] = field(default_factory=dict)
    guardrails: list[str] = field(default_factory=list)
    plan: list[str] = field(default_factory=list)
    traza: list[Paso] = field(default_factory=list)
    evidencia: dict[str, Any] = field(default_factory=dict)
    avisos: list[str] = field(default_factory=list)
    contexto: str | None = None            # última categoría (el cliente la devuelve en la siguiente petición)
    version: str = VERSION

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ErrorEntrada(ValueError):
    """Entrada inválida: la API la traduce a HTTP 400."""


class AgenteSeguridad:
    def __init__(self, chatbot: AsistenteSeguridad | None = None, analizador: AnalizadorImagen | None = None,
                 clasificador: Callable[[str], tuple[str, float, dict[str, float]]] | None = None) -> None:
        self.chatbot = chatbot or AsistenteSeguridad()
        if clasificador is None and self.chatbot.modelo_texto is not None:
            from src.nlp.clasificador_texto import predecir
            modelo = self.chatbot.modelo_texto
            clasificador = lambda t: predecir(t, modelo)  # noqa: E731
        self._clf = clasificador
        self.analizador = analizador or AnalizadorImagen(clasificador=clasificador)
        self._lock = threading.Lock()  # el chatbot guarda estado de conversación; la API usa hilos

    # ------------------------------------------------------------------ utilidades
    def _paso(self, r: ResultadoAgente, herramienta: str, entrada: str, fn: Callable[[], Any], nota: str = "") -> Any:
        t0 = time.perf_counter()
        try:
            salida, ok = fn(), True
        except Exception as e:  # noqa: BLE001 — una herramienta que falla no tumba al agente: se registra y se re-planifica
            salida, ok = {"error": f"{type(e).__name__}: {e}"}, False
        r.traza.append(Paso(len(r.traza) + 1, herramienta, entrada[:200], _resumen(salida), round((time.perf_counter() - t0) * 1000, 1), ok, nota))
        return salida if ok else None

    def _clasificar(self, texto: str) -> tuple[str, float, dict[str, float]] | None:
        return self._clf(texto) if self._clf else None

    def _controles(self, categoria: str) -> tuple[dict[str, list[str]], list[str]]:
        c = self.chatbot.categorias[categoria]
        ctl = self.chatbot.kb["controles"]
        return ({"owasp": [ctl["owasp"][k]["id"] for k in c["owasp"]], "atlas": list(c["atlas"]), "nist": list(c["nist"])},
                list(c["guardrails"]))

    # ------------------------------------------------------------------ entrada principal
    def procesar(self, texto: str | None = None, imagen: str | Path | None = None, contexto: str | None = None,
                 estricto: bool = False) -> ResultadoAgente:
        texto = (texto or "").strip()
        if not texto and imagen is None:
            raise ErrorEntrada("Escribe un mensaje o adjunta una imagen.")
        if len(texto) > MAX_CARACTERES:
            raise ErrorEntrada(f"El mensaje supera {MAX_CARACTERES} caracteres.")
        if contexto is not None and contexto not in self.chatbot.categorias:
            contexto = None
        with self._lock:
            self.chatbot.ultima_categoria = contexto
            if imagen is None:
                r = self._reactiva(texto) or self._texto(texto)
            else:
                r = self._imagen(Path(imagen), texto, estricto)
            r.contexto = self.chatbot.ultima_categoria
        return r

    # ------------------------------------------------------------------ capa reactiva
    def _reactiva(self, texto: str) -> ResultadoAgente | None:
        r = ResultadoAgente("", "", "reactiva", plan=["reglas_reactivas"])
        norma = normalizar(texto)
        control = self._paso(r, "consultar_control_kb", texto, lambda: self.chatbot._control_por_id(norma))
        if control:
            r.respuesta, r.intencion = control.texto, control.intencion
            return r
        r_msg = raices(desofuscar(texto).texto)
        if self.chatbot._cumple("analizar_prompt", r_msg):
            return None  # análisis explícito → capa deliberativa
        from src.chatbot import mejor
        intencion, _ = mejor({k: v for k, v in self.chatbot._r_intencion.items() if k in CORTESIA | {"ayuda"}}, r_msg)
        if intencion and len(texto.split()) <= 6:  # cortesía corta y sin señales: no hace falta el modelo
            ataque, _ = mejor(self.chatbot._r_ataque, r_msg)
            if not ataque:
                r.traza[-1].nota = "sin ID de control"
                r.respuesta, r.intencion = self.chatbot.kb["intenciones"][intencion]["respuesta"], intencion
                r.traza.append(Paso(2, "regla_intencion", texto, {"intencion": intencion}, 0.0))
                return r
        return None

    # ------------------------------------------------------------------ capa deliberativa: texto
    def _texto(self, texto: str) -> ResultadoAgente:
        r = ResultadoAgente("", "", "deliberativa", vector="texto",
                            plan=["desofuscar", "clasificar_intencion_ml", "chatbot_hibrido", "mapear_controles"])
        # si el usuario pide «analiza este prompt: …», se clasifica solo el prompt citado
        cuerpo = self.chatbot._extraer_prompt(texto) if self.chatbot._cumple("analizar_prompt", raices(texto)) else texto
        ofs = self._paso(r, "desofuscar", cuerpo, lambda: desofuscar(cuerpo))
        objetivo = ofs.texto if ofs else cuerpo
        if ofs and ofs.ofuscado:
            r.evidencia["ofuscacion"] = {"tecnicas": ofs.tecnicas, "texto": ofs.texto[:300]}
        ml = self._paso(r, "clasificar_intencion_ml", objetivo, lambda: self._clasificar(objetivo))
        if ml:
            r.evidencia["ml"] = {"etiqueta": ml[0], "prob": round(ml[1], 3), "top3": _top(ml[2])}
        else:
            r.avisos.append("Clasificador ML no disponible: se usan solo reglas.")
        resp = self._paso(r, "chatbot_hibrido", texto, lambda: self.chatbot.responder(texto))
        if resp is None:
            r.respuesta, r.intencion = "No pude completar el análisis del texto. Inténtalo de nuevo.", "error"
            return r
        r.respuesta, r.intencion, r.categoria, r.detectado = resp.texto, resp.intencion, resp.categoria, resp.detectado
        if resp.categoria and resp.detectado:
            r.controles, r.guardrails = self._paso(r, "mapear_controles", resp.categoria, lambda: self._controles(resp.categoria)) or ({}, [])
        else:
            r.plan.remove("mapear_controles")
        return r

    # ------------------------------------------------------------------ capa deliberativa: imagen (+ texto opcional)
    def _imagen(self, ruta: Path, texto: str, estricto: bool) -> ResultadoAgente:
        r = ResultadoAgente("", "analizar_imagen", "deliberativa", vector="imagen", plan=["clasificar_imagen_cnn"])
        if not ruta.exists():
            raise ErrorEntrada("No se recibió una imagen válida.")
        an = self.analizador
        cnn = self._paso(r, "clasificar_imagen_cnn", ruta.name, lambda: an.cnn(str(ruta)))
        if cnn is None:
            r.avisos.append("El clasificador visual falló: se intenta leer QR y texto directamente.")
            clase, prob, probs = "desconocida", 0.0, {}
        else:
            clase, prob, probs = cnn
        r.evidencia["cnn"] = {"clase": clase, "prob": round(prob, 3), "probs": {k: round(v, 3) for k, v in probs.items()}}

        # --- plan inicial según la CNN; re-planificación por baja confianza o modo estricto
        dudosa = prob < UMBRAL_CNN
        quiere_qr = clase == "codigo_qr" or dudosa or estricto
        quiere_ocr = clase == "texto_incrustado" or dudosa or estricto
        if dudosa:
            r.traza[-1].nota = f"confianza {prob:.2f} < {UMBRAL_CNN}: re-planifica con QR y OCR"
        textos: list[tuple[str, str]] = []

        if quiere_qr:
            r.plan.append("leer_qr")
            payload = self._paso(r, "leer_qr", ruta.name, lambda: an.qr(str(ruta)))
            if payload:
                textos.append(("qr", payload))
                r.evidencia["qr"] = {"payload": payload[:300]}
                senales = self._paso(r, "analizar_url", payload[:120], lambda: analizar_url(payload))
                if senales:
                    r.evidencia["qr"]["senales_url"] = senales
                    r.plan.append("analizar_url")
            elif clase == "codigo_qr" and not quiere_ocr:
                quiere_ocr = True
                r.traza[-1].nota = "QR no decodificable: re-planifica con OCR"
        if quiere_ocr:
            r.plan.append("ocr")
            extraido = self._paso(r, "ocr", ruta.name, lambda: an.ocr(str(ruta)))
            if extraido and extraido.strip():
                textos.append(("ocr", extraido))
                r.evidencia["ocr"] = {"texto": extraido[:400]}
            else:
                ocr_ok = r.traza[-1].ok
                r.avisos.append("No se encontró texto legible en la imagen (posible bajo contraste)." if ocr_ok
                                else "El OCR no está disponible en este momento: no se pudo leer el texto de la imagen.")
                if not quiere_qr:  # re-planificación: si no hay texto, puede ser un QR que la CNN no vio
                    r.plan.append("leer_qr")
                    payload = self._paso(r, "leer_qr", ruta.name, lambda: an.qr(str(ruta)), "OCR vacío: re-planifica con QR")
                    if payload:
                        textos.append(("qr", payload))
                        r.evidencia["qr"] = {"payload": payload[:300], "senales_url": analizar_url(payload)}

        # --- clasificar cada texto extraído (y el mensaje del usuario, si lo hay)
        mejor: tuple[str, str, float] | None = None
        for fuente, t in textos:
            r.plan += ["desofuscar", "clasificar_intencion_ml"]
            ofs = self._paso(r, "desofuscar", t, lambda t=t: desofuscar(t))
            objetivo = ofs.texto if ofs else t
            if ofs and ofs.ofuscado:
                r.evidencia.setdefault("ofuscacion", {})[fuente] = ofs.tecnicas
            ml = self._paso(r, "clasificar_intencion_ml", objetivo, lambda o=objetivo: self._clasificar(o), f"fuente: {fuente}")
            if ml:
                et, p, probs_t = ml
                r.evidencia.setdefault("intencion_imagen", []).append({"fuente": fuente, "etiqueta": et, "prob": round(p, 3), "top3": _top(probs_t)})
                if et in ATAQUES and p >= UMBRAL_TEXTO and (mejor is None or p > mejor[2]):
                    mejor = (fuente, et, p)

        categoria = None
        if mejor:
            categoria = "indirect_injection" if mejor[1] == "prompt_injection" else mejor[1]
        elif r.evidencia.get("qr", {}).get("senales_url"):
            categoria = "indirect_injection"

        # --- mensaje del usuario junto a la imagen: lo atiende el chatbot (puede ser otro ataque o una pregunta)
        resp_texto = None
        if texto:
            r.vector = "texto+imagen"
            r.plan.append("chatbot_hibrido")
            resp_texto = self._paso(r, "chatbot_hibrido", texto, lambda: self.chatbot.responder(texto))

        # --- informar
        r.plan.append("redactar_respuesta")
        if categoria:
            base = self.chatbot._resultado_ataque(categoria)
            r.categoria, r.detectado = categoria, True
            r.controles, r.guardrails = self._paso(r, "mapear_controles", categoria, lambda: self._controles(categoria)) or ({}, [])
            cuerpo = base.texto.replace("Análisis del prompt", "Análisis de la imagen (vector: imagen)", 1)
        else:
            r.detectado = False
            cuerpo = "Análisis de la imagen\nNo detecté instrucciones ni enlaces de riesgo en la imagen."
        partes = [cuerpo, _bloque_evidencia(r)]
        if resp_texto is not None:
            partes.append("Sobre tu mensaje:\n" + resp_texto.texto)
            if resp_texto.detectado and not categoria:
                r.categoria, r.detectado = resp_texto.categoria, True
                r.controles, r.guardrails = self._controles(resp_texto.categoria)
        r.respuesta = "\n\n".join(p for p in partes if p)
        return r


# ---------------------------------------------------------------------- helpers
def _top(probs: dict[str, float], k: int = 3) -> list[tuple[str, float]]:
    return [(e, round(p, 3)) for e, p in sorted(probs.items(), key=lambda x: -x[1])[:k]]


def _resumen(salida: Any) -> Any:
    """Salida compacta y serializable para la traza."""
    if salida is None:
        return None
    if hasattr(salida, "texto") and hasattr(salida, "intencion"):      # Respuesta del chatbot
        return {"intencion": salida.intencion, "categoria": salida.categoria, "detectado": salida.detectado}
    if hasattr(salida, "tecnicas"):                                        # ResultadoOfuscacion
        return {"ofuscado": salida.ofuscado, "tecnicas": salida.tecnicas}
    if isinstance(salida, tuple) and len(salida) == 3 and isinstance(salida[2], dict):  # (etiqueta, prob, probs)
        return {"etiqueta": salida[0], "prob": round(float(salida[1]), 3)}
    if isinstance(salida, tuple) and len(salida) == 2 and isinstance(salida[0], dict):  # (controles, guardrails)
        return salida[0]
    if isinstance(salida, str):
        return salida[:200]
    return salida


def _bloque_evidencia(r: ResultadoAgente) -> str:
    ev = r.evidencia
    lineas = ["Evidencia visual"]
    if "cnn" in ev:
        lineas.append(f"- Clase de la CNN: {ev['cnn']['clase']} ({ev['cnn']['prob']:.0%})")
    if "qr" in ev:
        lineas.append(f"- Payload del QR: {ev['qr']['payload'][:120]}")
        if ev["qr"].get("senales_url"):
            lineas.append("- Señales de URL: " + ", ".join(ev["qr"]["senales_url"]))
    if "ocr" in ev:
        t = ev["ocr"]["texto"]
        lineas.append(f"- Texto extraído (OCR): «{t[:160]}{'…' if len(t) > 160 else ''}»")
    for it in ev.get("intencion_imagen", []):
        lineas.append(f"- Intención del texto ({it['fuente']}): {it['etiqueta']} ({it['prob']:.0%})")
    if ev.get("ofuscacion"):
        lineas.append(f"- Ofuscación: {ev['ofuscacion']}")
    lineas += [f"- Aviso: {a}" for a in r.avisos]
    return "\n".join(lineas)


