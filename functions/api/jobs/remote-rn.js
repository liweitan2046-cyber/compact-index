/* CompactIndex M5.2 same-origin public jobs API (Cloudflare Pages Function).
 *
 * Exact route only: /api/jobs/remote-rn. The snapshot validation, projection,
 * cache-control and fail-closed response contract live in the shared module
 * tools/jobs/edge_render.js (outside functions/ so Wrangler never exposes it
 * as a public route).
 */

import { handleApiRequest } from "../../../tools/jobs/edge_render.js";

export async function onRequestGet(context) {
  return handleApiRequest(context, "GET");
}

export async function onRequestHead(context) {
  return handleApiRequest(context, "HEAD");
}

export async function onRequest(context) {
  const method = (context && context.request && context.request.method
    ? context.request.method : "GET").toUpperCase();
  return handleApiRequest(context, method);
}
