/* CompactIndex Sprint 2B edge SSR: /jobs/remote-rn/utilization-review/. */
import { handleSsrPageRequest } from "../../../../tools/jobs/edge_render.js";

const OPTS = { roleFamily: "utilization_review", routePath: "/jobs/remote-rn/utilization-review/" };

export async function onRequestGet(context) {
  return handleSsrPageRequest(context, OPTS);
}

export async function onRequestHead(context) {
  return handleSsrPageRequest(context, Object.assign({}, OPTS, { method: "HEAD" }));
}

export async function onRequest(context) {
  return handleSsrPageRequest(context, OPTS);
}
