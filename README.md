# Buscador de ofertas

Bot de Telegram abierto: **cualquier persona que le escriba `/start`** recibe cada mañana **prácticas** de sistemas, desarrollo y TI en Lima, en tarjetas con sueldo, requisitos y botón para postular. Con `/stop` se da de baja.

## Cómo funciona

- **Al instante** (Cloudflare Worker, `worker/index.js`): Telegram le avisa de cada mensaje al bot (webhook). A quien manda `/start` lo suscribe y le envía la bienvenida y las últimas prácticas; `/stop` lo da de baja. Los suscritos se guardan en un Durable Object del Worker. Si alguien repite el mismo comando en menos de 60 s, no se le vuelve a responder.
- **Cada día a las 8:00 a. m., hora de Lima** (`buscar.yml`):
  1. Junta prácticas de cuatro bolsas y quita las ya vistas (`vistas.json`):
     - **Computrabajo**: 7 búsquedas de practicante de sistemas/TI.
     - **Bumeran**: su sitemap lista todos los avisos; se eligen las prácticas de TI y se abren las 25 más nuevas con un Chrome sin ventana (Playwright), porque la página se arma con JavaScript.
     - **Get on Board**: su API pública (prácticas en Perú o 100 % remotas).
     - **Trabajando.pe**: el feed RSS de su buscador.
  2. Descarta sin IA lo que no es práctica, es de otra carrera, no es de Lima/Callao/remoto o tiene más de 3 semanas.
  3. Lee cada oferta completa y **Gemini** la resume (sueldo, modalidad, qué harás, tecnologías, requisitos) y puntúa (0 a 100).
  4. Le pide al Worker la lista de suscritos y les envía las de 70 o más, una tarjeta por oferta (si la misma práctica está en dos bolsas va una sola vez). Las anota en `ofertas.csv` y le deja al Worker las 5 mejores para los que se suscriban durante el día.

El Worker se despliega solo en Cloudflare con cada push a `main` (repo conectado en Workers → Settings → Builds; configuración en `wrangler.jsonc`).

## Comandos del bot

| Comando | Qué hace |
|---|---|
| `/start` | Suscribe y envía la bienvenida con 5 prácticas recientes |
| `/ultimas` | Las 5 mejores prácticas recientes, en tarjetas |
| `/mas` | Lista con links de todas las prácticas de los últimos 7 días |
| `/buscar <palabras>` | Filtra esas prácticas (título, empresa, distrito, modalidad, tecnologías…), p. ej. `/buscar python`, `/buscar remoto` |
| `/stop` | Da de baja |

El menú de comandos de Telegram se configura con `setMyCommands` del bot. Las prácticas que usan estos comandos las sube `buscar.py` al Worker después de cada búsqueda (o a mano con `python buscar.py publicar`).

## Secrets (Settings → Secrets and variables → Actions)

| Secret | Qué es |
|---|---|
| `TELEGRAM_TOKEN` | Token del bot, de @BotFather |
| `TELEGRAM_CHAT_ID` | Chat ID del dueño (siempre recibe, aunque mande /stop) |
| `GEMINI_API_KEY` | Clave de https://aistudio.google.com/apikey |
| `WORKER_URL` | Dirección del Worker (`https://buscador-ofertas.<subdominio>.workers.dev`) |
| `WORKER_KEY` | Clave para pedirle la lista de suscritos al Worker (igual a su secreto `API_KEY`) |

Secretos del Worker (Cloudflare → Workers → buscador-ofertas → Settings → Variables and Secrets): `TELEGRAM_TOKEN`, `WEBHOOK_SECRET` (el mismo que se pasó a `setWebhook` como `secret_token`) y `API_KEY`.

**Volver al modo sin Worker:** llamar a `deleteWebhook` del bot, quitar `WORKER_URL` de los secrets y restaurar `suscripciones.yml` del historial de git.

## Usarlo

- **Correrlo ya (también desde la app de GitHub en el celular):** pestaña **Actions** → *Buscador de ofertas* → **Run workflow** y elige el modo: `normal` (envía a todos), `solo_dueno` (solo a ti, sin guardar) o `prueba` (no envía nada, solo muestra el resultado en el log).
- **Cambiar búsquedas:** edita `PAGINAS_COMPUTRABAJO`, `BUSQUEDAS_GETONBRD`, `BUSQUEDAS_TRABAJANDO` o `TI_CLARO` (filtro de Bumeran) en `buscar.py`.
- **Cambiar el perfil o la exigencia:** edita `PERFIL` y `PUNTAJE_MINIMO` en `buscar.py`.
- **Probar en tu PC sin enviar nada:** `PRUEBA=1 GEMINI_API_KEY=... python buscar.py`
- **Ver una muestra solo en tu Telegram, sin guardar nada:** `SOLO_DUENO=1` (más los secrets como variables)
