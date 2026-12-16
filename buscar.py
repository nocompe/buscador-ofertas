"""Buscador diario de prácticas de sistemas y desarrollo, con bot de Telegram abierto.

- `python buscar.py`: atiende /start y /stop, busca prácticas en Computrabajo, Bumeran,
  Get on Board y Trabajando.pe, lee cada oferta nueva, la IA (Gemini) la resume y
  puntúa, y envía las de 70+ a todos. Bumeran necesita `pip install playwright` y un
  Chromium (el de Playwright o el Chrome instalado); sin eso se salta esa fuente.
- `python buscar.py suscripciones`: solo atiende /start y /stop del bot (modo sin Worker).
- `python buscar.py publicar`: solo sube al Worker las prácticas de los últimos 7 días.

Variables útiles para probar: PRUEBA=1 (no envía ni guarda), SOLO_DUENO=1 (envía
solo al dueño y no guarda nada).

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
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

PAGINAS_COMPUTRABAJO = [
    "https://pe.computrabajo.com/trabajo-de-practicante-de-sistemas-en-lima",
    "https://pe.computrabajo.com/trabajo-de-practicante-de-sistemas-en-lima?p=2",
    "https://pe.computrabajo.com/trabajo-de-practicante-desarrollador",
    "https://pe.computrabajo.com/trabajo-de-practicante-de-desarrollo-de-software-en-lima",
    "https://pe.computrabajo.com/trabajo-de-practicante-de-programacion",
    "https://pe.computrabajo.com/trabajo-de-practicante-de-ti-en-lima",
    "https://pe.computrabajo.com/trabajo-de-practicante-ingenieria-de-sistemas",
]
# Bumeran arma sus páginas con JavaScript: la lista sale de su sitemap y cada oferta se abre con un navegador.
SITEMAP_BUMERAN = "https://www.bumeran.com.pe/sitemap_avisos_bum.xml"
MAXIMO_BUMERAN = 25
BUSQUEDAS_GETONBRD = ["practicante", "práctica", "trainee", "intern"]
BUSQUEDAS_TRABAJANDO = ["practicante sistemas", "practicante desarrollo", "practicante informatica",
                        "practicante software", "practicante soporte"]

ES_PRACTICA = re.compile(r"practicante|pr[áa]ctica|pasante|trainee|\bintern\b|internship|becari|fresh graduate|reci[ée]n egresad", re.I)
ES_TI = re.compile(r"sistem|software|desarroll|program|inform[áa]t|tecnolog|\bti\b|t\.i|\bit\b|datos|data|web|soporte|"
                   r"redes|computaci|automatiz|ciber|seguridad de la informaci|full ?stack|front|back|m[óo]vil|qa\b|"
                   r"analista|base de datos|sql|python|java|php|cloud|devops|bi\b|power bi", re.I)
# Más estricto, para Bumeran: ahí solo hay la URL (trae también el nombre de la empresa) y salen todas las carreras.
TI_CLARO = re.compile(r"sistemas|software|desarrollador|desarrollo (de )?(software|web|aplicaciones|ti)|programaci|programador|"
                      r"inform[áa]tic|\bti\b|\btic\b|\bdatos\b|\bdata\b|\bweb\b|soporte t[ée]cnico|soporte (de )?ti|mesa de ayuda|"
                      r"helpdesk|redes(?! sociales)|ciberseg|full ?stack|front ?end|back ?end|devops|cloud|\bqa\b|power bi|"
                      r"business intelligence|\bbi\b|computaci|telecomunicaciones|inteligencia artificial|\bia\b|automatizaci|"
                      r"analytics|python|java|sql", re.I)
OTRA_CARRERA = re.compile(r"contab|financ|administraci[óo]n|hse|sst|seguridad y salud|\biso\b|gesti[óo]n de calidad|"
                          r"ventas|comercial|marketing|recursos humanos|rr\.?\s?hh|legal|derecho|enfermer|psicolog|"
                          r"industrial|civil|ambiental|minas|mec[áa]nic|el[ée]ctric|log[íi]stic|almac[ée]n|textil|"
                          r"producci[óo]n|arquitect|dise[ñn]o gr[áa]fico|comunicaci", re.I)

PUNTAJE_MINIMO = 70
MAXIMO_A_LEER = 60
MAXIMO_TARJETAS = 10
MAXIMO_VISTAS = 6000

PERFIL = """Eres un orientador de prácticas profesionales de TI en Lima, Perú. Recibes convocatorias publicadas en bolsas de empleo (Computrabajo, Bumeran, Get on Board, Trabajando.pe) y debes evaluarlas para estudiantes y recién egresados de Ingeniería de Sistemas, Informática, Software y carreras afines que buscan PRÁCTICAS (preprofesionales o profesionales) en Lima o remoto.

