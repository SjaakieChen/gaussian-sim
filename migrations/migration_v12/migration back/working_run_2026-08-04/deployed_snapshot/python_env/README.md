# Python Automation Environment

## TMPython interpreter configuration

Use this TMPython interpreter section for all YASE sequences in this workspace:

```ini
[Python_310_PYTHON_AUTOMATION_INTERPRETER]
WorkingDirectory = "D:\TestMasterData\Process\Python_Automation\python_env"
PythonInterpreter = "D:\TestMasterData\Process\Python_Automation\python_env\.venv\Scripts\python.exe"
LogDirectory = "D:\TestMasterData\Process\Python_Automation\python_env\log"
```

The YASE `TMPython_ExecuteScript` statement must therefore use:

```xml
<Parameter Name="Interpreter" Description="TMPython.ini interpreter section." Type="String" Direction="Input" ValueType="Constant" NumericValue="0.0" StringValue="Python_310_PYTHON_AUTOMATION_INTERPRETER" />
```

Do not use the old `Python_37_PYTHON_AUTOMATION_INTERPRETER` or
`Python_310_ALIGNMENT_TEST` section names.

Python modules located directly in `python_env` are referenced in YASE without
the `.py` extension. For example, `json_write_extract.py` is configured as:

```xml
<Parameter Name="Module" Description="Python module." Type="String" Direction="Input" ValueType="Constant" NumericValue="0.0" StringValue="json_write_extract" />
```

Runtime logs and JSON test files should be written under:

```text
D:\TestMasterData\Process\Python_Automation\python_env\log
```
