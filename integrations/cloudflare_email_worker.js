// Cloudflare Email Worker: reenvía cada correo de facturas+<código>@cuadrano.com a cuadrano-sync.
// Variables del Worker: INBOUND_URL (https://<cuadrano-sync>/inbound/email) y secreto INBOUND_EMAIL_SECRET.
export default {
  async email(message, env) {
    if (message.rawSize > 25_000_000) return message.setReject("Mensaje demasiado grande");
    const raw = await new Response(message.raw).arrayBuffer();
    const r = await fetch(env.INBOUND_URL, {
      method: "POST",
      headers: { "X-Inbound-Secret": env.INBOUND_EMAIL_SECRET, "X-Destino": message.to, "Content-Type": "message/rfc822" },
      body: raw,
    });
    if (r.status === 403 || r.status >= 500) throw new Error("cuadrano-sync " + r.status); // Cloudflare reintenta/rebota
  },
};