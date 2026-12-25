# CDF Workbench backlog

Goal: a full CDF IDE inside SciQLop — read, edit, compare, convert.
Several items port features from the CDFpp Explorer (WASM demo, `CDFpp/docs/explorer.rst`).

Size: S = under a day, M = a few days, L = a week or more.
Order inside each section is the suggested build order.

## Read

- [x] **R1 — Plot variables of rank > 2** (M) — `reduce.py`, `axis_bar.py`
  Today `_is_plottable` rejects ndim > 2, so particle distributions can't be plotted.
  One menu per dimension, named after its `DEPEND_k`: *plot* (becomes y axis, only one), *sum*, *mean*, *= value* (slice).
  Default: energy plotted, other dims summed → omnidirectional energy spectrogram.
  FILLVAL / out-of-range values skipped in sums and means.
  The result is a 2D array, so preview, "Plot in New Panel" and "Send to Console" work unchanged.
  Port of CDFpp `d640f2b`.
  Done. Per-axis sum / mean (sums run before means). "Send to Console" still sends the full variable.
  Not checked on screen: the offscreen test run has no QRhi, so only the preview's plot type and data were verified.
- [x] **R2 — Y axis log/linear override** (S) — "log y" checkbox, `PlotBundle.with_y_scale`
  Toggle above the preview; overrides `SCALETYP`.
  On log, values ≤ 0 are hidden. A spectrogram whose bins include ≤ 0 (e.g. azimuth) stays linear.
  Port of CDFpp `ba289d9`.
- [x] **R3 — Open URL** (S) — URL field on the "+" page, downloads off the GUI thread
  Menu entry / input for an http(s) CDF. `loader._load_url` already exists; only drag-and-drop text reaches it today.
- [x] **R4 — Example files** (S) — `open_page.EXAMPLES`, CDFpp's six + an FPI distribution
  A few public SPDF files (ACE MFI, MMS FPI, THEMIS) on the "+" tab to start from.
  Port of CDFpp `4178582`.
- [x] **R5 — Clear error on very large files** (S) — `memory.py`, per variable read
  Estimate memory before loading; refuse with a message saying how much is needed.
  Port of CDFpp `faaf795`.
  Done per variable, not per file: files load lazily, the memory goes when values are read
  (preview, plot, console, quality analysis). The message shows under the preview.

## Bugs

- [x] **B1 — No preview when DEPEND_1 is a text variable** (S)
  ACE `BGSEc` has `DEPEND_1 = cartesian`, a CDF_CHAR variable. `_read_depend_1` calls `.astype(float64)` on it and raises.
  Treat a text DEPEND_1 as labels, not as a y axis.
- [x] **B3 — Component labels not reversed with a descending DEPEND_1** (S)
  `_make_ascending` flipped the columns but not the labels.
- [x] **B4 — Is pycdfpp lazy loading thread-safe?**
  Yes, per CDFpp's author: the worker and the GUI may load values from the same CDF concurrently.
- [x] **B2 — No quality report for CDF_EPOCH16 files** (S)
  `AnalysisWorker` cast epochs with `astype("datetime64[ns]")`: wrong dates for TT2000/EPOCH, a swallowed error for EPOCH16.

- [x] **B5 — Same file in two tabs** (S)
  Opening a path twice, or Save As onto a path another tab owns: the last save silently wins.
  Done: an open source just shows its tab (real path, so symlinks match); Save As onto another tab's file is refused.
- [x] **B6 — URL downloads can't be cancelled or deduplicated** (S)
  Clicking an example twice downloads it twice into memory; one finishing clears the other's status.
  Done: one download per URL, the status lists all in flight, "Cancel downloads" stops them at the
  next 1 MiB chunk.
- [x] **R6 — What a summed distribution means** — decided: keep the sum and the variable's UNITS.
  Summing angle bins is how omni spectrograms are built, and real distributions rarely have fill per bin.
  The reduction is generic (not only particle distributions), so it can't know how a sum changes units.

## Edit

A `pycdfpp.CDF` is mostly immutable (no rename, no attribute delete, no overwrite).
So we don't edit it. We load it into our own model, edit the model, and build a fresh CDF on save.

- [x] **E1 — Document model** (M) — `document.py`
  Frozen `Document` / `Variable` / `Attribute`; values stay lazy; `to_cdf` rebuilds a CDF.
  Every CDFpp test file round-trips (types, shapes, NRV, per-variable compression, attributes, values).
  Views read the document; `DocumentSession` tracks modified state; tab title gets `•`.
  With pycdfpp >= 0.18 nothing is lost on save: file compression and level, majority, encoding, checksum,
  declared attribute order, and per variable compression level, sparse/virtual records and pad value.
  Every attribute is written from its values (CDF_BYTE and empty ones included).
