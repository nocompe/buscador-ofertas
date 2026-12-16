"""Buscador diario de ofertas de prácticas y puestos junior, con bot de Telegram abierto.

- `python buscar.py`: revisa suscripciones, busca en Computrabajo y Remotive, la IA
  (Gemini) puntúa las ofertas nuevas y envía las de 70+ a todos los suscritos.
- `python buscar.py suscripciones`: solo atiende /start y /stop del bot.

Estado en el repo: vistas.json (ofertas ya vistas), ofertas.csv (enviadas),
suscriptores.json (quién recibe y hasta qué mensaje del bot se leyó).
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

PERFIL = """Eres un reclutador de TI en Lima, Perú. Evalúas qué tan bien encaja cada oferta de trabajo con este perfil buscado.

PERFIL: estudiante de Ingeniería de Sistemas en Lima (vive en Ate), con algo de experiencia como desarrollador en un ERP con Laravel y en apps móviles con Flutter.
Tecnologías: PHP, Laravel, MySQL, JavaScript, HTML/CSS, Flutter, Dart, Firebase, Git/GitHub, integración de APIs e IA.
Busca: prácticas preprofesionales o puesto junior en desarrollo de software, soporte o sistemas. En Lima (presencial o híbrido) o 100% remoto.

PUNTAJE (0-100):
- 85-100: práctica o junior de desarrollo en Lima o remoto, y pide tecnologías del perfil.
- 70-84: práctica o junior de TI/sistemas razonable aunque pida otras tecnologías.
- 50-69: relacionado pero con dudas (piden algo de experiencia, otra ciudad, poca información).
- Menos de 50: senior, más de 2 años de experiencia, otra carrera, fuera de Perú sin remoto, o que no es una oferta.

