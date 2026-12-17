# edi2zotero

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25342964.svg)](https://doi.org/10.5281/zenodo.25342964)
[![Tests](https://github.com/AndrewsForestLTER/edi2zotero/actions/workflows/tests.yml/badge.svg)](https://github.com/AndrewsForestLTER/edi2zotero/actions/workflows/tests.yml)

`edi2zotero` keeps your site's data packages from the
[Environmental Data Initiative (EDI)](https://edirepository.org) in a Zotero
library, as **Dataset** items. There is one item per package, always on the
package's newest revision. People using your library can then filter by item
type to find your data next to your publications, and cite the current
version.

It works for any EDI scope: an LTER site (`knb-lter-xxx`), `edi`, or any
other scope that publishes to EDI.

## What it does

Each run:

1. Finds every revision of your scope's packages in
   [DataCite](https://datacite.org), where EDI registers a DOI for each
   revision. EDI's own API refuses anonymous requests, so DataCite is the
   source.
2. Keeps only the newest revision of each package.
3. Checks the result against EDI's public package list. A package EDI
   lists but DataCite lacks is reported, so you can raise it with EDI.
4. Scans your Zotero library and plans one action per package:

   | Status | Meaning |
   |---|---|
   | `create` | Not in Zotero yet. A Dataset item is created. |
   | `update` | In Zotero, but EDI has changed (for example a new revision). EDI's values are written. |
   | `adopt` | An item without the package tag already has one of the package's DOIs or its EDI landing-page URL. It becomes a Dataset, is updated from EDI and is tagged, instead of being duplicated. |
   | `unchanged` | Already matches EDI. |
   | `protected` | The matching item belongs to another tool (see [Sharing a library with another tool](#sharing-a-library-with-another-tool)). Reported, not touched. |
   | `duplicate` | Several items match one package. Reported: merge them in Zotero. |
   | `not-on-edi` | A tagged item whose package is no longer in DataCite. Reported, kept. |
   | `missing-from-datacite` | On EDI's package list but not in DataCite. Reported, not imported. |

5. Writes an audit workbook (`.xlsx`) with an `actions` sheet, a
   `skipped_datacite` sheet and a `summary` sheet.

**Nothing is written to Zotero unless you pass `--live`.** Nothing is ever
deleted.

### How items are tracked

Each item gets a tag with its package ID and no revision, for example
`edi:knb-lter-and.12197`. When EDI publishes revision 4, the same item is
updated to the new DOI, version, year and URL.

### Which fields EDI owns

EDI's values replace Zotero's for: title, authors, date, DOI, URL,
identifier (package ID with revision), version, repository, type ("Data
package"), abstract, language and rights. A field is only written when
DataCite has a value for it, so an empty DataCite field never blanks
something you typed in.

Everything else is yours: other tags, collections, notes, attachments and
other fields are kept.

## Install

Python 3.9 or later.

```bash
git clone https://github.com/AndrewsForestLTER/edi2zotero.git
cd edi2zotero
python3 -m venv venv
venv/bin/pip install -e .
```

## Set up

1. **Get a Zotero API key** at <https://www.zotero.org/settings/keys>,
   with write access to the library.
2. **Find the library ID.** For a group library, it's the number in the
   group's URL (`zotero.org/groups/1234567/...`). For your personal
   library, it's the userID shown on the keys page.
3. **Copy the config file** and fill it in:

   ```bash
   cp config.ini.example config.ini
   ```

   ```ini
   [Zotero]
   library_id = 1234567
   library_type = group
   api_key = ...

   [EDI]
   scope = knb-lter-xxx
   ```

`config.ini` holds your API key and is gitignored. Every setting can also be
given on the command line (`--library-id`, `--library-type`, `--api-key`,
`--scope`, ...). Run `edi2zotero --help` for the full list.

## Run

Try it on a test library first: create a private Zotero group, and point
`library_id` at it.

```bash
venv/bin/edi2zotero --config config.ini                          # dry run: review edi_zotero_audit.xlsx
venv/bin/edi2zotero --config config.ini --live --limit 5         # write the first 5, check them in Zotero
venv/bin/edi2zotero --config config.ini --live                   # write the rest
venv/bin/edi2zotero --config config.ini                          # check: everything unchanged
```

`--audit-path FILE` sets where the audit workbook goes.

### Keep the EDI items in one collection

By default the items go into the main library. To also keep them all in one
top-level collection, set `collection_name` in `[EDI]` (or pass
`--collection-name "EDI Data Packages"`). The collection is created on the
first live run if it doesn't exist. Items are only ever added to it.

### Sharing a library with another tool

If another tool manages some of your library's items, edi2zotero could
adopt one of them when its DOI matches a package. To prevent that, have the
other tool mark its items with a child note that starts with fixed text, and
set that text as `protect_note_prefix`. Those items are then reported as
`protected` and never changed.

For example, the Andrews Forest's
[db2bibtex](https://github.com/AndrewsForestLTER/db2bibtex) sync gives each
publication a note starting "Source DB:", so its config has:

```ini
[EDI]
protect_note_prefix = Source DB
```

### Run it on a schedule

`scripts/run_edi2zotero.sh` does a live run and writes a dated log and audit
to `logs/`, kept for 26 weeks. It reads `config.ini`, or the file named by
`EDI2ZOTERO_CONFIG`. For example, every Monday at 06:00:

```cron
0 6 * * 1  /path/to/edi2zotero/scripts/run_edi2zotero.sh
```

Before you schedule it, do one live run by hand and check the result.

## Good to know

- **Some DataCite records have no identifiers.** EDI registrations from
  about 2015 to 2021 sometimes have an empty identifier list. edi2zotero
  also searches by landing-page URL, so they are still found.
- **Edits made during a run are safe.** Every update carries the item
  version seen during the scan. If someone edits the item in the meantime,
  that update fails with a conflict (shown in the audit) instead of
  overwriting their change. The next run picks it up.
- **Empty the Zotero trash first** if it is large. The API still returns
  the notes and attachments of trashed items, which slows the scan.
- **Exit codes:** 0 = success, 1 = an error (including any item that
  failed to write), 2 = missing settings, 3 = a missing dependency.

## Development

```bash
venv/bin/pip install -e ".[dev]"
venv/bin/pytest
```

The tests mock DataCite and Zotero; they don't need network access or a
Zotero key.

## Citation

If you use edi2zotero, please cite it:

> Kennedy, A. edi2zotero: keep a site's EDI data packages in Zotero as
> Dataset items. Zenodo. https://doi.org/10.5281/zenodo.25342964

That DOI always resolves to the latest version. Each release also has its
own DOI (v1.0.0: 10.5281/zenodo.25342965). See [CITATION.cff](CITATION.cff),
or use "Cite this repository" on GitHub.

edi2zotero was first developed as part of
[db2bibtex](https://github.com/AndrewsForestLTER/db2bibtex) (v1.4.0).

This material is based upon work supported by the H.J. Andrews Experimental
Forest and Long Term Ecological Research (LTER) program under the NSF grant
LTER8 DEB-2025755.

## License

[CC0 1.0 Universal](LICENSE): dedicated to the public domain. You can copy,
change and use it for any purpose, without asking. Citing it is still
appreciated (see [Citation](#citation)).

Versions up to and including 1.0.0 were released under the MIT License.
