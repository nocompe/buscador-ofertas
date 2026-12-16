"""Buscador diario de ofertas de prácticas y puestos junior.

Busca en Computrabajo y Remotive, quita las ofertas ya vistas, la IA (Gemini)
las puntúa contra el perfil y envía por Telegram las de 70 puntos o más.
Las ofertas vistas se guardan en vistas.json y las enviadas en ofertas.csv.
"""
import csv
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

PAGINAS_COMPUTRABAJO = [
    "https://pe.computrabajo.com/trabajo-de-practicante-de-sistemas-en-lima",
    "https://pe.computrabajo.com/trabajo-de-practicante-desarrollador",
    "https://pe.computrabajo.com/trabajo-de-desarrollador-junior-en-lima",
]
REMOTIVE = "https://remotive.com/api/remote-jobs?category=software-development&search=junior&limit=50"
ZONAS_REMOTAS = re.compile(r"worldwide|anywhere|latam|latin america|americas|south america|peru|perú", re.I)

PUNTAJE_MINIMO = 70
MAXIMO_PARA_IA = 80
MAXIMO_VISTAS = 5000

PERFIL = """Eres un reclutador de TI en Lima, Perú. Evalúas qué tan bien encaja cada oferta de trabajo con este candidato.

CANDIDATO: Marco Gonzales, estudiante de Ingeniería de Sistemas en la UTP (desde 2023), vive en Ate, Lima.
Experiencia: desarrollador en Eless Group (sep 2025 - feb 2026) en un ERP con Laravel, incluido un módulo de asistencia con lector de huella Hikvision; apps móviles propias en Flutter publicadas en Google Play; atención al cliente en Cineplanet.
Tecnologías: PHP, Laravel, MySQL, JavaScript, HTML/CSS, Flutter, Dart, Firebase, Git/GitHub, integración de APIs e IA (Gemini).
Busca: prácticas preprofesionales o puesto junior en desarrollo de software, soporte o sistemas. En Lima (presencial o híbrido) o 100% remoto.

PUNTAJE (0-100):
- 85-100: práctica o junior de desarrollo en Lima o remoto, y pide tecnologías que el candidato ya usa.
- 70-84: práctica o junior de TI/sistemas razonable para él aunque pida otras tecnologías.
- 50-69: relacionado pero con dudas (piden algo de experiencia, otra ciudad, poca información).
- Menos de 50: senior, más de 2 años de experiencia, otra carrera, fuera de Perú sin remoto, o que no es una oferta.

REGLAS:
- Devuelve solo los elementos con puntaje de 50 o más.
- Copia la url exactamente como viene. No inventes empresa, ubicación ni tecnologías: si no se sabe, deja el texto vacío.
- motivo: una frase corta en español explicando por qué encaja o qué falta.
- Si ninguna sirve, devuelve una lista vacía."""

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"
AQUI = os.path.dirname(os.path.abspath(__file__))
ARCHIVO_VISTAS = os.path.join(AQUI, "vistas.json")
ARCHIVO_HISTORIAL = os.path.join(AQUI, "ofertas.csv")
LIMA = timezone(timedelta(hours=-5))


def pedir(url, datos=None, cabeceras=None, intentos=3):
    cab = {"User-Agent": UA, "Accept-Language": "es-PE,es;q=0.9"}
    cab.update(cabeceras or {})
    cuerpo = json.dumps(datos).encode() if datos is not None else None
    if cuerpo is not None:
        cab["Content-Type"] = "application/json"
    for intento in range(1, intentos + 1):
        try:
            req = urllib.request.Request(url, data=cuerpo, headers=cab)
            with urllib.request.urlopen(req, timeout=90) as r:
                return r.read().decode("utf-8", errors="replace")
        except (urllib.error.URLError, TimeoutError) as e:
            detalle = e.read().decode(errors="replace")[:300] if isinstance(e, urllib.error.HTTPError) else ""
            print(f"  ! {url.split('?')[0]} intento {intento}: {e} {detalle}")
            if intento == intentos:
                raise
            time.sleep(3 * intento)