- [x] **E2 — Save / Save As** (S) — depends on E1 — `DocumentSession.save`, tab right-click menu
  `pycdfpp.save(to_cdf(doc), path)`, then `session.mark_saved()`. Ctrl+S / Ctrl+Shift+S. URL-opened files only get Save As.
  Closing a modified tab asks Save / Discard / Cancel.
  `to_cdf` holds a second copy of all values; try `add_variable(..., copy=False)` for numeric variables.
  Quitting SciQLop with unsaved tabs asks Save all / Discard / Cancel (an event filter on the main
  window: SciQLop has no quit-veto hook for plugins; one would be cleaner).
- [x] **E3 — Undo / redo** (S) — depends on E1 — `DocumentSession.undo/redo`, Ctrl+Z / Ctrl+Shift+Z
  Documents are immutable, so undo is a list of past documents and an index. No per-edit undo commands.
- [x] **E4 — Edit attributes** (M) — depends on E3 — `edits.py`, `attribute_dialog.py`
  Edit, add, delete global and variable attributes in the inspector.
  Typed entries (CDF_CHAR, numeric, epoch) — keep the type unless the user changes it.
  Global attributes whose entries have different types keep each entry's type unless one is chosen.
- [x] **E5 — Rename / delete variables** (S) — depends on E3 — tree right-click menu
  Rename also updates `DEPEND_*`, `LABL_PTR_*`, `DELTA_*_VAR` references in other variables (ask first).
  Delete warns when other variables reference it.
- [x] **E6 — Create variables** (M) — depends on E3 — `variable_dialog.py`, `edits.new_variable`
  From the console (`plugins.cdf_workbench.add_variable(name, array, attrs)`, SciQLop proxies it to
  the GUI thread) and from a dialog (type, NRV, 1D values; other shapes go through the console).
- [x] **E7 — Live lint** (S) — depends on E2
  Re-run AstraLint on `to_cdf(doc)` after each edit (debounced), update inspector badges.
  Done: 1 s after the last edit, lint `to_cdf(doc)` bytes; URL files are linted from memory.
  An unmodified local file is linted from disk, at any size; an edited one when its serialized copies fit
  in free memory. Run for real by a test whenever astralint is installed.
- [x] **E8 — Edit values** (L) — depends on E3 — variable right-click "Edit values…", `values_dialog.py`
  Table editor for small / NRV variables (labels, support data). Large record variables stay read-only.
  Done up to 10,000 cells: text, integer, real and time types; NRV variables shown as one column;
  a bad cell is named and the dialog stays open; longer labels widen the string length.

## Compare

- [x] **C1 — Compare two files** (L) — `diff.py`, `compare_view.py`, tab right-click "Compare with"
  Variables added / removed / renamed, attributes changed, word-level highlight of changed text.
  Inline and side-by-side views; "hide identical" filter on by default.
  Entry: "Compare with…" in the tab context menu, picking another open tab or a file.
  Port of CDFpp `411e53b`…`9955bf4`, `f3f9a4d`, `d7bf3b3`. Use stdlib `difflib`.
  Done: structure first; values on demand since 2026-12-25 (that reads both files whole). Shapes are compared per record,
  so two days of one product match. A rename needs a shared attribute, not just the same type and shape.
- [x] **C2 — Copy across** (M) — depends on C1, E4
  From the diff, copy an attribute / attribute set from the reference file into the edited one.
  Done: "← copy" links per attribute, "← copy all" per variable, "← copy variable" for variables only in
  the reference, "← rename to …" on renamed variables (references updated). Each is an undoable edit
  of the tab the comparison started from.

## Convert & export

- [x] **X1 — Codec comparison** (M) — depends on E2 — tab right-click / toolbar "Compare compression algorithms…"
  Re-encode with each pycdfpp `CompressionType`, show resulting sizes, save the chosen one.
  Run in a worker thread; big files take a while.
  Done: every pycdfpp codec is tried (Huffman ones report "can't write"), read back and checked
  bit-identical; "Use selected codec" is an undoable edit, saved by the next Save. 90 MB FPI file: ~5 s.
  Port of CDFpp `bcd6b00`, `4a7b232`.