PUNTAJE (0-100):
- 90-100: práctica de desarrollo de software, web, móvil, datos, IA o automatización, en Lima o remoto.
- 75-89: práctica de TI: soporte, redes, infraestructura, sistemas, BI, QA, ciberseguridad.
- 60-74: práctica donde TI es solo una parte (por ejemplo administración y sistemas), o con requisitos dudosos.
- Menos de 60: no es una práctica (empleo regular o junior con experiencia obligatoria), es para otra carrera (industrial, contabilidad, HSE, ISO, administración, etc.) o es fuera de Lima sin opción remota.

CÓMO LLENAR LOS CAMPOS (en español, claro y breve):
- titulo: el nombre del puesto bien escrito (mayúsculas normales, sin el distrito).
- empresa: el nombre comercial corto (por ejemplo "SONDA", no la razón social completa). Si es confidencial, "Empresa confidencial".
- ubicacion: distrito y ciudad, por ejemplo "San Isidro, Lima".
- modalidad: presencial, híbrido, remoto o no indica.
- tipo_practica: preprofesional (estudiantes), profesional (egresados) o no indica.
- sueldo: como "S/ 1,300 al mes"; vacío si no se indica.
- horario: por ejemplo "L-V 8am-5pm" o "Medio tiempo"; vacío si no se indica.
- resumen: 1 o 2 frases sobre qué hará el practicante.
- tecnologias: hasta 6 herramientas o lenguajes concretos que piden, separados por coma; vacío si no mencionan.
- requisitos: 1 frase con lo clave (ciclo o grado, carrera, disponibilidad).
- No inventes datos: si algo no aparece, déjalo vacío.
- Usa toda la escala: no repitas el mismo puntaje en todas; diferencia según qué tan de desarrollo/TI es la práctica y qué tan clara es la oferta.\n- Copia la url exactamente como viene. Devuelve todas las ofertas recibidas, cada una con su puntaje."""

BIENVENIDA = (
    "👋 <b>¡Hola! Ya estás suscrito</b>\n\n"
    "Cada mañana te llegarán <b>prácticas de sistemas, desarrollo y TI en Lima</b>, elegidas por una IA "
    "entre las nuevas de Computrabajo, Bumeran y otras bolsas, con sueldo, requisitos y un botón para postular.\n\n"
    "📭 Si un día no hay prácticas buenas nuevas, no te llega mensaje.\n"
    "✋ Para dejar de recibirlas escribe /stop."
)
DESPEDIDA = "Listo, ya no recibirás más prácticas. Si quieres volver, escribe /start. 👋"
AYUDA = ("🤖 Envío cada mañana prácticas de sistemas, desarrollo y TI en Lima.\n\n"
         "/start para suscribirte\n/stop para darte de baja")

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"
AQUI = os.path.dirname(os.path.abspath(__file__))
ARCHIVO_VISTAS = os.path.join(AQUI, "vistas.json")
ARCHIVO_HISTORIAL = os.path.join(AQUI, "ofertas.csv")
ARCHIVO_SUSCRIPTORES = os.path.join(AQUI, "suscriptores.json")
LIMA = timezone(timedelta(hours=-5))
CAMPOS_CSV = ["fecha", "puntaje", "titulo", "empresa", "ubicacion", "modalidad", "tipo_practica", "sueldo",
              "horario", "resumen", "tecnologias", "requisitos", "publicada", "fuente", "url", "estado"]
MESES = ["", "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
         "octubre", "noviembre", "diciembre"]


# ---------- utilidades ----------

def pedir(url, datos=None, cabeceras=None, intentos=3, espera=120, metodo=None):
    cab = {"User-Agent": UA, "Accept-Language": "es-PE,es;q=0.9"}
    cab.update(cabeceras or {})
    cuerpo = json.dumps(datos).encode() if datos is not None else None
    if cuerpo is not None:
        cab["Content-Type"] = "application/json"
    for intento in range(1, intentos + 1):
        try:
            req = urllib.request.Request(url, data=cuerpo, headers=cab, method=metodo)
            with urllib.request.urlopen(req, timeout=espera) as r:
                return r.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            if 400 <= e.code < 500 and e.code != 429:
                raise
            print(f"  ! {url.split('?')[0][-60:]} intento {intento}: {e}")
        except (urllib.error.URLError, TimeoutError) as e:
            print(f"  ! {url.split('?')[0][-60:]} intento {intento}: {e}")
        if intento == intentos:
            raise RuntimeError(f"No se pudo leer {url.split('?')[0][-60:]}")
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


def hoy_bonito():
    d = datetime.now(LIMA)
    return f"{d.day} de {MESES[d.month]}"


# ---------- Telegram ----------

class Bot:
    def __init__(self, token):
        self.base = f"https://api.telegram.org/bot{token}/"

    def llamar(self, metodo, datos):
        return json.loads(pedir(self.base + metodo, datos))

    def enviar(self, chat_id, texto_html, boton=None, silencioso=False):
        """Devuelve False si el usuario bloqueó el bot o el chat ya no existe."""
        datos = {"chat_id": chat_id, "text": texto_html, "parse_mode": "HTML",
                 "disable_web_page_preview": True, "disable_notification": silencioso}
        if boton:
            datos["reply_markup"] = {"inline_keyboard": [[{"text": boton[0], "url": boton[1]}]]}
        try:
            self.llamar("sendMessage", datos)
            time.sleep(0.4)
            return True
        except urllib.error.HTTPError as e:
            if e.code in (400, 403):
                print(f"  ! chat {chat_id} no disponible ({e.code})")
                return False
            raise


class Worker:
    """El Worker de Cloudflare guarda a los suscritos y responde /start al instante (ver worker/index.js)."""
    def __init__(self, url, clave):
        self.url = url.rstrip("/")
        self.cabeceras = {"Authorization": f"Bearer {clave}"}

    def llamar(self, metodo, ruta, datos=None):
        return json.loads(pedir(f"{self.url}/api/{ruta}", datos, self.cabeceras, metodo=metodo) or "null")


def cargar_suscriptores(dueno):
    estado = leer_json(ARCHIVO_SUSCRIPTORES, {"offset": 0, "chats": {}})
    if dueno and dueno not in estado["chats"]:
        estado["chats"][dueno] = {"nombre": "dueño", "desde": datetime.now(LIMA).strftime("%Y-%m-%d")}
    return estado


def atender_suscripciones(bot, estado, dueno):
    """Lee los mensajes nuevos del bot y procesa /start y /stop."""
    respuesta = bot.llamar("getUpdates", {"offset": estado["offset"], "timeout": 0, "allowed_updates": ["message"]})
    nuevos = 0
    respondidos = set()  # si alguien escribe varias veces entre chequeos, se le contesta una sola vez
    for u in respuesta.get("result", []):
        estado["offset"] = u["update_id"] + 1
        m = u.get("message") or {}
        chat = m.get("chat") or {}
        if chat.get("type") != "private":
            continue
        chat_id = str(chat["id"])
        comando = (m.get("text") or "").strip().split()[0].split("@")[0].lower() if m.get("text") else ""
        if (chat_id, comando) in respondidos:
            continue
        respondidos.add((chat_id, comando))
        if comando == "/start":
            ya_estaba = chat_id in estado["chats"]
            estado["chats"][chat_id] = {"nombre": chat.get("first_name", ""),
                                        "desde": datetime.now(LIMA).strftime("%Y-%m-%d")}
            bot.enviar(chat_id, BIENVENIDA)
            if not ya_estaba:
                nuevos += 1
                ultimas = ultimas_ofertas(5)
                if ultimas:
                    enviar_resumen(bot, chat_id, ultimas,
                                   f"📌 <b>Mientras tanto, estas son las últimas {len(ultimas)} prácticas encontradas</b> 👇")
        elif comando in ("/stop", "/baja"):
            if chat_id != dueno:
                estado["chats"].pop(chat_id, None)
            bot.enviar(chat_id, DESPEDIDA)
        else:
            bot.enviar(chat_id, AYUDA)
    print(f"Suscriptores: {len(estado['chats'])} ({nuevos} nuevos)")
    return estado


# ---------- mensajes ----------

def tarjeta(o, n):
    e = lambda s: html.escape(str(s or "").strip(), quote=False)
    util = lambda x: x and str(x).strip() and str(x).strip().lower() not in ("no indica", "-", "n/a")
    try:
        p = int(round(float(o.get("puntaje") or 0)))
    except ValueError:
        p = 0
    barra = "▰" * round(p / 10) + "▱" * (10 - round(p / 10))
    lineas = [f"<b>{n}. {e(o['titulo'])}</b>"]
    if util(o.get("empresa")):
        lineas.append(f"🏢 {e(o['empresa'])}")
    lugar = [x for x in (o.get("ubicacion"), o.get("modalidad")) if util(x)]
    if lugar:
        lineas.append("📍 " + " · ".join(e(x).capitalize() if i else e(x) for i, x in enumerate(lugar)))
    pago = [x for x in (o.get("sueldo"), ("Práctica " + str(o["tipo_practica"])) if util(o.get("tipo_practica")) else "") if util(x)]
    if pago:
        lineas.append("💰 " + " · ".join(e(x) for x in pago))
    if util(o.get("horario")):
        lineas.append(f"🕒 {e(o['horario'])}")
    if util(o.get("publicada")):
        pub = str(o["publicada"]).lower().replace("(actualizada)", "").strip()
        via = f" · vía {e(o['fuente'])}" if util(o.get("fuente")) else ""
        lineas.append(f"🗓️ Publicada {'el ' if pub[:1].isdigit() else ''}{e(pub)}{via}")
    if p:
        lineas.append(f"⭐ <b>{p}/100</b>  {barra}")
    cuerpo = []
    if util(o.get("resumen")):
        cuerpo.append(f"📝 {e(o['resumen'])}")
    if util(o.get("tecnologias")):
        cuerpo.append(f"🧰 <b>Tecnologías:</b> {e(o['tecnologias'])}")
    if util(o.get("requisitos")):
        cuerpo.append(f"✅ <b>Piden:</b> {e(o['requisitos'])}")
    return "\n".join(lineas) + ("\n\n" + "\n".join(cuerpo) if cuerpo else "")


def enviar_resumen(bot, chat_id, ofertas, encabezado):
    if not bot.enviar(chat_id, encabezado):
        return False
    for n, o in enumerate(ofertas[:MAXIMO_TARJETAS], 1):
        if not bot.enviar(chat_id, tarjeta(o, n), boton=("📨 Ver oferta y postular", o["url"]), silencioso=True):
            return False
    resto = ofertas[MAXIMO_TARJETAS:]
    if resto:
        e = lambda s: html.escape(str(s or ""), quote=True)
        lista = "\n".join(f'• <a href="{e(o["url"])}">{e(o["titulo"])}</a> · {e(o.get("empresa"))}' for o in resto)
        bot.enviar(chat_id, f"<b>➕ {len(resto)} prácticas más:</b>\n\n{lista}", silencioso=True)
    return True


def encabezado_diario(ofertas):
    top = sum(1 for o in ofertas if float(o.get("puntaje") or 0) >= 90)
    linea_top = f"\n🔥 {top} de desarrollo con muy buen encaje" if top else ""
    hora = datetime.now(LIMA).hour
    saludo = "☀️ ¡Buenos días!" if 5 <= hora < 12 else "🌤️ ¡Buenas tardes!" if hora < 19 else "🌙 ¡Buenas noches!"
    return (f"<b>{saludo} Prácticas del {hoy_bonito()}</b>\n\n"
            f"Encontré <b>{len(ofertas)} prácticas nuevas</b> de sistemas y desarrollo en Lima.{linea_top}\n"
            f"<i>Van de mejor a peor; toca el botón de cada una para postular</i> 👇")


# ---------- fuentes ----------

def listado_computrabajo():
    ofertas, urls = [], set()
    for pagina in PAGINAS_COMPUTRABAJO:
        try:
            contenido = pedir(pagina)
        except Exception as ex:
            print(f"  ! {pagina}: {ex}")
            continue
        for bloque in contenido.split('<article class="box_offer')[1:]:
            a = re.search(r'<a[^>]*class="js-o-link[^"]*"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', bloque, re.S)
            if not a:
                continue
            url = "https://pe.computrabajo.com" + a.group(1).split("#")[0]
            if url in urls:
                continue
            urls.add(url)
            ofertas.append({
                "url": url,
                "titulo": texto(a.group(2)),
                "empresa": buscar(r"offer-grid-article-company-url[^>]*>(.*?)</a>", bloque),
                "ubicacion": buscar(r'<p class="fs16 fc_base mt5">\s*<span class="mr10">(.*?)</span>', bloque),
                "sueldo": buscar(r'i_salary"></span>(.*?)</span>', bloque),
                "publicada": buscar(r'<p class="fs13 fc_aux mt15">(.*?)</p>', bloque),
                "fuente": "Computrabajo",
            })
        time.sleep(1.5)
    print(f"Computrabajo: {len(ofertas)} ofertas distintas")
    return ofertas


EN_LIMA = re.compile(r"lima|callao|remot", re.I)
MESES_NUM = {m: i for i, m in enumerate(MESES) if m}
MAXIMO_DIAS = 21


def dias_publicada(publicada):
    """Días desde la publicación según textos como "Hace 3 días" o "24 de noviembre"; None si no se entiende."""
    t = (publicada or "").lower()
    if "hora" in t or "minuto" in t or "hoy" in t:
        return 0
    if "ayer" in t:
        return 1
    if "más de 30" in t or "mas de 30" in t or re.search(r"hace\s+(un|\d+)\s+(mes|año)", t):
        return 31
    m = re.search(r"hace\s+(\d+)\s+d[íi]a", t)
    if m:
        return int(m.group(1))
    m = re.search(r"hace\s+(una|\d+)\s+semana", t)
    if m:
        return 7 * (1 if m.group(1) == "una" else int(m.group(1)))
    m = re.search(r"(\d{1,2})\s+de\s+([a-z]+)", t)
    if m and m.group(2) in MESES_NUM:
        hoy = datetime.now(LIMA).date()
        fecha = hoy.replace(month=MESES_NUM[m.group(2)], day=int(m.group(1)))
        if fecha > hoy:
            fecha = fecha.replace(year=hoy.year - 1)
        return (hoy - fecha).days
    return None


def parece_practica_ti(o):
    t = o["titulo"]
    if not ES_PRACTICA.search(t):
        return False
    if OTRA_CARRERA.search(t) and not ES_TI.search(t):
        return False
    if not (o.get("lugar_ok") or EN_LIMA.search(o.get("ubicacion", "") + " " + t)):
        return False
    dias = dias_publicada(o.get("publicada"))
    return dias is None or dias <= MAXIMO_DIAS


def leer_detalle(o):
    try:
        s = pedir(o["url"])
    except Exception as ex:
        print(f"  ! detalle: {ex}")
        return ""
    i = s.find("Descripción de la oferta")
    if i < 0:
        return ""
    fin = min(x for x in (s.find("Palabras clave", i), s.find("posSticky_m", i), i + 20000) if x > 0)
    return texto(s[i:fin])[:1800]


def hace_texto(fecha):
    dias = (datetime.now(LIMA).date() - fecha).days
    return "hoy" if dias <= 0 else "ayer" if dias == 1 else f"hace {dias} días"


def bumeran_por_leer(ya_vistas):
    """Prácticas de TI nuevas en el sitemap de Bumeran (por el texto de la URL), de la más nueva a la más antigua."""
    try:
        s = pedir(SITEMAP_BUMERAN)
    except Exception as ex:
        print(f"  ! Bumeran: {ex}")
        return []
    urls = dict.fromkeys(re.findall(r"<loc>(https://www\.bumeran\.com\.pe/empleos/[^<]+?-\d+\.html)</loc>", s))
    titulo = lambda u: re.sub(r"-\d+\.html$", "", u.rsplit("/", 1)[-1]).replace("-", " ")
    posibles = [u for u in urls if u not in ya_vistas and ES_PRACTICA.search(titulo(u)) and TI_CLARO.search(titulo(u))]
    posibles.sort(key=lambda u: int(re.search(r"-(\d+)\.html$", u).group(1)), reverse=True)
    print(f"Bumeran: {len(urls)} avisos; parecen prácticas de TI nuevas: {len(posibles)}")
    return posibles


def leer_bumeran(urls):
    """Abre cada aviso en un Chromium sin ventana. Devuelve None si no hay navegador disponible."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("  ! Bumeran: falta playwright (pip install playwright); se salta esta fuente")
        return None
    ofertas = []
    with sync_playwright() as p:
        nav = None
        for opciones in ({}, {"channel": "chrome"}):  # el Chromium de Playwright o, si no está, el Chrome instalado
            try:
                nav = p.chromium.launch(**opciones)
                break
            except Exception as ex:
                print(f"  ! Chromium {opciones or '(Playwright)'}: {str(ex).strip().splitlines()[0][:90]}")
        if not nav:
            return None
        pagina = nav.new_page(user_agent=UA, locale="es-PE")
        for url in urls:
            try:
                pagina.goto(url, wait_until="domcontentloaded", timeout=30000)
                pagina.wait_for_selector("text=Descripción del puesto", timeout=15000)
                cuerpo = pagina.inner_text("body")
                titulo = pagina.inner_text("h1").strip()
            except Exception as ex:
                print(f"  ! Bumeran {url[-45:]}: {str(ex).strip().splitlines()[0][:80]}")
                continue
            lineas = [l.strip() for l in cuerpo.splitlines() if l.strip()]
            i = next((k for k, l in enumerate(lineas) if re.match(r"(Publicado|Actualizado)\b", l)), None)
            antes = [k for k, l in enumerate(lineas[:i] if i else lineas) if l == titulo]
            empresa = lineas[antes[-1] + 1] if antes and antes[-1] + 1 < len(lineas) else ""
            d = cuerpo.find("Descripción del puesto")
            ofertas.append({
                "url": url, "titulo": titulo,
                "empresa": "" if empresa in ("Seguir empresa", titulo) else empresa,
                "ubicacion": lineas[i + 1] if i is not None and i + 1 < len(lineas) else "",
                "publicada": re.sub(r"^(Publicado|Actualizado)\s+", "", lineas[i]) if i is not None else "",
                "detalle": re.sub(r"\s+", " ", cuerpo[d:d + 3000]).strip()[:1800],
                "fuente": "Bumeran",
            })
            pagina.wait_for_timeout(800)
        nav.close()
    print(f"Bumeran: leídas {len(ofertas)} de {len(urls)}")
    return ofertas