def texto(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def buscar(patron, s):
    m = re.search(patron, s, re.S)
    return texto(m.group(1)) if m else ""


def computrabajo():
    ofertas = []
    for pagina in PAGINAS_COMPUTRABAJO:
        try:
            contenido = pedir(pagina)
        except Exception:
            continue
        for bloque in contenido.split('<article class="box_offer')[1:]:
            a = re.search(r'<a[^>]*class="js-o-link[^"]*"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', bloque, re.S)
            if not a:
                continue
            sueldo = buscar(r'i_salary"></span>(.*?)</span>', bloque)
            fecha = buscar(r'<p class="fs13 fc_aux mt15">(.*?)</p>', bloque)
            ofertas.append({
                "url": "https://pe.computrabajo.com" + a.group(1).split("#")[0],
                "titulo": texto(a.group(2)),
                "empresa": buscar(r"offer-grid-article-company-url[^>]*>(.*?)</a>", bloque),
                "ubicacion": buscar(r'<p class="fs16 fc_base mt5">\s*<span class="mr10">(.*?)</span>', bloque),
                "descripcion": " · ".join(x for x in (sueldo, fecha) if x),
            })
        time.sleep(2)
    print(f"Computrabajo: {len(ofertas)} ofertas")
    return ofertas


def remotive():
    try:
        datos = json.loads(pedir(REMOTIVE))
    except Exception:
        return []
    ofertas = [{
        "url": j["url"],
        "titulo": j.get("title", ""),
        "empresa": j.get("company_name", ""),
        "ubicacion": "Remoto: " + j.get("candidate_required_location", ""),
        "descripcion": texto(j.get("description", ""))[:300],
    } for j in datos.get("jobs", []) if ZONAS_REMOTAS.search(j.get("candidate_required_location", ""))]
    print(f"Remotive: {len(ofertas)} ofertas")
    return ofertas


def evaluar_con_ia(ofertas, clave):
    modelo = os.environ.get("GEMINI_MODEL", "gemini-flash-latest")
    esquema = {
        "type": "OBJECT",
        "properties": {"ofertas": {"type": "ARRAY", "items": {
            "type": "OBJECT",
            "properties": {
                "url": {"type": "STRING"}, "titulo": {"type": "STRING"}, "empresa": {"type": "STRING"},
                "ubicacion": {"type": "STRING"},
                "modalidad": {"type": "STRING", "enum": ["presencial", "híbrido", "remoto", "no indica"]},
                "puntaje": {"type": "NUMBER"}, "tecnologias": {"type": "STRING"}, "motivo": {"type": "STRING"},
            },
            "required": ["url", "titulo", "puntaje", "motivo"],
        }}},
        "required": ["ofertas"],
    }
    cuerpo = {
        "systemInstruction": {"parts": [{"text": PERFIL}]},
        "contents": [{"role": "user", "parts": [{"text":
            f"Evalúa estas ofertas encontradas hoy ({len(ofertas)} en total):\n\n" + json.dumps(ofertas, ensure_ascii=False)}]}],
        "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json", "responseSchema": esquema},
    }
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent"
    respuesta = json.loads(pedir(url, cuerpo, {"x-goog-api-key": clave}))
    partes = respuesta["candidates"][0]["content"]["parts"]
    return json.loads("".join(p.get("text", "") for p in partes))["ofertas"]


def enviar_telegram(mensajes, token, chat_id):
    for m in mensajes:
        pedir(f"https://api.telegram.org/bot{token}/sendMessage", {
            "chat_id": chat_id, "text": m, "parse_mode": "HTML", "disable_web_page_preview": True,
        })


