// nf-brain: Nature Frontiers' Cloudflare Worker (free plan).
// - POST /still   {prompt, seed}  -> photoreal first frame (FLUX.1-schnell on Workers AI), JPEG bytes
// - POST /mcp     minimal MCP (JSON-RPC over HTTP): tools generate_still, start_production
// Heavy work (image-to-video on Hugging Face ZeroGPU, FFmpeg edit, QC gates) runs in GitHub Actions,
// because a Worker cannot run FFmpeg or hold a GPU job for minutes.
// Auth: every call needs "Authorization: Bearer <NF_WORKER_KEY>" (a Worker secret).

const MODEL = "@cf/black-forest-labs/flux-1-schnell";
const PHOTOREAL = "photorealistic wildlife documentary footage, shot on a cinema camera, natural light, real animal";

async function still(env, prompt, seed) {
  const out = await env.AI.run(MODEL, {
    prompt: `${prompt}. ${PHOTOREAL}`.slice(0, 2000),
    steps: 8,
    seed: seed ?? Math.floor(Math.random() * 2 ** 31),
  });
  return out.image; // base64 JPEG
}

async function startProduction(env, episode) {
  if (!env.GH_TOKEN || !env.GH_REPO) return "GH_TOKEN / GH_REPO are not set on this Worker.";
  const r = await fetch(`https://api.github.com/repos/${env.GH_REPO}/actions/workflows/produce.yml/dispatches`, {
    method: "POST",
    headers: { Authorization: `Bearer ${env.GH_TOKEN}`, "User-Agent": "nf-brain", Accept: "application/vnd.github+json" },
    body: JSON.stringify({ ref: "main", inputs: episode ? { episode } : {} }),
  });
  return r.ok ? "Production run started (it never uploads; review gate still applies)." : `GitHub said ${r.status}`;
}

const TOOLS = [
  {
    name: "generate_still",
    description: "Photoreal wildlife first frame for image-to-video. Never used as footage on its own.",
    inputSchema: { type: "object", properties: { prompt: { type: "string" }, seed: { type: "integer" } }, required: ["prompt"] },
  },
  {
    name: "start_production",
    description: "Start the GitHub produce workflow (next or given episode). Uploads nothing.",
    inputSchema: { type: "object", properties: { episode: { type: "string" } } },
  },
];

async function mcp(env, msg) {
  const reply = (result) => ({ jsonrpc: "2.0", id: msg.id, result });
  switch (msg.method) {
    case "initialize":
      return reply({ protocolVersion: "2025-06-18", capabilities: { tools: {} }, serverInfo: { name: "nf-brain", version: "1.0.0" } });
    case "tools/list":
      return reply({ tools: TOOLS });
    case "tools/call": {
      const { name, arguments: a = {} } = msg.params || {};
      if (name === "generate_still") {
        const img = await still(env, a.prompt, a.seed);
        return reply({ content: [{ type: "image", data: img, mimeType: "image/jpeg" }] });
      }
      if (name === "start_production") {
        return reply({ content: [{ type: "text", text: await startProduction(env, a.episode) }] });
      }
      return { jsonrpc: "2.0", id: msg.id, error: { code: -32601, message: `unknown tool ${name}` } };
    }
    default:
      if (msg.id === undefined) return null; // notification
      return { jsonrpc: "2.0", id: msg.id, error: { code: -32601, message: "method not found" } };
  }
}

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    if (url.pathname === "/" && req.method === "GET") return Response.json({ ok: true, service: "nf-brain" });
    if (!env.NF_WORKER_KEY || req.headers.get("Authorization") !== `Bearer ${env.NF_WORKER_KEY}`) {
      return new Response("unauthorized", { status: 401 });
    }
    if (url.pathname === "/still" && req.method === "POST") {
      const { prompt, seed } = await req.json();
      if (!prompt) return new Response("prompt required", { status: 400 });
      const bytes = Uint8Array.from(atob(await still(env, prompt, seed)), (c) => c.charCodeAt(0));
      return new Response(bytes, { headers: { "Content-Type": "image/jpeg" } });
    }
    if (url.pathname === "/mcp" && req.method === "POST") {
      const res = await mcp(env, await req.json());
      return res ? Response.json(res) : new Response(null, { status: 202 });
    }
    return new Response("not found", { status: 404 });
  },
};