def listado_getonbrd():
    """Prácticas de Get on Board (API pública) en Perú o 100 % remotas."""
    trabajos = {}
    for q in BUSQUEDAS_GETONBRD:
        try:
            datos = json.loads(pedir("https://www.getonbrd.com/api/v0/search/jobs?"
                                     + urllib.parse.urlencode({"query": q, "per_page": 100})))
        except Exception as ex:
            print(f"  ! Get on Board '{q}': {ex}")
            continue
        for j in datos.get("data", []):
            trabajos[j["id"]] = j
    ofertas, empresas = [], {}
    for j in trabajos.values():
        a = j["attributes"]
        remoto = a.get("remote_modality") == "fully_remote"
        url = (j.get("links") or {}).get("public_url")
        if not url or not ("Peru" in (a.get("countries") or []) or remoto) or not ES_PRACTICA.search(a.get("title", "")):
            continue
        id_empresa = ((a.get("company") or {}).get("data") or {}).get("id")
        if id_empresa and id_empresa not in empresas:
            try:
                empresas[id_empresa] = json.loads(pedir(f"https://www.getonbrd.com/api/v0/companies/{id_empresa}"))["data"]["attributes"]["name"]
            except Exception:
                empresas[id_empresa] = ""
        ofertas.append({
            "url": url, "titulo": a["title"], "empresa": empresas.get(id_empresa, ""),
            "ubicacion": "Remoto" if remoto else "Perú", "lugar_ok": True,
            "sueldo": f"US$ {a['min_salary']}-{a['max_salary']} al mes" if a.get("min_salary") and a.get("max_salary") else "",
            "publicada": hace_texto(datetime.fromtimestamp(a["published_at"], LIMA).date()),
            "detalle": texto(" ".join(a.get(k) or "" for k in ("description", "functions", "desirable", "benefits")))[:1800],
            "fuente": "Get on Board",
        })
    print(f"Get on Board: {len(trabajos)} avisos; prácticas en Perú o remotas: {len(ofertas)}")
    return ofertas


