# Workflow Guide

This guide explains how to rebuild the dataset from Federal Register PDFs using `uv run gifts pipeline`.

## Overview

```
fetch -> download -> extract -> combine -> enrich -> anonymize -> classify -> build-db -> build-site
```

| Stage | Reads | Writes | Calls an LLM? |
|-------|-------|--------|----------------|
| `fetch` | Federal Register API | `data/raw/federal_register.json` | No |
| `download` | `data/raw/federal_register.json` | `data/raw/pdfs/*.pdf` | No |
| `extract` | `data/raw/pdfs/*.pdf` | `data/interim/extracted/*.json` | Yes, for new PDFs only |
| `combine` | `data/interim/extracted/*.json` | `data/interim/combined.json` | No |
| `enrich` | `data/interim/combined.json` | `data/interim/enriched.json` | Yes, for new/failed records only |
| `anonymize` | `data/interim/enriched.json` | (modifies in place) | No |
| `classify` | `data/interim/enriched.json` or `data/gifts.json` | `data/classifications.json` | Yes, for new descriptions only |
| `build-db` | `data/interim/enriched.json`, `data/reference/*.csv`, `data/classifications.json` | `data/gifts.db`, `data/gifts.csv`, `data/gifts.json` | No |

The project keeps local caches under `data/raw/` and `data/interim/`. Commit the three exports and both refreshed site files together. Include edited reference tables and any saved classifications.

`build-site` reads `data/gifts.db` and writes `site/data/`, which is gitignored because the Pages workflow rebuilds it.

## Running the whole pipeline

```bash
uv run gifts pipeline all --model claude-haiku-4.5
```

The full pipeline accepts the same enrichment controls as `pipeline enrich`. Use `--workers 6` for six concurrent requests or `--batch` for a Claude batch. The batch option checks model compatibility before fetching notices. The worker limit applies only to individual enrichment calls. PDF extraction continues page by page. To resume an outstanding batch, rerun with `--batch`.

## Running stage by stage

### 1. Fetch document metadata

```bash
uv run gifts pipeline fetch
```

Fetches every result page from the Federal Register API for "Gifts to Federal Employees from Foreign Government Sources" notices from the State Department.

### 2. Download PDFs

```bash
uv run gifts pipeline download
```

Skips any PDF already present in `data/raw/pdfs/`. Notices without a PDF URL are reported and skipped.

### 3. Extract gift records

```bash
uv run gifts pipeline extract data/raw/pdfs --model claude-haiku-4.5
```

For each page: find and strip the Federal Register running header, OCR if the page has almost no extractable text, skip pages without gift-record markers ("Rec'd", "Est. Value", "Excellency", etc.), then ask the model to extract all gift records on the page against the `GiftRecordList` schema (`src/foreign_gifts/models.py`). You can also point this at a single PDF: `uv run gifts pipeline extract data/raw/pdfs/2024-03129.pdf`.

The extractor adds `source_document`, `source_url` and `source_page` directly from the manifest and the PDF's one-based page position. Use `--metadata PATH` if you downloaded using a custom manifest. A standalone PDF without a matching entry uses its filename stem as the document identifier and a null URL.

Successful pages, including pages with no gifts, are saved to `<document>.json.partial` while a PDF is in progress. On failure the command exits with an error, leaves any previous completed document intact and blocks `combine`. Run `extract` or `pipeline all` again without `--overwrite` to retry the missing pages. A changed PDF invalidates the partial results.

Pass `--overwrite` to discard partial progress and reprocess the whole PDF. Legacy extractions without page references and older empty outputs without a `.json.empty` completion marker are reprocessed once. Budget for these model calls when upgrading.

### 4. Combine and deduplicate

```bash
uv run gifts pipeline combine
```

The pipeline applies [reviewed corrections](../src/foreign_gifts/pipeline/corrections.json) before comparing notices. It skips extraction for registered correction PDFs and ignores their old cached gift lists. You can rerun `combine` with the original extractions alone.

