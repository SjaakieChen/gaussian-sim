# Local Development Environment

Use the repo-local virtual environment for current cleanroom tests:

```powershell
.\.venv\Scripts\Activate.ps1
python --version
```

The expected local version is:

```text
Python 3.10.4
```

That matches the verified Python Automation machine configuration more closely
than the shared MiniConda Python 3.11 environment.

Install or refresh the local packages with:

```powershell
.\.venv\Scripts\python.exe -m pip install --upgrade `
  "numpy>=2.2,<2.3" `
  "matplotlib>=3.10,<3.11" `
  "opencv-python-headless>=4.10,<5" `
  "scikit-image>=0.25,<0.26" `
  "scipy>=1.15,<1.16" `
  pytest
```

Check the environment:

```powershell
.\.venv\Scripts\python.exe -m pip check
```

Run the current cleanroom smoke tests:

```powershell
.\.venv\Scripts\python.exe -m pytest -q --basetemp .pytest-tmp-current
```

Deferred alignment, Vision Lab, autofocus-sandbox, and simulator tests are
listed in [TESTING.md](TESTING.md), together with the retained V18/V20 and
current V21 package-validation commands.

Do not use the shared `C:\Main\Coding\DevTools\MiniConda\python.exe` for this
repo's vision stack. It contains unrelated packages with conflicting NumPy
requirements.
