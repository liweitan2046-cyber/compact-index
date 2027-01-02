import unittest
from datetime import date
from pathlib import Path
from tools.policy_freshness_audit import check_source, collect_events, load_sources, render_md, review_audit, run_audit
from tools.policy_page_diff import collect_page_changes, is_untrusted_body
ROOT = Path(__file__).resolve().parent.parent
LONG = "The Nurse Licensure Compact allows multistate license privilege in active compact states. " * 12
class PolicyFreshnessTests(unittest.TestCase):
    def test_upcoming_and_expired_events_timeline(self):
        ev = {e["id"]: e for e in collect_events(date(2026,12,19))}
        self.assertNotIn("psypact-fee-2027", ev); self.assertNotIn("imlc-nm-2027", ev)
        self.assertEqual(ev["psypact-ia-2027"]["kind"], "scheduled")
        self.assertEqual(ev["psypact-la-2028"]["level"], "scheduled")
        ev2 = {e["id"]: e for e in collect_events(date(2027,1,2))}
        self.assertEqual(set(ev2), {"psypact-ia-2027", "psypact-la-2028"})
        r = run_audit("offline", date(2026,12,1))
        self.assertFalse(any(e["date"] == "2027-01-01" for e in r["events"]))
        self.assertFalse(any(e["level"] in ("P0","P1") for e in r["events"]))
        self.assertFalse(r["has_actionable_alerts"])
    def test_collect_events_only_injects_future_changes_after_data_as_of(self):
        import json, tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data").mkdir(parents=True)
            payload = {"data_as_of": "2027-01-01", "changes": [
                {"id": "chg-done", "date": "2027-01-01", "compact_slug": "imlc", "title": "Already effective"},
                {"id": "chg-future", "date": "2027-03-01", "compact_slug": "imlc", "title": "Future milestone"},
            ]}
            (root / "data" / "changes.json").write_text(json.dumps(payload), encoding="utf-8")
            ev = {e["id"]: e for e in collect_events(date(2027,1,2), root=root)}
            self.assertNotIn("chg-done", ev)
            self.assertIn("chg-future", ev)
            self.assertEqual(ev["chg-future"]["level"], "scheduled")
    def test_review_overdue_clusters_by_source(self):
        self.assertEqual(review_audit(date(2026,12,19))["overdue"], [])
        late = review_audit(date(2027,2,15)); self.assertTrue(late["overdue"]); self.assertLess(len(late["overdue"]), 100)
    def test_waf_and_short_page_guard(self):
        self.assertTrue(is_untrusted_body("Just a moment... " + "x"*500)); self.assertTrue(is_untrusted_body("short"))
        src = {"raw_file":"x.txt","url":"https://example.com","method":"http"}
        self.assertEqual(check_source(src, [{"verbatim_quote":"fee is $40"}], lambda s: (403, "Access Denied"))["status"], "unchecked")
        base = {"https://example.com": {"lines":[LONG.strip()],"length":len(LONG),"updated":"2026-12-01"}}
        changes, new_base = collect_page_changes({"https://example.com":"Request Rejected"}, base, "2026-12-19")
        self.assertEqual(changes, []); self.assertEqual(new_base, base)
    def test_quote_mismatch_with_snippet(self):
        src = {"raw_file":"x.txt","url":"https://example.com","method":"http"}
        body = LONG + " The application fee is $200 effective January 2027 for compact privilege renewal."
        r = check_source(src, [{"verbatim_quote":"The application fee is $40 effective January 2027"}], lambda s: (200, body))
        self.assertEqual(r["status"], "quote_mismatch"); self.assertTrue(r["missing"][0]["snippet"])
    def test_page_diff_baseline_noise_and_policy_change(self):
        url = "https://example.com"
        changes, base = collect_page_changes({url: LONG}, {}, "2026-12-01"); self.assertEqual(changes, [])
        changes, base2 = collect_page_changes({url: LONG + "\nCopyright 2027"}, base, "2026-12-19"); self.assertEqual(changes, [])
        changed = LONG + "\nThe compact fee becomes $200 effective 2027 for license renewal applications.\nNew legislation enacted makes the state active for multistate privilege."
        changes, _ = collect_page_changes({url: changed}, base2, "2026-12-19")
        self.assertEqual(len(changes), 1); self.assertEqual(changes[0]["kind"], "page_changed")
    def test_manual_browser_queue_covers_16_cdp_sources(self):
        self.assertEqual(len(run_audit("offline", date(2026,12,19))["manual_browser_queue"]), 16)
        self.assertEqual(len([s for s in load_sources() if s["method"]=="cdp"]), 16)
    def test_alert_fingerprint_determinism(self):
        a = run_audit("offline", date(2027,1,2)); b = run_audit("offline", date(2027,1,2))
        self.assertEqual(a["alert_fingerprint"], b["alert_fingerprint"])
        self.assertFalse(a["has_actionable_alerts"])
        late_a = run_audit("offline", date(2027,7,5)); late_b = run_audit("offline", date(2027,7,5))
        self.assertEqual(late_a["alert_fingerprint"], late_b["alert_fingerprint"]); self.assertTrue(late_a["has_actionable_alerts"])
    def test_workflow_structure_and_safety_boundaries(self):
        wf = (ROOT/".github/workflows/policy-freshness.yml").read_text(encoding="utf-8")
        for n in ["0 2 1,16 * *","workflow_dispatch","policy-freshness-alert","actions/upload-artifact","actions/cache/restore","actions/cache/save"]: self.assertIn(n, wf)
        for n in ["contents: write","actions: write","git commit","git push","deploy.yml"]: self.assertNotIn(n, wf)

    def test_page_diff_same_url_distinct_raw_files(self):
        # Two raw_files sharing one URL must track baselines independently.
        bodies = {"sw_map.txt": LONG, "sw_compact_map_data.csv": LONG + " Florida compact legislation pending bill HB45 effective 2027 for social work license."}
        changes, base = collect_page_changes(bodies, {}, "2026-12-01")
        self.assertEqual(changes, []); self.assertEqual(set(base), set(bodies))
        changed = dict(bodies); changed["sw_map.txt"] = LONG + "\nThe compact fee becomes $200 effective 2027 for license renewal applications.\nNew legislation enacted makes the state active for multistate privilege."
        changes, base2 = collect_page_changes(changed, base, "2026-12-19")
        self.assertEqual(len(changes), 1); self.assertEqual(changes[0]["raw_file"], "sw_map.txt")
        self.assertEqual(base2["sw_compact_map_data.csv"]["lines"], base["sw_compact_map_data.csv"]["lines"])
    def test_render_md_page_change_excerpts_and_review_no_empty_key(self):
        report = run_audit("offline", date(2026,12,19))
        report["page_changes"] = [{"raw_file":"a.txt","url":"https://example.com","len_delta_pct":20,"added":["added fee line "+"x"*300],"removed":["removed effective line"]}]
        md = render_md(report)
        self.assertIn("added: added fee line", md); self.assertIn("removed: removed effective line", md)
        self.assertNotIn("x"*181, md)
        review = review_audit(date(2027,2,15))
        for g in review["overdue"] + review["due_soon"]:
            self.assertNotEqual((g["raw_file"], g["source_url"]), ("", ""))
    def test_workflow_issue_body_cap(self):
        wf = (ROOT/".github/workflows/policy-freshness.yml").read_text(encoding="utf-8")
        self.assertIn("60000", wf); self.assertIn("Report truncated; see full copy in workflow artifact.", wf)
        self.assertIn("policy-freshness-report-${{ github.run_id }}", wf)
        for n in ["contents: write","actions: write","git commit","git push","deploy.yml"]: self.assertNotIn(n, wf)
if __name__ == "__main__": unittest.main()