def listado_trabajando():
    """Prácticas de Trabajando.pe, leídas del feed RSS de su buscador."""
    ofertas, urls = [], set()
    for q in BUSQUEDAS_TRABAJANDO:
        try:
            s = pedir("https://trabajando.pe/?" + urllib.parse.urlencode({"feed": "job_feed", "search_keywords": q}))
        except Exception as ex:
            print(f"  ! Trabajando.pe '{q}': {ex}")
            continue
        for item in re.findall(r"<item>(.*?)</item>", s, re.S):
            url = buscar(r"<link>(.*?)</link>", item)
            if not url or url in urls:
                continue
            urls.add(url)
            enlace = url.rstrip("/").rsplit("/", 1)[-1].replace("-", " ")  # trae empresa y lugar
            try:
                publicada = hace_texto(parsedate_to_datetime(buscar(r"<pubDate>(.*?)</pubDate>", item)).astimezone(LIMA).date())
            except (TypeError, ValueError):
                publicada = ""
            contenido = re.search(r"<content:encoded><!\[CDATA\[(.*?)\]\]>", item, re.S)
            ofertas.append({
                "url": url, "titulo": buscar(r"<title>(.*?)</title>", item), "empresa": "", "ubicacion": "",
                "lugar_ok": bool(EN_LIMA.search(enlace)), "publicada": publicada,
                "detalle": (f"Enlace: {enlace}. " + texto(contenido.group(1) if contenido else ""))[:1800],
                "fuente": "Trabajando.pe",
            })
        time.sleep(1)
    print(f"Trabajando.pe: {len(ofertas)} ofertas distintas")
    return ofertas


