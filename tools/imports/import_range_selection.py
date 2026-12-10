"""Render an in-memory draft selector for reset-qualified ledger ranges."""

from base64 import b64encode
from datetime import date
from hashlib import sha256
from html import escape
from pathlib import Path


SCRIPT = (Path(__file__).resolve().parents[1] / "imports/import-range-selection.js").read_text(encoding="utf-8")
SCRIPT_CSP = "'sha256-" + b64encode(sha256(SCRIPT.encode("utf-8")).digest()).decode("ascii") + "'"


def range_selector(rows):
    """Use the same completed scan summary as the surrounding dashboard."""
    options = []
    for reset, _, _, first, last in rows:
        try:
            if date.fromisoformat(reset).isoformat() != reset:
                continue
        except (TypeError, ValueError):
            continue
        if type(first) is not int or type(last) is not int or not 2 <= first <= last <= 2**32 - 1:
            continue
        options.append(f'<option value="{escape(reset)}" data-first="{first}" '
                       f'data-last="{last}">{escape(reset)}</option>')
    if not options:
        return '<p>Ledger range selection requires a discovered reset with observed ledger bounds.</p>'
    return (
        '<fieldset id="ledger-range-selection"><legend>Individual ledger ranges</legend>'
        '<p>Choose a reset and inclusive ledger bounds. Observed bounds may contain gaps; '
        'selection does not establish availability or start an import.</p>'
        '<p><label for="range-reset">Reset date for range</label> '
        '<select id="range-reset"><option value="">Choose a reset</option>'
        + "".join(options) + '</select></p>'
        '<p><label for="range-first">First ledger (inclusive)</label> '
        '<input id="range-first" type="text" inputmode="numeric" maxlength="10" disabled></p>'
        '<p><label for="range-last">Last ledger (inclusive)</label> '
        '<input id="range-last" type="text" inputmode="numeric" maxlength="10" disabled></p>'
        '<button id="range-add" type="button" disabled>Add range</button>'
        '<p id="range-status" role="status">Choose a discovered reset.</p>'
        '<ul id="range-list" aria-label="Selected ledger ranges"></ul>'
        '<p><label for="range-draft">Selected ranges (JSON draft)</label> '
        '<textarea id="range-draft" readonly rows="4" cols="40">[]</textarea></p>'
        '<h3>Resolved source objects</h3>'
        '<p id="range-resolution-status" role="status">Add a range to resolve source objects.</p>'
        '<h3>Estimates and assumptions</h3>'
        '<p id="range-estimates" role="status">No current estimate.</p>'
        '<p><label for="range-resolution">Source object plan (JSON)</label> '
        '<textarea id="range-resolution" readonly rows="8" cols="60"></textarea></p>'
        '<section aria-labelledby="range-confirmation-heading">'
        '<h3 id="range-confirmation-heading">Pre-import confirmation summary</h3>'
        '<p>Review the current resolved selection, whole-batch expansion, gaps, and available cost estimates. '
        'The summary is cleared whenever selection changes or resolution fails. Import execution is not enabled.</p>'
        '<ul id="range-confirmation" aria-label="Current import confirmation summary" aria-live="polite"></ul>'
        '</section>'
        '<noscript>JavaScript is required to edit this local draft.</noscript>'
        '</fieldset><script type="text/javascript">' + SCRIPT + '</script>'
    )