def armar_mensajes(ofertas, con_ia):
    e = lambda s: html.escape(str(s or ""), quote=True)
    util = lambda x: x and str(x).strip().lower() != "no indica"
    hoy = datetime.now(LIMA).strftime("%d/%m/%Y")
    titulo = f"<b>💼 {len(ofertas)} ofertas para ti · {hoy}</b>"
    if not con_ia:
        titulo += "\n<i>(sin IA: falta la clave de Gemini, van todas las nuevas)</i>"
    mensajes, actual = [], titulo
    for i, o in enumerate(ofertas, 1):
        datos = " · ".join(str(x) for x in (o.get("empresa"), o.get("ubicacion"), o.get("modalidad")) if util(x))
        puntaje = f" ({o['puntaje']}/100)" if con_ia else ""
        bloque = f"\n\n<b>{i}. {e(o['titulo'])}</b>{puntaje}\n"
        bloque += (e(datos) + "\n" if datos else "")
        bloque += (e(o.get("motivo")) + "\n" if o.get("motivo") else (e(o.get("descripcion")) + "\n" if o.get("descripcion") else ""))
        bloque += f'<a href="{e(o["url"])}">Ver oferta</a>'
        if len(actual) + len(bloque) > 3900:
            mensajes.append(actual)
            actual = bloque.lstrip()
        else:
            actual += bloque
    mensajes.append(actual)
    return mensajes


def guardar_historial(ofertas):
    nuevo = not os.path.exists(ARCHIVO_HISTORIAL)
    with open(ARCHIVO_HISTORIAL, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if nuevo:
            w.writerow(["fecha", "puntaje", "titulo", "empresa", "ubicacion", "modalidad", "motivo", "url", "estado"])
        fecha = datetime.now(LIMA).strftime("%Y-%m-%d")
        for o in ofertas:
            w.writerow([fecha, o.get("puntaje", ""), o.get("titulo", ""), o.get("empresa", ""), o.get("ubicacion", ""),
                        o.get("modalidad", ""), o.get("motivo", ""), o["url"], "nuevo"])


def main():
    token = os.environ.get("TELEGRAM_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
    clave_ia = os.environ.get("GEMINI_API_KEY", "")
    prueba = os.environ.get("PRUEBA") == "1"

    vistas = json.load(open(ARCHIVO_VISTAS, encoding="utf-8")) if os.path.exists(ARCHIVO_VISTAS) else []
    ya_vistas = set(vistas)

    candidatas, urls = [], set()
    for o in computrabajo() + remotive():
        if o["url"] not in urls and o["url"] not in ya_vistas:
            urls.add(o["url"])
            candidatas.append(o)
    candidatas = candidatas[:MAXIMO_PARA_IA]
    print(f"Nuevas para revisar: {len(candidatas)}")
    if not candidatas:
        return

    if clave_ia:
        evaluadas = evaluar_con_ia(candidatas, clave_ia)
        buenas = sorted((o for o in evaluadas if float(o.get("puntaje", 0)) >= PUNTAJE_MINIMO),
                        key=lambda o: -float(o["puntaje"]))
        print(f"La IA devolvió {len(evaluadas)}; con {PUNTAJE_MINIMO}+ puntos: {len(buenas)}")
    else:
        print("Sin GEMINI_API_KEY: se envían todas las nuevas sin puntaje")
        buenas = candidatas

    if prueba:
        for o in buenas[:10]:
            print(" -", o.get("puntaje", ""), o["titulo"], "|", o.get("empresa", ""), "|", o["url"])
        print("PRUEBA=1: no se envía nada ni se guarda el historial")
        return

    if buenas:
        if not (token and chat_id):
            sys.exit("Faltan TELEGRAM_TOKEN o TELEGRAM_CHAT_ID")
        enviar_telegram(armar_mensajes(buenas, bool(clave_ia)), token, chat_id)
        guardar_historial(buenas)
        print(f"Enviadas {len(buenas)} ofertas por Telegram")

    vistas = (vistas + [o["url"] for o in candidatas])[-MAXIMO_VISTAS:]
    with open(ARCHIVO_VISTAS, "w", encoding="utf-8") as f:
        json.dump(vistas, f, ensure_ascii=False, indent=0)


if __name__ == "__main__":
    main()
