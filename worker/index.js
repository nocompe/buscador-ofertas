// Bot de Telegram "jobmatcher" en Cloudflare Workers.
// - Telegram le avisa al instante de cada mensaje (webhook en /telegram). El bot responde los
//   comandos y guarda a los suscritos en un Durable Object.
// - GitHub Actions (buscar.py) le pide la lista de suscritos y le deja las prácticas de los
//   últimos días por /api/..., con la clave API_KEY.
// Secretos del Worker: TELEGRAM_TOKEN, WEBHOOK_SECRET, API_KEY.
import { DurableObject } from "cloudflare:workers";

const COMANDOS =
  "🔥 /ultimas — las 5 mejores prácticas recientes\n" +
  "📋 /mas — la lista completa de los últimos días\n" +
  "🔎 /buscar python — filtra por lo que quieras: <i>remoto</i>, <i>soporte</i>, <i>datos</i>, <i>Claro</i>, <i>Miraflores</i>…\n" +
  "✋ /stop — dejar de recibirlas";
const BIENVENIDA =
  "👋 <b>¡Hola! Ya estás suscrito</b>\n\n" +
  "Cada mañana te llegarán <b>prácticas de sistemas, desarrollo y TI en Lima</b>, elegidas por una IA " +
  "entre las nuevas de Computrabajo, Bumeran y otras bolsas, con sueldo, requisitos y un botón para postular. " +
  "Si un día no hay prácticas buenas nuevas, no te llega mensaje.\n\n" + COMANDOS;
const DESPEDIDA = "Listo, ya no recibirás más prácticas. Si quieres volver, escribe /start. 👋";
const AYUDA = "🤖 Cada mañana envío prácticas de sistemas, desarrollo y TI en Lima.\n\n/start — suscribirte\n" + COMANDOS;
const SIN_DATOS = "Todavía no tengo prácticas guardadas. Llegan cada mañana a las 8 a. m. ☀️";

const hoyLima = () => new Date(Date.now() - 5 * 3600e3).toISOString().slice(0, 10);
const espera = (ms) => new Promise((r) => setTimeout(r, ms));
const esc = (s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const normal = (s) => String(s ?? "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
const MESES = ["", "ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];
const fechaCorta = (f) => (f ? `${Number(f.slice(8, 10))} ${MESES[Number(f.slice(5, 7))]}` : "");

// Una sola instancia guarda a todos los suscritos (chat:<id> -> {nombre, desde}) y las prácticas recientes.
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
  // Si alguien manda lo mismo varias veces seguidas, solo se responde la primera.
  async permitir(id, tipo, segundos) {
    const clave = `vez:${id}:${tipo}`;
    const antes = await this.ctx.storage.get(clave);
    if (antes && Date.now() - antes < segundos * 1000) return false;
    await this.ctx.storage.put(clave, Date.now());
    return true;
  }
  async guardarUltimas(datos) {
    await this.ctx.storage.put("ultimas", datos);
  }
  // Prácticas recientes, de la más nueva y mejor a la peor: [{texto, url, titulo, empresa, puntaje, fecha, busqueda}]
  async ultimas() {
    const datos = await this.ctx.storage.get("ultimas");
    return datos?.ofertas || datos?.tarjetas || [];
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

async function enviarTarjetas(env, chatId, ofertas) {
  for (const o of ofertas) await enviar(env, chatId, o.texto, o.url, true);
}

// Lista compacta con links, partida en mensajes de menos de 4096 caracteres.
async function enviarLista(env, chatId, titulo, ofertas, desde = 1) {
  let mensaje = titulo;
  for (const [i, o] of ofertas.entries()) {
    const linea =
      `\n${desde + i}. <a href="${esc(o.url)}">${esc(o.titulo)}</a>` +
      (o.empresa ? ` · ${esc(o.empresa)}` : "") +
      (o.puntaje ? ` · ⭐${esc(o.puntaje)}` : "") +
      (o.fecha ? ` · ${fechaCorta(o.fecha)}` : "");
    if (mensaje.length + linea.length > 3800) {
      await enviar(env, chatId, mensaje);
      mensaje = "";
    }
    mensaje += linea;
  }
  if (mensaje) await enviar(env, chatId, mensaje);
}

async function atender(update, env, bd) {
  const m = update.message;
  if (!m || m.chat?.type !== "private") return;
  const chatId = String(m.chat.id);
  const texto = (m.text || "").trim();
  const comando = texto.split(/\s+/)[0].split("@")[0].toLowerCase();
  const consulta = texto.slice(texto.split(/\s+/)[0].length).trim();

  const tipo = comando === "/buscar" ? "buscar:" + normal(consulta) : comando.startsWith("/") ? comando : "otro";
  if (!(await bd.permitir(chatId, tipo, comando === "/start" ? 60 : 10))) return;
  console.log(comando || "(texto)", chatId);

  if (comando === "/start") {
    const nuevo = await bd.suscribir(chatId, m.chat.first_name || "");
    await enviar(env, chatId, BIENVENIDA);
    const ofertas = nuevo ? (await bd.ultimas()).slice(0, 5) : [];
    if (ofertas.length) {
      await enviar(env, chatId, `📌 <b>Mientras tanto, estas son ${ofertas.length} prácticas recientes</b> 👇`);
      await enviarTarjetas(env, chatId, ofertas);
    }
  } else if (comando === "/stop" || comando === "/baja") {
    await bd.baja(chatId);
    await enviar(env, chatId, DESPEDIDA);
  } else if (comando === "/ultimas" || comando === "/hoy") {
    const ofertas = (await bd.ultimas()).slice(0, 5);
    if (!ofertas.length) return enviar(env, chatId, SIN_DATOS);
    await enviar(env, chatId, `🔥 <b>Las ${ofertas.length} mejores prácticas recientes</b> 👇\n<i>Para ver todas: /mas</i>`);
    await enviarTarjetas(env, chatId, ofertas);
  } else if (comando === "/mas" || comando === "/más" || comando === "/todas") {
    const ofertas = await bd.ultimas();
    if (!ofertas.length) return enviar(env, chatId, SIN_DATOS);
    await enviarLista(env, chatId,
      `📋 <b>${ofertas.length} prácticas de los últimos días</b>, de la más nueva y mejor a la peor:\n`, ofertas);
    await enviar(env, chatId, "Toca un título para ver la oferta. Para filtrar: /buscar python, /buscar remoto…");
  } else if (comando === "/buscar") {
    if (!consulta) {
      return enviar(env, chatId, "Escribe qué buscas después del comando, por ejemplo:\n/buscar python\n/buscar remoto\n/buscar soporte");
    }
    const palabras = normal(consulta).split(/\s+/).filter(Boolean);
    const todas = await bd.ultimas();
    const halladas = todas.filter((o) => palabras.every((p) => normal(o.busqueda || o.texto).includes(p)));
    if (!halladas.length) {
      return enviar(env, chatId,
        `No encontré prácticas recientes con «${esc(consulta)}» 😕\nPrueba con otra palabra o mira todas con /mas.`);
    }
    await enviar(env, chatId, `🔎 <b>${halladas.length} práctica${halladas.length > 1 ? "s" : ""} con «${esc(consulta)}»</b> 👇`);
    await enviarTarjetas(env, chatId, halladas.slice(0, 5));
    if (halladas.length > 5) await enviarLista(env, chatId, "<b>➕ Y también:</b>", halladas.slice(5), 6);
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
