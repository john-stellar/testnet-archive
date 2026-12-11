# Local development bootstrap

Start from a clean checkout on Linux, macOS, or Windows (WSL is also
supported). Install Python 3.12 and Node.js 22 using your preferred runtime
manager; the root version files are the shared source for this baseline
and its CI smoke check. Use the latest security patch within each
runtime family. Other Python versions remain covered by the existing
CI matrix.

From the repository root, with those runtimes on PATH:

```sh
python3.12 tools/development/bootstrap.py
.venv/bin/python -m unittest discover -s tests -t . -v
node --test tests/*.test.mjs tests/*/*.test.mjs
```

On Windows, use `py -3.12 tools/development/bootstrap.py` and
`.venv\Scripts\python.exe` for subsequent Python commands.
The bootstrap creates a new, ignored repository-local virtual environment
and installs the existing base, PostgreSQL, and pooling dependency
profiles together. It checks dependency compatibility with pip check.
It refuses to modify an existing environment; after a dependency change,
rename or remove only the old local .venv and run the bootstrap again.
A failed installation also requires a fresh environment.

The checked-in requirements pin direct Python dependencies; transitive
resolution and runtime patch releases can still vary by platform and date.
This baseline does not claim a byte-identical or fully offline environment.
For troubleshooting, record the exact resolved environment using
`.venv/bin/python -m pip freeze` and the Python and Node version commands.
Do not commit local environment contents or machine-specific snapshots.

## Optional services

- Frontend: run `.venv/bin/python -m http.server 8000 --bind 127.0.0.1 --directory web`
  and open http://127.0.0.1:8000.
- PostgreSQL: use the [separate local clusters](../postgres/README.md).
  Provide only disposable local credentials and explicitly select the
  testing cluster for database tests.
- Browser tests: install the same Playwright version used by CI with
  `npm install --no-save --no-package-lock playwright@1.56.1`, then
  `npx playwright install chromium`. On Linux, system libraries may
  require the documented Playwright installation with `--with-deps`.
  See the browser-regression workflow for its loopback server and test commands.

No production account, production data, hosted database, or API credential
is required for the baseline. The bootstrap installs packages but does not
start services, contact archive endpoints, or run imports. Some other CI
jobs deliberately test live public endpoints; those are separate from the
offline development smoke check.
