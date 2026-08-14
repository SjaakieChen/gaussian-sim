# Local Development Environment

Use the repo-local virtual environment for simulator, vision lab, and current
cleanroom tests:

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
  pytest
```

Check the environment:

```powershell
.\.venv\Scripts\python.exe -m pip check
```

Run the current vision and cleanroom smoke tests:

```powershell
.\.venv\Scripts\python.exe -m pytest `
  tests/test_vision_recognition_lab.py `
  tests/test_cleanroom_autofocus.py `
  tests/test_cleanroom_complaint_fixes.py `
  -q
```

The retained V15-V17 package commands are listed in `TESTING.md`.

Do not use the shared `C:\Main\Coding\DevTools\MiniConda\python.exe` for this
repo's vision stack. It contains unrelated packages with conflicting NumPy
requirements.
