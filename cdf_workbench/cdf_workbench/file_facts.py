"""What a file is, before its global attributes: where, how big, how stored, what time it covers."""
from __future__ import annotations
import os
from collections import Counter
from typing import Optional

import numpy as np
import pycdfpp
from PySide6.QtCore import QLocale

from .document import Document
from .edits import TIME_TYPES, datetimes
from .memory import READ_AT_ONCE_BYTES, decoded_nbytes, format_bytes
from .presentation import compression_name
from .recent import without_secrets

_KINDS = ("data", "support_data", "metadata")
# A missing time is stored as year 0, 1707 or 9999, according to its type.
_PLAUSIBLE_TIMES = np.datetime64("1950-01-01"), np.datetime64("2100-01-01")


def _attribute_text(var, name: str) -> str:
    return str(var.attributes[name].value) if name in var.attributes else ""


def _main_time_variable(doc: Document) -> Optional[str]:
    """The time most variables depend on."""
    used = Counter(name for _, var in doc.items()
                   if (name := _attribute_text(var, "DEPEND_0")) in doc and doc[name].type in TIME_TYPES)
    return used.most_common(1)[0][0] if used else None


def _time_covered(doc: Document) -> str:
    name = _main_time_variable(doc)
    if name is None:
        return ""
    size = decoded_nbytes(doc[name])
    if size > READ_AT_ONCE_BYTES:
        return f"Select {name} to read it ({format_bytes(size)})"
    times = datetimes(doc[name].values)
    times = times[(times > _PLAUSIBLE_TIMES[0]) & (times < _PLAUSIBLE_TIMES[1])]
    if not times.size:
        return ""
    first, last = (t.astype("datetime64[ms]") for t in (times.min(), times.max()))
    return f"{first} to {last}"


def _variables(doc: Document) -> str:
    kinds = Counter(_attribute_text(var, "VAR_TYPE") or "without VAR_TYPE" for _, var in doc.items())
    ordered = [kind for kind in _KINDS if kind in kinds] + [kind for kind in kinds if kind not in _KINDS]
    return f"{len(doc.variables)} ({', '.join(f'{kinds[kind]} {kind}' for kind in ordered)})"


def _storage(doc: Document) -> str:
    properties = doc.properties
    checksum = properties.checksum.name.removesuffix("_checksum")
    compression = compression_name(properties.compression.name)
    return ", ".join((f"{properties.majority.name} major", f"{properties.encoding.name} encoding",
                      "no compression" if compression == "none" else f"{compression} compression",
                      f"{checksum} checksum"))


def file_facts(doc: Document, source: str) -> dict[str, str]:
    size = os.path.getsize(source) if os.path.isfile(source) else None
    facts = {
        "File": without_secrets(source) or "Not saved yet",
        "Size": QLocale.c().formattedDataSize(size, 1, QLocale.DataSizeSIFormat) if size is not None else "",
        "Time covered": _time_covered(doc),
        "Variables": _variables(doc),
        "Storage": _storage(doc),
    }
    return {name: text for name, text in facts.items() if text}