def sin_repetidas(ofertas):
    """Quita la misma práctica publicada en dos bolsas (mismo puesto y empresa); se queda con la primera."""
    n = lambda s: re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower())
    vistas, unicas = set(), []
    for o in ofertas:
        clave = (n(o.get("titulo")), n(o.get("empresa")))
        if clave not in vistas:
            vistas.add(clave)
            unicas.append(o)
    return unicas


# ---------- IA ----------

def evaluar_con_ia(ofertas, clave):
    modelo = os.environ.get("GEMINI_MODEL", "gemini-flash-latest")
    s = lambda: {"type": "STRING"}
    esquema = {
        "type": "OBJECT",
        "properties": {"ofertas": {"type": "ARRAY", "items": {
            "type": "OBJECT",
            "properties": {
                "url": s(), "titulo": s(), "empresa": s(), "ubicacion": s(),
                "modalidad": {"type": "STRING", "enum": ["presencial", "híbrido", "remoto", "no indica"]},
                "tipo_practica": {"type": "STRING", "enum": ["preprofesional", "profesional", "no indica"]},
                "sueldo": s(), "horario": s(), "resumen": s(), "tecnologias": s(), "requisitos": s(),
                "puntaje": {"type": "NUMBER"},
            },
            "required": ["url", "titulo", "puntaje", "resumen"],
        }}},
        "required": ["ofertas"],
    }
    entrada = [{k: o.get(k, "") for k in ("url", "titulo", "empresa", "ubicacion", "sueldo", "detalle")} for o in ofertas]
    cuerpo = {
        "systemInstruction": {"parts": [{"text": PERFIL}]},
        "contents": [{"role": "user", "parts": [{"text":
            f"Evalúa estas {len(entrada)} convocatorias:\n\n" + json.dumps(entrada, ensure_ascii=False)}]}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 32000,
                             "responseMimeType": "application/json", "responseSchema": esquema},
    }
    modelos = [modelo] + [m for m in ("gemini-flash-latest", "gemini-flash-lite-latest", "gemini-2.5-flash") if m != modelo]
    for ronda in range(2):
        for m in modelos:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent"
            try:
                respuesta = json.loads(pedir(url, cuerpo, {"x-goog-api-key": clave}, intentos=2, espera=300))
                partes = respuesta["candidates"][0]["content"]["parts"]
                print(f"IA: {respuesta.get('modelVersion', m)}")
                return json.loads("".join(p.get("text", "") for p in partes))["ofertas"]
            except Exception as ex:
                print(f"  ! Gemini {m} no disponible: {str(ex)[:120]}")
        time.sleep(60)
    raise RuntimeError("Gemini no respondió con ningún modelo")


