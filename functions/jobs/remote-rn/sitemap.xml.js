/* CompactIndex Wave 2: dynamic jobs sitemap.
 *
 * Route: /jobs/remote-rn/sitemap.xml
 * Lists only the currently valid, non-expired jobs from the KV snapshot as
 * single-job detail URLs. A missing / invalid / empty / expired snapshot
 * returns an empty <urlset> with Cache-Control: no-store.
 */
import { handleJobSitemapRequest } from "../../../tools/jobs/edge_render.js";

export async function onRequestGet(context) {
  return handleJobSitemapRequest(context, "GET");
}

export async function onRequestHead(context) {
  return handleJobSitemapRequest(context, "HEAD");
}

export async function onRequest(context) {
  const method = (context && context.request && context.request.method
    ? context.request.method : "GET").toUpperCase();
  return handleJobSitemapRequest(context, method);
}
