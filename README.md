# All Foreign Gifts Around Us

> Structured data and a browsable dataset of tangible gifts given to U.S. federal employees by foreign governments, extracted from Federal Register notices.

[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.13+](https://img.shields.io/badge/python-3.13+-blue.svg)](https://www.python.org/downloads/)

## Overview

The Federal Register is the official journal of the United States government, which publishes various notices, rules, and regulatory information. Among these publications are reports detailing gifts received by U.S. government officials from foreign sources. Some presidential administrations are [better than others](https://oversightdemocrats.house.gov/news/press-releases/oversight-democrats-release-evidence-showing-trump-first-family-failed-to) about reporting these gifts. Gifts must be reported above a ["minimal value"](https://www.gsa.gov/policy-regulations/policy/personal-property-policy-overview/special-programs/foreign-gifts) that is reset every three years; it was $480 for 2023 through 2025. `data/reference/thresholds.csv` lists the earlier amounts.

This project uses [`llm`](https://llm.datasette.io/) to extract structured data from these unstructured Federal Register notices, via natural-pdf and any model `llm` supports — Claude (Anthropic) or a local model through Ollama. The result is a dataset you can query directly or browse online.

The [`site/`](site/) folder is a browsable version: filter by giver, recipient and type of gift, see trends over time, and find the unusual ones. To run it locally, build its data and serve the folder:

```bash
uv run gifts pipeline build-site
```

```bash
uv run python -m http.server -d site
```


## Quick Start

This project uses [uv](https://docs.astral.sh/uv/) for dependency and script management.

```bash
git clone https://github.com/dwillis/all-foreign-gifts-around-us.git
cd all-foreign-gifts-around-us
uv sync
```

Query the data that's already committed to the repo:

```bash
uv run gifts stats
uv run gifts search --keyword painting --country France
uv run gifts top-countries --limit 20
```

Or browse it locally with [Datasette](https://datasette.io/):

```bash
uv run datasette data/gifts.db -m site/metadata.json
```

## Project Structure

```
all-foreign-gifts-around-us/
├── src/foreign_gifts/       # Python package
│   ├── cli.py                #   `gifts` command-line entry point
│   ├── models.py             #   Pydantic schemas for gift records
│   ├── llm_client.py         #   Resolves models through the `llm` library
│   ├── pipeline/              #   fetch -> download -> extract -> combine -> enrich -> anonymize -> classify -> build-db -> build-site
│   └── analysis/               #   Statistics, classification, enrichment, visualization
├── data/
│   ├── gifts.db, gifts.csv, gifts.json  # Committed dataset
│   ├── reference/            # Hand-editable lookup tables: countries, people, offices, outcomes
│   ├── raw/                  # Source PDFs (regenerated, gitignored)
│   └── interim/              # Intermediate extraction JSON (regenerated, gitignored)
├── site/                     # Static site: plain HTML and JavaScript, no build tools
├── docs/                     # Setup and workflow guides
├── notebooks/                # Jupyter notebook for interactive analysis
└── tests/
```

## The Extraction Pipeline

Rebuilding the dataset from scratch runs through `uv run gifts pipeline <stage>`:

1. **`fetch`** — Query the Federal Register API for foreign-gifts notices.
2. **`download`** — Download the PDFs.
3. **`extract`** — Read each PDF with [natural-pdf](https://github.com/jsoma/natural-pdf), stripping headers and OCR'ing scanned pages, then extract gift records per page via an LLM using a Pydantic schema.
4. **`combine`** — Deduplicate records across documents and merge `disposition` values.
5. **`enrich`** — Use an LLM to split `foreign_donor` and `name_and_title` into structured donor/recipient name, title, and country.
6. **`anonymize`** — Blank donor details for anonymous "Agency Employee" recipients.
7. **`classify`** — Use an LLM to assign each description a gift type and score how unusual it is. Optional: descriptions without a result are typed by keyword rules.
8. **`build-db`** — Standardize names, countries, offices and outcomes with the tables in `data/reference/`, then write `data/gifts.db` (with full-text search enabled), `data/gifts.csv`, and `data/gifts.json`.
9. **`build-site`** — Write the JSON files the site loads.

Or run the whole thing at once:

```bash
uv run gifts pipeline all --model claude-haiku-4.5
```

### Choosing a model

Every pipeline stage that calls an LLM goes through [`llm`](https://llm.datasette.io/), so any model `llm` knows about works via `--model`:

```bash
# Anthropic (default: claude-haiku-4.5)
uv run llm keys set anthropic
uv run gifts pipeline extract data/raw/pdfs --model claude-sonnet-4.6

# A local model via Ollama
ollama pull qwen3.5:397b-cloud
uv run gifts pipeline extract data/raw/pdfs --model qwen3.5:397b-cloud
```

Set `GIFTS_MODEL` to change the default without passing `--model` every time. Run `uv run llm models` to see everything installed.

## Keeping the Data Current

The Federal Register publishes new gift notices periodically, often with a one- to two-year reporting lag, so `data/gifts.db` is a point-in-time snapshot rather than a live feed. To pull in anything new:

```bash
uv run gifts pipeline all
git add data/gifts.db data/gifts.csv data/gifts.json data/classifications.json
git commit -m "Update dataset through <calendar year>"
git push
```

This is cheap to re-run: `fetch`/`download`/`extract` only touch notices and PDFs you don't already have (`extract` skips a PDF if its output JSON already exists), `enrich` only sends *new* records to the LLM — it skips anything that already has `donor_name`/`recipient_name` filled in from a previous run — and `classify` only sends new descriptions. `combine` and `build-db` are pure local steps and always rebuild from everything on disk, so the output stays complete and deduplicated even though the LLM calls are incremental.

### Fixing a name, country or category

The standard columns come from CSV files in `data/reference/`. Edit one, then rebuild from the committed data; no extraction or LLM calls are needed:

```bash
uv run gifts pipeline build-db --input data/gifts.json
```

`uv run gifts pipeline standardize` reports how well the tables cover the data, including any country they don't recognize. `unusual_picks.csv` is the hand-picked part of the Unusual gifts page.

The Presidents page has its own tables. `administrations.csv` says which years in office are fully reported, so update `full_years` as new notices arrive. `first_families.csv` lists who counts as family, and `cpi.csv` needs a row for each new year.

### Publishing the site

[`.github/workflows/pages.yml`](.github/workflows/pages.yml) builds the site's data and deploys it whenever a change to the data or site reaches `main`. This needs one setting, once: **Settings → Pages → Source → GitHub Actions**.

## Data Schema

| Field | Description |
|-------|-------------|
| `name_and_title` | Recipient's full name and title, as printed |
| `recipient_name` / `recipient_title` | Recipient name (honorifics removed) and title |
| `gift_description` | Description of the gift |
| `received` | Date received (yyyy-mm-dd) |
| `estimated_value` | Estimated value in USD |
| `disposition` | What happened to the gift (e.g. "Transferred to NARA") |
| `foreign_donor` | Donor's full name, title, and country, as printed |
| `donor_name` / `donor_title` / `donor_country` | Donor name, title, and country |
| `circumstances` | Stated reason the gift was accepted |
| `year` / `date_precision` / `administration` | Year received, how exact the date is, and the president at the time |
| `term_year` / `first_family` | Year in office, and whether the gift went to the first family (`core`, or `staff` for relatives on the White House staff) |
| `value_2024` | Estimated value in 2024 dollars |
| `donor_type` | `country`, `international`, `withheld` or `unknown` |
| `donor_country_std` / `donor_iso3` / `donor_region` | Merged country name, code and region |
| `donor_name_std` / `recipient_name_std` | Names merged across spellings; joint givers or recipients are separated by `; ` |
| `recipient_group` | Recipient's office, inferred from the title |
| `gift_type` / `other_types` / `gift_kind` | Main type, other types in the same gift, and `tangible` or `travel` |
| `items` / `materials` | Individual objects and notable materials |
| `unusual_score` / `unusual_reason` | LLM's 1–5 score and why; blank until `classify` has run |
| `classified_by` | `llm` or `rules` |
| `disposition_category` | Disposition grouped into a few outcomes |
| `duplicate_of` | `id` of the first listing, when a gift was printed twice |

## Analysis Features

```bash
uv run gifts stats
uv run gifts search --keyword painting --country France
uv run gifts search --min-value 5000 --recipient Biden
uv run gifts top-countries --limit 20
uv run gifts top-recipients --limit 15
uv run gifts valuable --limit 10
uv run gifts categories
uv run gifts classify "Gold necklace with diamonds"
uv run gifts export --format csv --output out.csv
uv run gifts visualize --type dashboard   # requires: uv sync --group dev
```

Programmatically:

```python
from foreign_gifts.analysis.analyzer import GiftsAnalyzer
from foreign_gifts.pipeline.gift_types import classify_by_rules

analyzer = GiftsAnalyzer()  # defaults to data/gifts.db
stats = analyzer.get_summary_statistics()
top_countries = analyzer.get_top_donor_countries(limit=20)

result = classify_by_rules("Gold necklace with diamonds")
```

An interactive walkthrough of all of this lives in [`notebooks/gift_analysis.ipynb`](notebooks/gift_analysis.ipynb) (`uv run --group dev jupyter notebook notebooks/gift_analysis.ipynb`). See [docs/analysis_features.md](docs/analysis_features.md) for the full reference.

## Documentation

- [Setup Guide](docs/setup.md)
- [Workflow Guide](docs/workflow.md) — running the extraction pipeline stage by stage
- [Analysis Features](docs/analysis_features.md)
- [Contributing Guide](CONTRIBUTING.md)

## Caveats

- The dataset is scoped to gifts received in 2005 or later. A small number of notices include scattered "gifts received in previous years" catch-up entries reaching back to the 1970s; `build-db` drops these (see `MIN_YEAR` in `src/foreign_gifts/pipeline/database.py`).
- Reporting completeness varies by administration; a gap in a given year likely reflects a reporting delay, not an absence of gifts.
- Values recorded as ranges (e.g. "$1,000–$1,500") resolve to the low end; vague values ("Unknown", "In appraisal process") are left blank.
- Donor/recipient name, title, and country are parsed from free text by an LLM and may occasionally misparse unusual formatting.

## License

This project is licensed under the MIT License — see [LICENSE](LICENSE) for details. The underlying data is a work of the U.S. Government and is in the public domain.

## Acknowledgments

- Data source: [Federal Register](https://www.federalregister.gov/)
- Built with [uv](https://docs.astral.sh/uv/), [llm](https://llm.datasette.io/), [natural-pdf](https://github.com/jsoma/natural-pdf), and [Datasette](https://datasette.io/)

---

**Note**: This project is for educational and transparency purposes. The data is publicly available from the Federal Register.