# ---------- historial ----------

def guardar_historial(ofertas):
    filas = []
    if os.path.exists(ARCHIVO_HISTORIAL):
        filas = list(csv.DictReader(open(ARCHIVO_HISTORIAL, encoding="utf-8")))
    fecha = datetime.now(LIMA).strftime("%Y-%m-%d")
    for o in ofertas:
        filas.append({**{k: o.get(k, "") for k in CAMPOS_CSV}, "fecha": fecha, "estado": "nuevo"})
    with open(ARCHIVO_HISTORIAL, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CAMPOS_CSV, extrasaction="ignore")
        w.writeheader()
        w.writerows({k: fila.get(k, "") or "" for k in CAMPOS_CSV} for fila in filas)


def publicar_en_worker(worker, dias=7, maximo=60):
    """Le deja al Worker las prácticas enviadas en los últimos días, para /ultimas, /mas y /buscar."""
    if not os.path.exists(ARCHIVO_HISTORIAL):
        return
    desde = (datetime.now(LIMA) - timedelta(days=dias)).strftime("%Y-%m-%d")
    filas = [f for f in csv.DictReader(open(ARCHIVO_HISTORIAL, encoding="utf-8")) if f["fecha"] >= desde]
    puntos = lambda f: int(round(float(f.get("puntaje") or 0)))
    filas.sort(key=lambda f: (f["fecha"], puntos(f)), reverse=True)
    ofertas, urls = [], set()
    for f in filas:
        if f["url"] in urls:
            continue
        urls.add(f["url"])
        ofertas.append({
            "texto": tarjeta(f, len(ofertas) + 1), "url": f["url"], "titulo": f["titulo"],
            "empresa": f.get("empresa", ""), "puntaje": puntos(f), "fecha": f["fecha"],
            "busqueda": " ".join(str(f.get(k) or "") for k in ("titulo", "empresa", "ubicacion", "modalidad", "tipo_practica",
                                                             "tecnologias", "resumen", "requisitos", "fuente")),
        })
    worker.llamar("PUT", "ultimas", {"fecha": datetime.now(LIMA).strftime("%Y-%m-%d"), "ofertas": ofertas[:maximo]})
    print(f"Worker: {len(ofertas[:maximo])} prácticas de los últimos {dias} días para /ultimas, /mas y /buscar")


