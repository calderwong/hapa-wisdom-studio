// GitHub Pages transport adapter. The published Wisdom Studio renderer is unchanged.
"use strict";

// Keep the renderer's storage calls in this page. Never read the Pages origin's stored data.
const localStorage = (() => {
  const values = new Map();
  return Object.freeze({
    getItem(key) {
      const name = String(key);
      return values.has(name) ? values.get(name) : null;
    },
    setItem(key, value) {
      values.set(String(key), String(value));
    },
  });
})();

// Resolve only three empty startup reads. All other requests stay in the browser.
window.fetch = async (input, options = {}) => {
  const method = String(options.method || (input instanceof Request && input.method) || "GET").toUpperCase();
  const address = new URL(input instanceof Request ? input.url : input, window.location.href);
  const reply = (body, status = 200) => new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });
  if (method === "GET" && address.origin === window.location.origin && !address.search && !address.hash) {
    if (address.pathname === "/v1/projects") return reply({ items: [] });
    if (address.pathname === "/v1/tool-authority/policy") return reply({
      defaultDecision: "deny",
      closedActions: [],
      authorityBoundary: { auditStoresRequestBodies: false },
      policyVersion: "static-preview",
      policyDigest: "",
    });
    if (address.pathname === "/health") return reply({
      error: "Static prototype preview. Project data and runtime services are unavailable.",
    }, 503);
  }
  return reply({ error: "This action requires a running local Wisdom Studio service." }, 503);
};