Each correction names its target notice and PDF URL. To register a new one, review both PDFs and add an amendment for each affected original row. Supply the original PDF page, a unique description fragment on that page, the correction PDF page and the fields to replace. Put one object in `replace` for each resulting gift. Each inherits the original fields unless explicitly changed. Pages start at 1. A missing or ambiguous match stops the run before it writes combined data.

With Federal Register metadata, `extract` and `combine` stop on unreviewed corrections in the input identified by title or document type. Pass `--metadata` to both commands if the manifest is outside `data/raw/federal_register.json`. Without metadata, only registered corrections can be recognized.

The first occurrence in one notice can match only the first occurrence in another, and so on. This preserves repeated rows within a notice. Matches require a full date, numeric amount and matching recipient, donor and description after normalizing case, spacing and punctuation. If the donor is redacted under 5 U.S.C. 7342, the three text fields must match exactly. Anonymous employee records stay separate. Circumstances and disposition can vary between reports.

For automatic matches the first document and page stay primary. Distinct citations, including correction pages, appear in `additional_sources`. Combined data retain all reported dispositions after corrections. Exports prefer a completed transfer when available.

After automatic matching, `combine` applies [reviewed merges](../src/foreign_gifts/pipeline/reviewed_merges.json). Check both PDF pages, including nearby rows and column boundaries, before adding a pair. Record the evidence in the [review log](duplicate-review.md). Select the primary report with the most useful details or updated disposition. Each rule requires the specified pages, date, amount and normalized text of both records. Missing matches stay separate and ambiguous matches stop the build. The reviewed CIA Rado bundle is a specific exception to the anonymous employee rule.

### 5. Enrich donor and recipient details

```bash
uv run gifts pipeline enrich --model claude-haiku-4.5
```

Asks the model to split `foreign_donor` into `donor_name` / `donor_title` / `donor_country`, and `name_and_title` into `recipient_name` / `recipient_title`.

This step checks donor and recipient details independently against `data/interim/enriched.json`. If one side is malformed or entirely blank, the next run retries just that side. An unnamed donor can still have a valid title or country. Standalone disclosure exemptions and anonymous agency employee labels are handled locally. Delete `data/interim/enriched.json` first if you want to force a full re-enrichment.

Each distinct donor/recipient string is sent only once per run, 3 at a time by default (`--workers` changes this). Rate-limited calls wait and retry automatically. Progress prints about every 10 seconds. Results are saved to `data/interim/enriched.json.partial.jsonl` as they arrive, so if a run is interrupted, run the same command again to resume. Both individual and batch responses must pass schema validation before checkpointing. Invalid checkpoint entries are retried.

For large runs on a Claude model, add `--batch` to use Anthropic's Message Batches API:

```bash
uv run gifts pipeline enrich --model claude-haiku-4.5 --batch
```

This costs half as much and usually finishes within an hour (24 hours at most). The batch keeps running at Anthropic if you stop the command or your computer sleeps; run the same command again to reconnect and collect the results. Failed items are retried the next time you run `enrich`.

### 6. Anonymize agency employees

```bash
uv run gifts pipeline anonymize
```

Blanks `donor_name`, `donor_title`, and `donor_country` wherever the recipient is listed as "An Agency Employee," to avoid identifying that person via their gift's donor.

### 7. Classify gifts

```bash
uv run gifts pipeline classify --batch
```

Asks the model for each description's gift type, individual items, materials, and how unusual it is. Results are saved in `data/classifications.json`, keyed by description, so each is paid for once. It works from the committed `data/gifts.json` by default, and resumes the same way `enrich` does. Use `--limit 50` to try it on a few first.

This step is optional. `build-db` types anything without a result using the rules in `src/foreign_gifts/pipeline/gift_types.py`, and records which was used in `classified_by`.

### 8. Build the database and exports

```bash
uv run gifts pipeline build-db
```

Adds the standard columns from the lookup tables in `data/reference/`, then writes `data/gifts.db` (with FTS5 full-text search enabled on the description/name/donor fields), `data/gifts.csv`, and `data/gifts.json`.

