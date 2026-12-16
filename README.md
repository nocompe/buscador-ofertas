# Buscador de ofertas

Bot de Telegram abierto: **cualquier persona que le escriba `/start`** recibe cada mañana **prácticas** de sistemas, desarrollo y TI en Lima, en tarjetas con sueldo, requisitos y botón para postular. Con `/stop` se da de baja.

## Cómo funciona

- **Cada hora** (`suscripciones.yml`): lee los mensajes del bot. A quien manda `/start` lo suscribe, le da la bienvenida y le envía las últimas ofertas encontradas.
- **Cada día a las 8:00 a. m., hora de Lima** (`buscar.yml`):
  1. Lee 7 búsquedas de practicante en **Computrabajo** y quita las ya vistas (`vistas.json`).
  2. Descarta sin IA lo que no es práctica, es de otra carrera, no es de Lima/Callao/remoto o tiene más de 3 semanas.
  3. Lee cada oferta completa y **Gemini** la resume (sueldo, modalidad, qué harás, tecnologías, requisitos) y puntúa (0 a 100).
  4. Envía las de 70 o más a todos los suscritos, una tarjeta por oferta, y las anota en `ofertas.csv`.

`suscriptores.json` guarda quién está suscrito (chat ID y nombre de Telegram).

## Secrets (Settings → Secrets and variables → Actions)

| Secret | Qué es |
|---|---|
| `TELEGRAM_TOKEN` | Token del bot, de @BotFather |
| `TELEGRAM_CHAT_ID` | Chat ID del dueño (siempre recibe, aunque mande /stop) |
| `GEMINI_API_KEY` | Clave de https://aistudio.google.com/apikey |

## Usarlo

- **Correrlo ya:** pestaña **Actions** → *Buscador de ofertas* → **Run workflow**.
- **Cambiar búsquedas:** edita `PAGINAS_COMPUTRABAJO` en `buscar.py`.
- **Cambiar el perfil o la exigencia:** edita `PERFIL` y `PUNTAJE_MINIMO` en `buscar.py`.
- **Probar en tu PC sin enviar nada:** `PRUEBA=1 GEMINI_API_KEY=... python buscar.py`
- **Ver una muestra solo en tu Telegram, sin guardar nada:** `SOLO_DUENO=1` (más los secrets como variables)
