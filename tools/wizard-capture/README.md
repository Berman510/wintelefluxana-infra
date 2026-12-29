# Install wizard screenshots

These are the questions `install.ps1` asks in the console. Since 2.0 the setup window asks them first; this tool does not
capture that window. `get-started.html` shows the console questions of a release, one question per image
(`site/assets/img/wizard-*.png` and their WebP copies). They are not mock-ups: `capture.py` runs the
release's own wizard code in a hidden console, answers a first local install, captures each question
and finally chooses **Cancel**, so nothing is installed or changed on the PC.

How it works:

- `wizard-harness.ps1` imports the release's modules and calls `Invoke-InstallWizard` the way
  `install.ps1` does for a new install: no previous install, `install.ps1`'s own parameter defaults,
  the tray preselected, frame capture off (as when PresentMon is not on the PC). It only collects
  answers and prints them; it never runs the installer.
- `capture.py` starts it in a pseudo-console (ConPTY, through `pywinpty`), reads the output with a
  terminal emulator (`pyte`), presses the keys, and draws each screen with Pillow in Consolas with the
  Windows console colours. The text and colours are exactly what the wizard printed; the window frame
  is not included.

Refresh them when the wizard changes in a release (Windows, Python 3.12 or later, in a scratch folder):

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install pywinpty==3.1.2 pyte==0.8.2 pillow==13.0.0
git -C <app checkout> archive vX.Y.Z src | tar -x -C release
.\.venv\Scripts\python tools\wizard-capture\capture.py out release\src
```

Then look at every image (the website's rule: no host names, user names, paths, addresses, serial
numbers or tokens), copy the ones the page uses to `site/assets/img/`, update their `width` and
`height` in `get-started.html`, and record them in `security/reviewed-images.json`.
`python scripts/check-site.py` fails until every new image is recorded.
