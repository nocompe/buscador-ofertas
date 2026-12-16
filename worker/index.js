// Bot de Telegram "jobmatcher" en Cloudflare Workers.
// - Telegram le avisa al instante de cada mensaje (webhook en /telegram): responde /start y /stop
//   y guarda a los suscritos en un Durable Object.
// - GitHub Actions (buscar.py) le pide la lista de suscritos y le deja las últimas prácticas
//   por /api/..., con la clave API_KEY.
// Secretos del Worker: TELEGRAM_TOKEN, WEBHOOK_SECRET, API_KEY.
import { DurableObject } from "cloudflare:workers";

const BIENVENIDA =
  "👋 <b>¡Hola! Ya estás suscrito</b>\n\n" +
  "Cada mañana te llegarán <b>prácticas de sistemas, desarrollo y TI en Lima</b>, elegidas por una IA " +
  "entre las nuevas de Computrabajo, Bumeran y otras bolsas, con sueldo, requisitos y un botón para postular.\n\n" +
  "📭 Si un día no hay prácticas buenas nuevas, no te llega mensaje.\n" +
  "✋ Para dejar de recibirlas escribe /stop.";
const DESPEDIDA = "Listo, ya no recibirás más prácticas. Si quieres volver, escribe /start. 👋";
const AYUDA =
  "🤖 Envío cada mañana prácticas de sistemas, desarrollo y TI en Lima.\n\n" +
  "/start para suscribirte\n/stop para darte de baja";

const hoyLima = () => new Date(Date.now() - 5 * 3600e3).toISOString().slice(0, 10);
const espera = (ms) => new Promise((r) => setTimeout(r, ms));

// Una sola instancia guarda a todos los suscritos (chat:<id> -> {nombre, desde}) y las últimas prácticas.
export class Suscriptores extends DurableObject {
  async suscribir(id, nombre) {
    const nuevo = (await this.ctx.storage.get("chat:" + id)) === undefined;
    if (nuevo) await this.ctx.storage.put("chat:" + id, { nombre, desde: hoyLima() });
    return nuevo;
  }
  async baja(id) {
    return this.ctx.storage.delete("chat:" + id);
  }
  async lista() {
    const filas = await this.ctx.storage.list({ prefix: "chat:" });
    return Object.fromEntries([...filas].map(([clave, datos]) => [clave.slice(5), datos]));
  }
  async importar(chats) {
    for (const [id, datos] of Object.entries(chats)) await this.ctx.storage.put("chat:" + id, datos);
    return Object.keys(chats).length;
  }
  // Si alguien toca el mismo comando varias veces seguidas, solo se responde la primera.
  async permitir(id, tipo, segundos = 60) {
    const clave = `vez:${id}:${tipo}`;
    const antes = await this.ctx.storage.get(clave);
    if (antes && Date.now() - antes < segundos * 1000) return false;
    await this.ctx.storage.put(clave, Date.now());
    return true;
  }
  async guardarUltimas(datos) {
    await this.ctx.storage.put("ultimas", datos);
  }
  async ultimas() {
    return (await this.ctx.storage.get("ultimas")) || null;
  }
}

function igual(a, b) {
  const x = new TextEncoder().encode(a || "");
  const y = new TextEncoder().encode(b || "");
  return x.byteLength > 0 && x.byteLength === y.byteLength && crypto.subtle.timingSafeEqual(x, y);
}

const json = (datos, status = 200) =>
  new Response(JSON.stringify(datos), { status, headers: { "content-type": "application/json; charset=utf-8" } });

async function enviar(env, chatId, texto, url = null, silencioso = false) {
  const cuerpo = {
    chat_id: chatId,
    text: texto,
    parse_mode: "HTML",
    disable_web_page_preview: true,
    disable_notification: silencioso,
  };
  if (url) cuerpo.reply_markup = { inline_keyboard: [[{ text: "📨 Ver oferta y postular", url }]] };
  const r = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_TOKEN}/sendMessage`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(cuerpo),
  });
  if (!r.ok) console.error("Telegram", r.status, await r.text());
  await espera(350); // Telegram limita los mensajes seguidos a un mismo chat
}

async function atender(update, env, bd) {
  const m = update.message;
  if (!m || m.chat?.type !== "private") return;
  const chatId = String(m.chat.id);
  const comando = (m.text || "").trim().split(/\s+/)[0].split("@")[0].toLowerCase();
  const tipo = comando === "/start" ? "start" : comando === "/stop" || comando === "/baja" ? "stop" : "otro";
  if (!(await bd.permitir(chatId, tipo))) return;

  if (comando === "/start") {
    const nuevo = await bd.suscribir(chatId, m.chat.first_name || "");
    console.log("start", chatId, nuevo ? "nuevo" : "ya estaba");
    await enviar(env, chatId, BIENVENIDA);
    const ultimas = nuevo ? await bd.ultimas() : null;
    if (ultimas?.tarjetas?.length) {
      await enviar(env, chatId,
        `📌 <b>Mientras tanto, estas son las últimas ${ultimas.tarjetas.length} prácticas encontradas</b> 👇`);
      for (const t of ultimas.tarjetas) await enviar(env, chatId, t.texto, t.url, true);
    }
  } else if (comando === "/stop" || comando === "/baja") {
    await bd.baja(chatId);
    console.log("stop", chatId);
    await enviar(env, chatId, DESPEDIDA);
  } else {
    await enviar(env, chatId, AYUDA);
  }
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    const bd = env.SUSCRIPTORES.get(env.SUSCRIPTORES.idFromName("principal"));

    if (url.pathname === "/telegram" && request.method === "POST") {
      if (!igual(request.headers.get("X-Telegram-Bot-Api-Secret-Token"), env.WEBHOOK_SECRET)) {
        return new Response("No autorizado", { status: 401 });
      }
      const update = await request.json();
      // Se responde a Telegram enseguida; los mensajes se envían después.
      ctx.waitUntil(atender(update, env, bd).catch((e) => console.error("atender:", e.stack || e)));
      return new Response("ok");
    }

    if (url.pathname.startsWith("/api/")) {
      if (!igual(request.headers.get("Authorization"), "Bearer " + (env.API_KEY || ""))) {
        return json({ error: "No autorizado" }, 401);
      }
      const ruta = url.pathname.slice(5);
      if (ruta === "suscriptores" && request.method === "GET") return json(await bd.lista());
      if (ruta === "suscriptores" && request.method === "POST") {
        const { chats } = await request.json();
        return json({ importados: await bd.importar(chats || {}) });
      }
      if (ruta.startsWith("suscriptores/") && request.method === "DELETE") {
        await bd.baja(ruta.split("/")[1]);
        return json({ ok: true });
      }
      if (ruta === "ultimas" && request.method === "PUT") {
        await bd.guardarUltimas(await request.json());
        return json({ ok: true });
      }
      return json({ error: "No existe" }, 404);
    }

    return new Response("🤖 jobmatcher está funcionando", {
      headers: { "content-type": "text/plain; charset=utf-8" },
    });
  },
};