def ultimas_ofertas(maximo):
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
    solo_dueno = os.environ.get("SOLO_DUENO") == "1"
    solo_suscripciones = len(sys.argv) > 1 and sys.argv[1] == "suscripciones"
    guardar = not (prueba or solo_dueno)

    bot = Bot(token) if token else None
    worker = Worker(os.environ["WORKER_URL"], os.environ.get("WORKER_KEY", "")) if os.environ.get("WORKER_URL") else None
    if worker:  # el Worker ya atendió los /start al instante; aquí solo se lee la lista
        estado = {"chats": worker.llamar("GET", "suscriptores")}
        if dueno and dueno not in estado["chats"]:
            estado["chats"][dueno] = {"nombre": "dueño"}
        print(f"Suscriptores (Worker): {len(estado['chats'])}")
        if solo_suscripciones:
            return
        if len(sys.argv) > 1 and sys.argv[1] == "publicar":  # solo vuelve a subir el historial reciente al Worker
            return publicar_en_worker(worker)
    else:
        estado = cargar_suscriptores(dueno)
        if bot and guardar:
            estado = atender_suscripciones(bot, estado, dueno)
            guardar_json(ARCHIVO_SUSCRIPTORES, estado)
        if solo_suscripciones:
            return

    vistas = leer_json(ARCHIVO_VISTAS, [])
    ya_vistas = set(vistas)
    listado = listado_computrabajo() + listado_getonbrd() + listado_trabajando()
    nuevas = [o for o in listado if o["url"] not in ya_vistas]
    candidatas = [o for o in nuevas if parece_practica_ti(o)]
    bumeran_nuevas = bumeran_por_leer(ya_vistas)
    bumeran = leer_bumeran(bumeran_nuevas[:MAXIMO_BUMERAN]) if bumeran_nuevas else []
    if bumeran is None:  # sin navegador: no se marcan como vistas, para leerlas otro día
        bumeran, bumeran_nuevas = [], []
    candidatas = (candidatas + [o for o in bumeran if parece_practica_ti(o)])[:MAXIMO_A_LEER]
    print(f"Nuevas: {len(nuevas) + len(bumeran_nuevas)}; parecen prácticas de TI: {len(candidatas)}")

    buenas = []
    if candidatas:
        if not clave_ia:
            sys.exit("Falta GEMINI_API_KEY")
        for o in candidatas:
            if not o.get("detalle"):
                o["detalle"] = leer_detalle(o)
                time.sleep(1)
        evaluadas = {o["url"]: o for o in evaluar_con_ia(candidatas, clave_ia)}
        for o in candidatas:
            ia = evaluadas.get(o["url"])
            if ia and float(ia.get("puntaje") or 0) >= PUNTAJE_MINIMO:
                buenas.append({**o, **{k: v for k, v in ia.items() if v not in (None, "")}, "publicada": o["publicada"]})
        buenas.sort(key=lambda o: (-float(o["puntaje"]), dias_publicada(o.get("publicada")) or 0))
        buenas = sin_repetidas(buenas)
        por_fuente = Counter(o.get("fuente") for o in buenas)
        print(f"La IA evaluó {len(evaluadas)}; con {PUNTAJE_MINIMO}+ puntos: {len(buenas)} {dict(por_fuente)}")

    if prueba:
        for o in buenas:
            print("\n" + tarjeta(o, 1))
        print("\nPRUEBA=1: no se envía nada ni se guarda el historial")
        return

    if buenas:
        destinos = [dueno] if solo_dueno else list(estado["chats"])
        enviados = 0
        for chat_id in destinos:
            if enviar_resumen(bot, chat_id, buenas, encabezado_diario(buenas)):
                enviados += 1
            elif chat_id != dueno:
                estado["chats"].pop(chat_id, None)
                if worker:
                    worker.llamar("DELETE", f"suscriptores/{chat_id}")
        print(f"Resumen enviado a {enviados} personas")

    if guardar:
        if buenas:
            guardar_historial(buenas)
            if worker:  # para /ultimas, /mas, /buscar y los que se suscriban durante el día
                publicar_en_worker(worker)
            else:
                guardar_json(ARCHIVO_SUSCRIPTORES, estado)
        guardar_json(ARCHIVO_VISTAS, (vistas + [o["url"] for o in nuevas] + bumeran_nuevas)[-MAXIMO_VISTAS:])


if __name__ == "__main__":
    main()
