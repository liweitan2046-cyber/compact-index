/* CompactIndex Wave 2 Plan B: single-job edge SSR detail page.
 *
 * Route: /jobs/remote-rn/job/<slug>/  ([[slug]] catch-all)
 *   - valid + active job -> 200 HTML with canonical, readable requirements and
 *     strict fail-closed JobPosting JSON-LD (see buildJobPostingJsonLd)
 *   - valid slug not active / revoked / expired -> 410 Gone, no-store, noindex
 *   - malformed slug -> 404
 *   - missing trailing slash -> 308 to the canonical trailing-slash URL
 *   - non GET/HEAD -> 405 Allow: GET, HEAD
 */
import { handleJobPageRequest } from "../../../../tools/jobs/edge_render.js";

export async function onRequestGet(context) {
  return handleJobPageRequest(context, { method: "GET" });
}

export async function onRequestHead(context) {
  return handleJobPageRequest(context, { method: "HEAD" });
}

export async function onRequest(context) {
  const method = (context && context.request && context.request.method
    ? context.request.method : "GET").toUpperCase();
  return handleJobPageRequest(context, { method: method });
}
