# Buscador de ofertas

Cada día a las 8:00 a. m. (hora de Lima) GitHub Actions corre `buscar.py`:

1. Lee las búsquedas de prácticas y puestos junior en **Computrabajo** y las ofertas remotas de **Remotive**.
2. Quita las ofertas que ya vio otros días (`vistas.json`).
3. **Gemini** puntúa cada oferta nueva contra el perfil (0 a 100).
4. Envía por **Telegram** las de 70 o más y las anota en `ofertas.csv`.

## Secrets (Settings → Secrets and variables → Actions)

| Secret | Qué es |
|---|---|
| `TELEGRAM_TOKEN` | Token del bot, de @BotFather |
| `TELEGRAM_CHAT_ID` | Tu chat ID |
| `GEMINI_API_KEY` | Clave gratis de https://aistudio.google.com/apikey (sin ella envía todas las nuevas, sin puntaje) |

## Usarlo

- **Correrlo ya:** pestaña **Actions** → *Buscador de ofertas* → **Run workflow**.
- **Cambiar búsquedas:** edita `PAGINAS_COMPUTRABAJO` en `buscar.py`.
- **Cambiar el perfil o la exigencia:** edita `PERFIL` y `PUNTAJE_MINIMO` en `buscar.py`.
- **Probar en tu PC sin enviar nada:** `PRUEBA=1 python buscar.py`
