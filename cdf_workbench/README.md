# cdf_workbench

Multi-function CDF file explorer for SciQLop.

## Screenshots

Browse a CDF's variables (with sparkline previews + data-quality bars),
inspect ISTP metadata, and plot straight onto a panel:

![CDF Workbench](docs/cdf-workbench.png)

## What it does

Open a CDF (local path, URL, or raw bytes via `pycdfpp`) and get a
workbench dock for it:

- **Variables**: the list shows each variable with its size (`NRV`: one record for the whole file), a small curve and, when something is
  missing, the share of valid values. The filter also reads descriptions and units.
- **Global attributes**: the page of the file. Where it is, its size, the time it covers, how it is
  stored, its attributes, and every ISTP problem found by AstraLint, grouped by rule. Click a problem
  to go to its variable, right-click it to read about the rule. *Export > ISTP problems as CSV…*
  writes the list to a file.
- **Attributes of a variable**: names of other variables are links, in both directions (*Used by*).
  Double-click to edit, right-click to copy or delete.
- **All attributes**: a table of every variable and every attribute. What is absent (`—`) or empty is
  seen at once. Edit a cell, set several at once, or copy to a spreadsheet and paste back.
- **Preview**: lines or spectrogram. A distribution has one menu per dimension (plot, sum, mean, or
  one value). A time variable shows the step between its records, so gaps and jitter are visible, and
  says how many times are repeated, backwards or missing.
  Big variables are read in the background.
- **Values**: every variable as the file holds it, text and labels included, one row per record with
  its time. Missing values are grey, out-of-range values orange, and *Next problem* goes to the next
  ones. *Go to* finds a record number or a time. Flags and status words can be read in hexadecimal or
  binary. Ctrl+C copies the selection for a spreadsheet.
- **Plot, console, export**: the menu beside *Plot* sends a variable to a panel, to the notebook
  console, or to a CSV or NumPy file.
- **Edit, save**: change attributes and values with undo, save a subset, compare compressions.
- **Check folder**: the ISTP and time problems of all the files of a folder. It lists the files first and
  reads them only when you click *Check*. The same problem in many files is one line. Double-click to
  open a file; export everything as CSV.
- **Compare**: two files, or a file with its new version. *Compare values* also finds which records
  differ, matched by time, and the largest change.
- **Files made again by a pipeline**: a bar tells when the open file changed on disk, with *Reload*
  (F5) and *See what changed*. Saving asks before replacing a newer version.

## Usage

1. Open SciQLop, then *CDF Workbench* in the toolbar or in the Tools menu.
2. Open a file with Ctrl+O, by dropping it, from its URL, or from the files opened last.
3. Click a variable. *Plot* opens it in a new panel.

## Development

```bash
pip install -e .
pytest cdf_workbench/cdf_workbench/tests/
```
