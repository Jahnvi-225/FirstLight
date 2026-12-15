// Standalone mock payment service. No external deps - plain Node http.
// ShopPulse talks to this over HTTP; OpsPilot can observe its logs/metrics indirectly.
const http = require("http");
const crypto = require("crypto");

const PORT = process.env.PORT || 4000;

function log(level, msg, fields = {}) {
  const line = JSON.stringify({
    timestamp: new Date().toISOString(),
    level,
    service: "mock-payment-service",
    message: msg,
    ...fields,
  });
  (level === "error" || level === "warn" ? process.stderr : process.stdout).write(line + "\n");
}

// Optional chaos flag: POST /__demo/fail {"enabled":true,"mode":"error500"}
// Lets the service itself misbehave independently of the app-side fault.
let failMode = null; // null | "error500" | "unavailable"(drop) | "timeout"

const server = http.createServer((req, res) => {
  let body = "";
  req.on("data", (c) => (body += c));
  req.on("end", () => {
    const url = req.url;

    if (req.method === "GET" && url === "/health") {
      res.writeHead(200, { "content-type": "application/json" });
      return res.end(JSON.stringify({ status: "ok" }));
    }

    if (req.method === "POST" && url === "/__demo/fail") {
      try {
        const parsed = JSON.parse(body || "{}");
        failMode = parsed.enabled ? parsed.mode || "error500" : null;
      } catch {
        failMode = "error500";
      }
      log("info", "payment demo fail flag changed", { failMode });
      res.writeHead(200, { "content-type": "application/json" });
      return res.end(JSON.stringify({ failMode }));
    }

    if (req.method === "GET" && url === "/__demo/fail") {
      res.writeHead(200, { "content-type": "application/json" });
      return res.end(JSON.stringify({ failMode }));
    }

    if (req.method === "POST" && url === "/charge") {
      let payload;
      try {
        payload = JSON.parse(body || "{}");
      } catch {
        res.writeHead(400, { "content-type": "application/json" });
        return res.end(JSON.stringify({ error: "invalid json" }));
      }

      if (failMode === "unavailable") {
        req.socket.destroy(); // simulate hard failure
        return;
      }
      if (failMode === "timeout") {
        setTimeout(() => {
          res.writeHead(504, { "content-type": "application/json" });
          res.end(JSON.stringify({ error: "timeout" }));
        }, 9000);
        return;
      }
      if (failMode === "error500") {
        log("error", "payment charge rejected (simulated)", { orderNumber: payload.orderNumber });
        res.writeHead(500, { "content-type": "application/json" });
        return res.end(JSON.stringify({ error: "simulated payment failure" }));
      }

      const amount = Number(payload.amountCents || 0);
      if (!payload.orderNumber || amount <= 0) {
        res.writeHead(400, { "content-type": "application/json" });
        return res.end(JSON.stringify({ error: "orderNumber and positive amountCents required" }));
      }

      const paymentRef = "pay_" + crypto.randomBytes(8).toString("hex");
      log("info", "payment charge succeeded", {
        orderNumber: payload.orderNumber,
        amountCents: amount,
        currency: payload.currency || "USD",
        paymentRef,
      });
      res.writeHead(200, { "content-type": "application/json" });
      return res.end(JSON.stringify({ paymentRef, status: "captured" }));
    }

    res.writeHead(404, { "content-type": "application/json" });
    res.end(JSON.stringify({ error: "not found" }));
  });
});

server.listen(PORT, () => log("info", "mock payment service listening", { port: PORT }));
