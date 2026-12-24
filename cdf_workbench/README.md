# cdf_workbench

Multi-function CDF file explorer for SciQLop.

## Screenshots

Browse a CDF's variables (with sparkline previews + data-quality bars),
inspect ISTP metadata, and plot straight onto a panel:

![CDF Workbench](docs/cdf-workbench.png)

## What it does

Open a CDF (local path, URL, or raw bytes via `pycdfpp`) and get a
workbench dock for it:

- **Variables**: the list shows each variable with its rank, a small curve and, when something is
  missing, the share of valid values. The filter also reads descriptions and units.
- **Global attributes**: the page of the file. Where it is, its size, the time it covers, how it is
  stored, its attributes, and every ISTP problem found by AstraLint. Click a problem to go to its
  variable. *Export > ISTP problems as CSV…* writes the list to a file.
- **Attributes of a variable**: names of other variables are links, in both directions (*Used by*).
  Double-click to edit, right-click to copy or delete.
- **Preview**: lines or spectrogram. A distribution has one menu per dimension (plot, sum, mean, or
  one value). A time variable shows the step between its records, so gaps and jitter are visible.
  Big variables are read in the background.
- **Values**: every variable as the file holds it, text and labels included, one row per record with
  its time. Missing values are grey, out-of-range values orange, and *Next problem* goes to the next
  ones. Ctrl+C copies the selection for a spreadsheet.
- **Plot, console, export**: the menu beside *Plot* sends a variable to a panel, to the notebook
  console, or to a CSV or NumPy file.
- **Edit, compare, save**: change attributes and values with undo, compare two files, save a subset,
  compare compressions.

## Usage

1. Open SciQLop, then *CDF Workbench* in the toolbar or in the Tools menu.
2. Open a file with Ctrl+O, by dropping it, from its URL, or from the files opened last.
3. Click a variable. *Plot* opens it in a new panel.

## Development

```bash
pip install -e .
pytest cdf_workbench/cdf_workbench/tests/
```
