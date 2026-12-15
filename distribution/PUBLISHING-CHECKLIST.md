# Publishing Checklist — Compact Index Open Dataset v0.1.0

This checklist covers the local CC BY 4.0 release package created by `python tools/build_release_bundle.py` in `.tmp/release-v0.1.0/`. Nothing in this repository uploads or publishes automatically. Complete the steps below manually, in order, only after explicit approval to publish.

## Pre-flight

1. Confirm the working tree is clean and all gates pass locally:
   ```bash
   python site/build.py
   python tools/build_release_bundle.py
   python tools/verify_quotes.py
   python tools/test_data_gates.py
   python tools/test_data_gates.py --ci
   python tools/test_gates.py
   python tools/test_release_gates.py
   python tools/check_links.py
   ```
2. Confirm `.tmp/release-v0.1.0/` contains the root data files, `LICENSE-CC-BY-4.0.txt`, `CITATION.cff`, `README.md`, `SHA256SUMS.txt`, `zenodo/`, `huggingface/` and `kaggle/`.
3. Never invent a DOI or archive URL. Capture each real URL from the platform after the record is published.

## Step 1 — GitHub Release

1. In the GitHub repository, create a release tagged `v0.1.0` and publish it.
2. Upload the root release files from `.tmp/release-v0.1.0/` (the six data files, `LICENSE-CC-BY-4.0.txt`, `CITATION.cff`, `README.md` and `SHA256SUMS.txt`) and `zenodo/compact-index-dataset-v0.1.0.zip`.
3. Copy the real public release URL for later entity metadata.

## Step 2 — Zenodo DOI

1. Sign in to Zenodo and start a new dataset upload.
2. Upload `zenodo/compact-index-dataset-v0.1.0.zip` (or the same files unpacked) and paste the deposit metadata from `zenodo/zenodo.json`.
3. Check title, creators, license (`cc-by-4.0`), version `0.1.0`, publication date `2026-12-15`, keywords and the official source notes before publishing.
4. Publish the record only when ready. Copy the DOI URL that Zenodo issues (format `https://doi.org/10.xxxx/...`); do not type or guess a DOI before Zenodo issues it.

## Step 3 — Hugging Face Dataset

1. Sign in to Hugging Face and create a new dataset repository under your account or organization.
2. Upload the contents of `.tmp/release-v0.1.0/huggingface/`: the Dataset Card `README.md`, the six data files and `LICENSE-CC-BY-4.0.txt`.
3. Check that the rendered card shows the CC BY 4.0 license, English language, the `compact_states` and `endorsements` data file entries, and the dataset size category.
4. Copy the real dataset page URL.

## Step 4 — Kaggle Dataset

1. Sign in to Kaggle and create a new dataset.
2. Upload the contents of `.tmp/release-v0.1.0/kaggle/`: `dataset-metadata.json`, the six data files and `LICENSE-CC-BY-4.0.txt`.
3. Replace `<your-kaggle-username>` in `dataset-metadata.json` with your real Kaggle username and keep the license set to `CC-BY-4.0` and the slug `us-interstate-licensure-compacts`.
4. Publish the dataset and copy the real dataset URL.

## Step 5 — Fill entity links and rebuild

After real URLs exist, either edit `data/site.json` or set environment variables during the build.

### Option A: `data/site.json`

```json
"entity_links": {
  "same_as": [
    "<real-github-release-url>",
    "<real-zenodo-doi-url>",
    "<real-hugging-face-dataset-url>",
    "<real-kaggle-dataset-url>"
  ],
  "same_as_env": "COMPACT_SAME_AS_URLS",
  "doi": "<real-zenodo-doi-url>",
  "doi_env": "COMPACT_DATASET_DOI_URL"
}
```

### Option B: environment variables

```bash
COMPACT_SAME_AS_URLS="<github-release-url>,<doi-url>,<hugging-face-url>,<kaggle-url>" \
COMPACT_DATASET_DOI_URL="<doi-url>" \
python site/build.py
```

Rules enforced by the build:

- Only absolute `https://` URLs with a hostname and no embedded credentials are accepted.
- `http://`, `javascript:`, empty values and impostor domains are rejected.
- Valid URLs are de-duplicated in order and written to the homepage `Organization` JSON-LD `sameAs`.
- On `/dataset/`, valid URLs are written to the `Dataset` JSON-LD `sameAs`, and a valid `https://doi.org/10.xxxx/...` DOI is written as the `Dataset` identifier and shown in the formal citation block.
- When no links are configured, no empty `sameAs` array or placeholder link is emitted and `/dataset/` shows the v0.1.0 release bundle note.

The local build also reads `same_as_env` and `doi_env` names from `data/site.json`; keep `COMPACT_SAME_AS_URLS` and `COMPACT_DATASET_DOI_URL` as the CI variable names. Repository variables or secrets with these names are passed through by `.github/workflows/deploy.yml`.

## Step 6 — Verify, commit and hand off to CI

1. Re-run the full gate sequence above and confirm `/dataset/` shows the formal citation and DOI when configured, or the release bundle note when not configured.
2. Commit the updated `data/site.json` (or configure repository variables `COMPACT_SAME_AS_URLS` and `COMPACT_DATASET_DOI_URL` for GitHub Actions).
3. Let the normal CI workflow build, verify and deploy. Never push secrets or private credentials.
