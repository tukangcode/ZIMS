# Phase 0 · What survives a ZIMS build?

Source snapshot [bb2c17c](https://github.com/tukangcode/ZIMS/tree/bb2c17ce01852209ff5aa0629e35a79e27fe18d8) from `before-christmas`. This is a format study and an offline experiment. The application has no new import or update command.

**Lilith can reuse archived media without downloading the original clips.** Its player manifest contains the ordered library and the paths needed to retrieve the packaged files. Some fields must be translated before feeding the current builder.

**Luna can reuse published pages.** Only the classic web mirror systematically records an original URL per HTML page. Several engines produce the same Wiki Reader layout. An editor can identify that layout more reliably than it can identify the original engine, input or crawl settings.

## Evidence

Run [the standalone probe](../tests/zim_roundtrip_probe.py) from the repository root in a fresh process with the project requirements and FFmpeg (lavfi, libx264 and AAC) on PATH.

```sh
python tests/zim_roundtrip_probe.py
```

Tested on Linux with Python 3.12, python-libzim 4.1.0, lxml 6.1.1, Pillow 13 and pypdf 6.21.4. The probe builds real ZIMs in a temporary directory and removes the generated inputs and workspaces before inspecting the output. It parses the JSON assignment in data.js without running JavaScript. It only handles its own tiny fixtures and loads those payloads into RAM.

| Sample | User entries | Front articles | Observation |
| --- | ---: | ---: | --- |
| Lilith YouTube, Classic, Minimal, each | 12 | 3 | MP4 + M4A, thumbnail, VTT, comments, two HTML stubs |
| Lilith YouTube with extras off | 10 | 3 | Cached VTT and comments excluded, description blank |
| M1 reader, M1 layout, M2 clean, M2 Next.js modules, M3 XML, each | 5 | 2 | Identical manifest key sets and article path pattern |
| M2 classic mirror, original and revised, each | 6 | 1 | Catalog, captured HTML homepage and CSS |
| M4 local course | 7 | 2 | HTML lesson, PDF and MP4 |
| M5 library | 8 | 4 | PDF, EPUB and Markdown articles, original PDF, full-text indexing disabled |
| Lilith append trial | 37 → 43 | 11 → 13 | Two new clips, two thumbnails and two HTML stubs |

All 15 archives passed libzim integrity checks. The probe also checks main targets, title indexes, 48 px illustrations, expected full-text index state and selected manifest references. Article counts describe these fixtures. They do not measure media or total file count.

### Two controlled update experiments

1. **Lilith.** Build ten distinct generated H.264 clips, including one with a caption, description, date, view count and comment. Delete the workspace. Read the manifest and payloads, reconstruct the known cache paths, generate two new clips and save to a second ZIM. The first ten records retained their order and values. Every old user entry except the two manifests was byte-identical. FFmpeg decoded all twelve streams. The original ZIM's SHA-256 stayed unchanged.
2. **Luna.** Build a homepage mirror from a local WARC, remove the WARC and workspace, change one sentence and its catalog excerpt, then package the six entries into a second ZIM. The resolved homepage stayed the same. Searching for `papaya` in libzim returned only the revised page in the new archive and no results in the original. The original file's SHA-256 stayed unchanged.

Both experiments use known fixtures, explicit paths and fresh output files. They show feasibility for these layouts. They do not establish automatic source recovery, general editing, streaming, Kiwix playback, large-file performance or compatibility with arbitrary third-party ZIMs. The Next.js fixture starts with extracted modules. Network crawls, live APIs and SCORM imports were outside the probe.

## Container conventions

The two writers are [Lilith build_zim](../lilith/pipeline.py) and [Luna package_workspace_to_zim](../luna/core/zim_builder.py). Both use libzim FileProvider, 1 MiB clusters and a staged output verified before replacement. They add file items and designate the main path. The tested content entries had no explicit redirects. The libzim main entry itself appeared as a redirect named `mainPage`. Read `archive.main_entry.get_item().path` for its destination. Do not use the redirect name as a workspace filename.

| Property | Lilith | Luna |
| --- | --- | --- |
| Main target | index.html | index.html or a captured site page |
| Front articles | Main and v/*.html | Main plus HTML/HTM under articles/, lessons/, wiki/, books/ or site/ |
| Titles | Library title, manifest title for stubs, basename otherwise | Main title, HTML title from first 16 KiB or filename-derived fallback |
| Full-text | Enabled | Configurable |
| Illustration | Optional, first sorted thumbnail in workspace | First usable asset image or generated badge when Pillow is available |
| Metadata | Title, slugified Name, Language, Date, optional Creator, Publisher, Description and Tags | Title, Name, Language, Date, Publisher (default Luna), Tags, optional Creator and Description |

Both truncate the language to three characters, derive Date at build time and map MIME by extension with an octet-stream fallback. Publisher can be customized or absent. Preserve actual metadata, illustration bytes, entry title, MIME, main target and index intent separately from player JSON. Regenerate derived indexes, counters and checksum. A valid checksum cannot establish that all links work.

**The proposed `_zims/project.json` would be omitted by both current writers.** Lilith uses an allowlist. Luna skips directories starting with an underscore, directories named raw, underscore-prefixed filenames and files ending in .sqlite, .db or .tmp. A separate packaging check with both `_zims/project.json` and `zims/project.json` retained only the latter in Luna and neither in Lilith. A future versioned project record needs explicit inclusion in both writers and a collision policy.

## Lilith recovery map

See [save_workspace_plan, build_manifest and build_zim](../lilith/pipeline.py), [the repackage job](../lilith/server.py) and [the terminal adapter](../zims_terminal/jobs.py).

The roots are `index.html`, `app.js`, `style.css`, `manifest.json` and `data.js`. The last contains `window.MANIFEST=<JSON>;` and drives the player. The packager reads manifest.json to select files and title the stubs. Verify the two objects agree before editing. A mismatch requires review.

| Archived value | Recovery action or limitation |
| --- | --- |
| title, channel, template, count, chipOrder, videos[] | Retain order. Check count against the array. Only used chips survive. A template label alone cannot reproduce custom UI files. |
| id, title, channel, tags, dur, desc | Map dur to duration. Preserve the ID. Use the original media without passing it through the download/encode path. |
| date, views, desc, channel | Cache fields are upload_date, view_count, description and uploader in meta/&lt;id&gt;.json. Extra metadata must be enabled to retain the extended fields. |
| src, size, is_audio | videos/&lt;id&gt;.mp4 or .m4a. Validate existence and size. The builder prefers MP4 and skips files below 1,000 bytes. |
| thumb, subTracks[], subs[] | Reuse thumbs/&lt;id&gt;.jpg if present. Use each exact subTracks.file including suffixes like .id-orig.vtt. subs alone loses filename detail. |
| commentCount, commentFile | Copy comments/&lt;id&gt;.json into the builder's meta/&lt;id&gt;.comments.json input when restoring. Only enabled, eligible comments survive, at most 100 sanitized author/text rows. |
| v/&lt;id&gt;.html | Searchable stub generated from the record, first caption track and comments. Keep the old bytes for unchanged records or regenerate consistently. |

Only manifest-referenced files in v/, videos/, thumbs/, subs/ and comments/ are selected. The workspace plan `categories.json`, raw `src/`, `meta/`, unused cache files, original local paths, source URLs and encoding options are absent from the normal packaged plan. A missing extra may have been disabled, unavailable or never requested. Avoid guessing which. The terminal adapter passes subs_enabled to fetch_video but currently omits options when calling build_manifest. Check actual tracks in the ZIM.

A YouTube-shaped ID is a candidate for a watch URL. A local `loc_` ID derives from a path and a [multisite](../lilith/plugins/multisite.py) `g_` ID derives from a URL. Neither stores its source string. Deduplicate within a verified source identity and flag ID collisions with differing payloads. Request source relinking only for operations that need it. Replaying the current Repackage endpoint with an empty workspace cannot recover this state.

## Luna recovery map

All observed templates load `window.LUNA_MANIFEST=<JSON>;` from root `data.js` alongside index.html, app.js and style.css. There is no separate root manifest.json in these samples. The manifest is a catalog. Enumerate the entire archive to find linked assets and preserve files outside the catalog.

| Layout and writer | Identifying data | What survives and what is missing |
| --- | --- | --- |
| Wiki Reader · [M1](../luna/engines/m1_html_stitcher/stitcher.py), [M2 clean or Next.js](../luna/engines/m2_warc_mirror/warc_mirror.py), [M3](../luna/engines/m3_mediawiki/mediawiki.py) | title, subtitle, categories, pages[]. Each row has slug, href, title, summary, excerpt, categories, headings, backlinks_count. | articles/&lt;slug&gt;.html and optional assets/. Only up to ten heading labels and a backlink count in each row. Rendered links can help reconstruct a graph. The manifest has no reliable source mapping, raw XML, revision history or original WARC. M1 layout also transforms HTML. M2 clean removes site/ before packaging. |
| Classic web · [M2](../luna/engines/m2_warc_mirror/warc_mirror.py) | title, subtitle, pages[] with href, orig_url, title, excerpt | site/&lt;host&gt;/… holds rewritten resources. The WARC importer processes HTTP 200 responses. A query becomes an eight-character digest in the local filename. Use orig_url for HTML pages. Other asset URLs, response headers, ETags and crawl history cannot reliably be reconstructed. Multiple records may share a path. |
| Course · [M4](../luna/engines/m4_elearning/elearning.py) | slug, title, subtitle, description, lessons[] with slug, module, title, kind, href, summary | Ordered lessons/ and optional assets/. HTML is rendered. Local PDF, MP4 and WebM are copied. SCORM project logic and original per-lesson URLs are absent from the manifest. Reordering may change generated slugs. |
| Document library · [M5](../luna/engines/m5_documents/documents.py) | ui_theme and pages[] with article fields plus author, format, cover, pages_count, chapters, size_mb, download_href | articles/ with optional assets/ and books/. Original PDFs survive via download_href. EPUB chapters and text/Markdown are rendered into HTML. The original EPUB container and Markdown source are absent. |

Treat Wiki Reader as a shared layout. Subtitle wording can suggest a producer, but guessing one could send an update to the wrong importer. Preserve existing hrefs when updating titles or inserting content. Recompute links, catalog text and indexes affected by edits.

## Two additional failure cases reproduced at this commit

- **Missing web assets despite a passing checksum.** Import a local WARC with a root HTML response referencing `/_next/app.js` and a second HTTP 200 JavaScript response at that path. The mirror rewrites the reference to `_next/app.js`. Luna's directory filter omits the script from the ZIM. Archive.check() still returns true. Report dangling dependencies before editing and compare against the baseline before saving.
- **M5 Markdown heading crash.** Build a document library with a single file containing `# One`, a blank line and `## Second`. [parse_document](../luna/core/html_cleaner.py) returns Markdown heading strings. The M5 manifest comprehension reads each as `h['text']`, raising TypeError before packaging. The passing library fixture uses heading-free Markdown. This source-import bug is independent of ZIM integrity.

## Phase 1 handoff

1. Inventory an archive read-only. Resolve the main target, list entries and redirects, record metadata, illustrations and index state. Bound manifest sizes and read media on demand. The in-memory fixture helper is unsuitable for user files.
2. Parse a strict JSON assignment without executing scripts. Validate field types, unique IDs, safe relative paths, references, count, sizes and manifest agreement. Reject traversal and detect case or normalization collisions before materializing files.
3. Return a layout and evidence per capability, including whether content is reusable, editable or requires a new source. Keep ambiguous, inconsistent and unknown archives inspectable. Avoid automatically fetching embedded URLs.
4. For later writes, default to a separate output, retain unknown entries or explicitly report unsupported features, compare unchanged payloads, test search and links, then validate playback in Kiwix. Test low disk space, cancellation, multi-gigabyte files and peak RAM before making storage or streaming claims.
5. For future native projects, explicitly version the engine, layout and stable item IDs. Save only approved source references and update metadata. Exclude credentials, signed query tokens, private paths and raw configuration. Existing archives must keep working without that record.
