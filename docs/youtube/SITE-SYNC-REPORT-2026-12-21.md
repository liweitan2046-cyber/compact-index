# Site YouTube Sync Report 2026-12-21

Changes: 4 self-hosted WebP thumbs in site/static/video-thumbs/ (copied to dist/assets/video-thumbs/); data/videos.json channel_url + description/duration/thumbnail, Zop-ibpI8lo title unified; build.py VIDEO_META/YOUTUBE_CHANNEL_URL (VIDEO_EMBEDS 3-tuple unchanged), local thumb in click-to-load card, channel link, complete VideoObject (description/duration/thumbnailUrl/publisher), footer pure-text YouTube channel link, brandpack YouTube row, privacy wording notes self-hosted cover; site.css thumb style (placeholder card static height, 16:9 only when loaded, so mobile thumb/button are not squeezed); data/site.json same_as = own YouTube channel (COMPACT_SAME_AS_URLS env still overrides when set); check_links/test_gates allow only the exact own-channel URL, other youtube.com links remain forbidden; A02 test asserts local thumb, no ytimg, VideoObject fields.

Verification (2026-12-21, clean clone):
- build.py default + COMPACT_JOBS_MODE=live: PASS (374 sitemap URLs)
- verify_quotes.py: FAIL in clean clone - raw archive (.tmp/raw/manifest.json) absent, TOTAL_QUOTES=453 MATCHED=0; pre-existing clean-clone limitation, unrelated to this change
- test_data_gates.py: FAIL only raw-archive tests (same cause); --ci: PASS
- test_gates.py off + live: PASS
- test_v2_a02_privacy_funnel.py: PASS (5 tests)
- check_links.py off + live: PASS, 0 disallowed
- capture_screenshots.py: not run (needs local Chrome CDP); instead headless Chromium screenshots of /guides/california-rn-endorsement/ at 1440 and 390 verified visually, thumb + note + button visible, no overflow
- Initial HTML: no iframe, no ytimg.com, local /assets/video-thumbs/{vid}.webp present on 4 video pages