To apply an edited lookup table or new classifications without the interim files, rebuild from the committed data:

```bash
uv run gifts pipeline build-db --input data/gifts.json
```

The build derives `gift_kind` and standardizes `donor_country` using [the classification rules and country crosswalk](../src/foreign_gifts/normalization.py). It keeps the original country label in `donor_country_raw`. To update these fields after changing the rules, rerun `build-db` from the enriched cache. The default output paths also refresh `site/index.html` and `site/metadata.json`. Custom output paths and previews leave the site untouched.

Run `uv run gifts pipeline build-db --check-only` to preview the rebuild without writing SQLite, CSV or JSON exports. Both modes write a quality report beside the input, by default `data/interim/enriched.quality.json`. The report compares the prior SQLite snapshot with the proposed records by year, total value, missing dates and values, and notice coverage including secondary citations. Each gift counts once per notice it cites. On a first build the baseline is empty.

Check `issue_ids` for invalid dates and missing structured details. The report excludes intentionally withheld details from those lists. It also shows correction counts and possible duplicate pairs with matching dates and amounts plus either matching descriptions or matching parties. IDs refer to the proposed snapshot.

The 7,956-gift snapshot uses the printed organization names for the [U.S. Embassy in the Netherlands](https://www.govinfo.gov/content/pkg/FR-2018-01-11/pdf/2018-00365.pdf#page=17) and the [Agricultural Research Service](https://www.govinfo.gov/content/pkg/FR-2019-03-07/pdf/2019-04063.pdf#page=22). Record 4726 remains flagged. The [travel table](https://www.govinfo.gov/content/pkg/FR-2020-02-25/pdf/2020-03722.pdf#page=16) places the Seoul seminar in the donor column and the Korean Fair Trade Commission in the description. The source fields retain that wording and the structured donor fields are blank.

Both `build-db` and `pipeline all` stop before replacing exports if a previously represented year disappears or fewer gifts cite any notice. Inspect the report and source pages. If the reduction is intentional, use `uv run gifts pipeline build-db --allow-coverage-loss` to publish from the same cache. This flag only overrides coverage checks. The [notice coverage fixture](../tests/fixtures/notice_coverage.json) records the reviewed minimum counts for the published dataset. Update affected counts when accepting a verified reduction or adding a new notice.

Rebuilding an existing database reuses IDs for unchanged source rows. Corrected rows may receive new IDs. Use the document and page citations to trace a gift across releases.

### 9. Build the site data

```bash
uv run gifts pipeline build-site
```

```bash
uv run python -m http.server -d site
```

## Analyzing the result

```bash
uv run gifts stats
uv run gifts search --keyword painting --country France
uv run datasette data/gifts.db -m site/metadata.json
```

See [Analysis Features](analysis_features.md) for the full command and API reference.

## Best Practices

1. **Cost management**: `extract`, `enrich` and `classify` are the only stages that call an LLM. Test on a single PDF (`gifts pipeline extract data/raw/pdfs/<file>.pdf`) before running the full directory.
2. **Quality checks**: spot-check a sample of extracted records against the source PDF, especially for scanned/OCR'd pages.
3. **Re-running**: keep the intermediate directory to preserve completed pages and enrichment results.

## Troubleshooting

### LLM extraction errors

`extract` falls back to a plain JSON-array prompt if schema-based extraction fails, and validates both response formats against the gift schema. Failures are logged to stderr and retried on the next run. If a page consistently fails, check the OCR'd text quality or try a stronger model with `--model`.

### JSON parsing errors

Check the stderr output from `extract`/`enrich` for `[schema extraction failed: ...]` or `[fallback extraction failed: ...]` messages, which include the underlying error.

### Database errors

`build-db` expects the shape produced by `enrich` (`GiftRecord` fields, source document and page, plus `donor_name`/`donor_title`/`donor_country`/`recipient_name`/`recipient_title`). If it errors, check `data/interim/enriched.json` for missing fields.