- [x] **X2 — Export structure as YAML** (S) — tab right-click, built from the document (no values read)
  Variables + attributes, no data. Start from `pycdfpp.to_dict_skeleton`.
  Port of CDFpp `6f17d37`.
- [x] **X3 — Export variable data** (S) — variable right-click "Export data…": CSV, or .npz with the axes
  CSV / `.npy` of the plotted (masked, reduced) data, next to "Send to Console".
- [x] **X4 — Save subset** (S) — depends on E2 — tab right-click
  Pick variables (auto-include their `DEPEND_*` / label vars), save a copy via `pycdfpp.filter_cdf`.

## Not planned

- Explorer's spectrogram/line-plot performance work: SciQLopPlots already does it natively.
- Shareable `?url=` links: no equivalent in a desktop app.

## Review of 2026-12-24 (local, not released)

Done: values table, page of the file (facts, all ISTP problems), links both ways, search in descriptions,
files opened last, background reading of big variables, preview of time variables.
Fixed: `CDF_EPOCH` could not be previewed, times stored as (n, 1) broke every plot, valid limits given per component
used only the first one, NaN was not counted as missing, plots failed after editing the times, a text padding that is
not UTF-8 prevented opening a file.
Every variable of 34 files of the compression corpus was previewed and listed without an error.

- [x] **U1** Typing a filter that hides the selected variable no longer selects and reads another one.
- [x] **U2** Real AstraLint reports (0.10.0, 40 files): problems of an attribute now belong to their variable, the rule
  number is no longer empty, one crashing rule no longer hides the whole report. Rare crash of SciQLop at the end of a
  check fixed (`QProcess` freed twice).
- [ ] **U3** (S) Not looked at in SciQLop 0.13: the workspace at hand has pycdfpp 0.11, the plugin needs 0.18.
- [ ] **U4** (S) pycdfpp: reading `pad_value` raises `UnicodeDecodeError` on a text variable padded with bytes F0
  (rbspa_rel04_ect-hope-sci-l2sa_20180101_v6.2.0.cdf, `Detector_LABL`). Saving then writes the default padding.
  Reported to the CDFpp session on 2026-12-24. There, on the unmerged branch `fix/text-not-utf8`: text values that are
  not UTF-8 are readable, a text padding can be set. Chosen by the user on 2026-12-24: `pad_value` returns `bytes` when
  the padding is not valid UTF-8, done there in 7758c8d, not
  released. Once a pycdfpp release has it, require that
  version, drop the workaround `pad_value_of` in `document.py`, and check that a `bytes` padding is shown and saved.
- [ ] **U5** (S) `lint.py` runs the rules one by one when AstraLint crashes. Fixed in AstraLint by its commit bedcc9f, not
  released on 2026-12-24. Once a release has it, require that version and drop `_issues_of_rule`.

## Files made by pipelines, 2026-12-25 (local, not released)

Asked for engineers who make CDF files or dig into them, and scientists of the ground segment.
Done:

- A file rewritten shorter while open killed SciQLop (mapped file read past its end). Files up to 30 MiB are now read
  whole when opened (`loader.open_document`), bigger ones are checked before each read. Bar, Reload (F5), See what
  changed. Saving goes through a private file beside the target (`disk_file.save_cdf`).
- Compare values (`compare_values.py`), time checks (`quality.analyze_times`), Go to, hexadecimal and binary, ISTP
  problems by rule, table of all attributes (`attribute_table.py`).

Next:

- [x] **P1** Check a whole folder (2026-12-25): `folder_check_view.py` lists the files, `folder_check.py` has them read
  by up to 4 processes running `check_files.py`. User's rule: never open the files of a folder unless the user asks,
  so a new or dropped folder is only listed.
- [ ] **P2** (M) New file from a model: structure and attributes of an open file or of a YAML structure, without its
  records. The YAML export exists, the way back does not.
- [ ] **P3** (S) Plot the same variable of two files, or old and new values, on one panel from the comparison.
- [ ] **P4** (S) A big file (over 30 MiB) cut short exactly while a variable is being read can still kill SciQLop: the
  check is made before the read. Needs a safe read in pycdfpp.
- [ ] **U6** (S) Text that isn't UTF-8 is written as UTF-8 by the next pycdfpp, with a `pycdfpp.NotUtf8Warning` raised
  before the file is opened (CDFpp PR 142, not merged on 2026-12-25). Show that warning to the person saving, since the
  text of the file changes. Paddings are still kept byte for byte.