REGLAS:
- Devuelve solo los elementos con puntaje de 50 o más.
- Copia la url exactamente como viene. No inventes empresa, ubicación ni tecnologías: si no se sabe, deja el texto vacío.
- motivo: una frase corta en español que describa la oferta (qué puesto es, qué piden, modalidad o sueldo si se sabe). No hables del candidato.
- Si ninguna sirve, devuelve una lista vacía."""

BIENVENIDA = (
    "<b>👋 ¡Listo, ya estás suscrito!</b>\n\n"
    "Cada mañana te llegarán ofertas de <b>prácticas y puestos junior de sistemas y desarrollo</b> en Lima "
    "(y algunas remotas), elegidas por una IA entre las publicadas en Computrabajo y Remotive.\n\n"
    "Si un día no hay ofertas buenas nuevas, no te llega mensaje.\n"
    "Para dejar de recibirlas, escribe /stop."
)
DESPEDIDA = "Listo, ya no recibirás más ofertas. Si quieres volver, escribe /start."
AYUDA = "Soy un bot que envía ofertas de prácticas y empleos junior de sistemas cada mañana.\n\n/start para suscribirte\n/stop para darte de baja"

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"
AQUI = os.path.dirname(os.path.abspath(__file__))
ARCHIVO_VISTAS = os.path.join(AQUI, "vistas.json")
ARCHIVO_HISTORIAL = os.path.join(AQUI, "ofertas.csv")
ARCHIVO_SUSCRIPTORES = os.path.join(AQUI, "suscriptores.json")
LIMA = timezone(timedelta(hours=-5))
CAMPOS_CSV = ["fecha", "puntaje", "titulo", "empresa", "ubicacion", "modalidad", "motivo", "url", "estado"]


# ---------- utilidades ----------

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
        except urllib.error.HTTPError as e:
            if 400 <= e.code < 500 and e.code != 429:
                raise
            print(f"  ! {url.split('?')[0][:60]} intento {intento}: {e}")
        except (urllib.error.URLError, TimeoutError) as e:
            print(f"  ! {url.split('?')[0][:60]} intento {intento}: {e}")
        if intento == intentos:
            raise RuntimeError(f"No se pudo leer {url.split('?')[0][:60]}")
        time.sleep(3 * intento)


def leer_json(ruta, defecto):
    return json.load(open(ruta, encoding="utf-8")) if os.path.exists(ruta) else defecto


def guardar_json(ruta, datos):
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=1)


def texto(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def buscar(patron, s):
    m = re.search(patron, s, re.S)
    return texto(m.group(1)) if m else ""


# ---------- Telegram ----------

class Bot:
    def __init__(self, token):
        self.base = f"https://api.telegram.org/bot{token}/"

    def llamar(self, metodo, datos):
        return json.loads(pedir(self.base + metodo, datos))

    def enviar(self, chat_id, texto_html):
        """Devuelve False si el usuario bloqueó el bot o el chat ya no existe."""
        try:
            self.llamar("sendMessage", {"chat_id": chat_id, "text": texto_html, "parse_mode": "HTML",
                                        "disable_web_page_preview": True})
            return True
        except urllib.error.HTTPError as e:
            if e.code in (400, 403):
                print(f"  ! chat {chat_id} no disponible ({e.code}), se da de baja")
                return False
            raise


def cargar_suscriptores(dueno):
    estado = leer_json(ARCHIVO_SUSCRIPTORES, {"offset": 0, "chats": {}})
    if dueno and dueno not in estado["chats"]:
        estado["chats"][dueno] = {"nombre": "dueño", "desde": datetime.now(LIMA).strftime("%Y-%m-%d")}
    return estado


def atender_suscripciones(bot, estado, dueno):
    """Lee los mensajes nuevos del bot y procesa /start y /stop."""
    respuesta = bot.llamar("getUpdates", {"offset": estado["offset"], "timeout": 0, "allowed_updates": ["message"]})
    nuevos = 0
    for u in respuesta.get("result", []):
        estado["offset"] = u["update_id"] + 1
        m = u.get("message") or {}
        chat = m.get("chat") or {}
        if chat.get("type") != "private":
            continue
        chat_id = str(chat["id"])
        comando = (m.get("text") or "").strip().split()[0].split("@")[0].lower() if m.get("text") else ""
        if comando == "/start":
            ya_estaba = chat_id in estado["chats"]
            estado["chats"][chat_id] = {"nombre": chat.get("first_name", ""),
                                        "desde": datetime.now(LIMA).strftime("%Y-%m-%d")}
            bot.enviar(chat_id, BIENVENIDA)
            if not ya_estaba:
                nuevos += 1
                ultimas = ultimas_ofertas()
                if ultimas:
                    for msg in armar_mensajes(ultimas, "<b>📌 Mientras tanto, estas son las últimas ofertas encontradas:</b>"):
                        bot.enviar(chat_id, msg)
        elif comando in ("/stop", "/baja"):
            if chat_id != dueno:
                estado["chats"].pop(chat_id, None)
            bot.enviar(chat_id, DESPEDIDA)
        else:
            bot.enviar(chat_id, AYUDA)
    print(f"Suscriptores: {len(estado['chats'])} ({nuevos} nuevos)")
    return estado


def enviar_a_todos(bot, estado, mensajes, dueno):
    enviados = 0
    for chat_id in list(estado["chats"]):
        ok = all(bot.enviar(chat_id, m) for m in mensajes)
        if ok:
            enviados += 1
        elif chat_id != dueno:
            estado["chats"].pop(chat_id, None)
        time.sleep(0.05)
    print(f"Resumen enviado a {enviados} personas")


# ---------- fuentes ----------

def computrabajo():
    ofertas = []
    for pagina in PAGINAS_COMPUTRABAJO:
        try:
            contenido = pedir(pagina)
        except Exception as e:
            print(f"  ! {pagina}: {e}")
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
    except Exception as e:
        print(f"  ! Remotive: {e}")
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


# ---------- IA ----------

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


# ---------- mensajes e historial ----------

def armar_mensajes(ofertas, encabezado):
    e = lambda s: html.escape(str(s or ""), quote=True)
    util = lambda x: x and str(x).strip().lower() != "no indica"
    mensajes, actual = [], encabezado
    for i, o in enumerate(ofertas, 1):
        datos = " · ".join(str(x) for x in (o.get("empresa"), o.get("ubicacion"), o.get("modalidad")) if util(x))
        bloque = f"\n\n<b>{i}. {e(o['titulo'])}</b>\n"
        bloque += (e(datos) + "\n" if datos else "")
        detalle = o.get("motivo") or o.get("descripcion")
        bloque += (e(detalle) + "\n" if detalle else "")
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
            w.writerow(CAMPOS_CSV)
        fecha = datetime.now(LIMA).strftime("%Y-%m-%d")
        for o in ofertas:
            w.writerow([fecha, o.get("puntaje", ""), o.get("titulo", ""), o.get("empresa", ""), o.get("ubicacion", ""),
                        o.get("modalidad", ""), o.get("motivo", ""), o["url"], "nuevo"])


def ultimas_ofertas(maximo=15):
    if not os.path.exists(ARCHIVO_HISTORIAL):
        return []
    filas = list(csv.DictReader(open(ARCHIVO_HISTORIAL, encoding="utf-8")))
    if not filas:
        return []
    ultima_fecha = max(f["fecha"] for f in filas)
    return [f for f in filas if f["fecha"] == ultima_fecha][:maximo]


# ---------- principal ----------

def main():
    token = os.environ.get("TELEGRAM_TOKEN", "")
    dueno = os.environ.get("TELEGRAM_CHAT_ID", "")
    clave_ia = os.environ.get("GEMINI_API_KEY", "")
    prueba = os.environ.get("PRUEBA") == "1"
    solo_suscripciones = len(sys.argv) > 1 and sys.argv[1] == "suscripciones"

    bot = Bot(token) if token else None
    estado = cargar_suscriptores(dueno)
    if bot and not prueba:
        estado = atender_suscripciones(bot, estado, dueno)
        guardar_json(ARCHIVO_SUSCRIPTORES, estado)
    if solo_suscripciones:
        return

    vistas = leer_json(ARCHIVO_VISTAS, [])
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

    if not clave_ia:
        sys.exit("Falta GEMINI_API_KEY")
    evaluadas = evaluar_con_ia(candidatas, clave_ia)
    buenas = sorted((o for o in evaluadas if float(o.get("puntaje", 0)) >= PUNTAJE_MINIMO),
                    key=lambda o: -float(o["puntaje"]))
    print(f"La IA devolvió {len(evaluadas)}; con {PUNTAJE_MINIMO}+ puntos: {len(buenas)}")

    if prueba:
        for o in buenas[:10]:
            print(" -", o.get("puntaje", ""), o["titulo"], "|", o.get("empresa", ""), "|", o.get("motivo", ""))
        print("PRUEBA=1: no se envía nada ni se guarda el historial")
        return

    if buenas:
        hoy = datetime.now(LIMA).strftime("%d/%m/%Y")
        encabezado = f"<b>💼 {len(buenas)} ofertas de prácticas y junior TI · {hoy}</b>"
        enviar_a_todos(bot, estado, armar_mensajes(buenas, encabezado), dueno)
        guardar_historial(buenas)
        guardar_json(ARCHIVO_SUSCRIPTORES, estado)

    guardar_json(ARCHIVO_VISTAS, (vistas + [o["url"] for o in candidatas])[-MAXIMO_VISTAS:])


if __name__ == "__main__":
    main()
