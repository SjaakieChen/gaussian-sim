"""Minimal TMPython JSON extraction example for YASE/TestMaster."""

from tmpython.statement import TMPythonStatementJ


class JsonWriteExtract(TMPythonStatementJ):
    """Extract a few values from the JSON object supplied by YASE."""

    def run(self, params_in):
        item = params_in.get("item", {})

        return {
            "name": item.get("name", ""),
            "x_um": item.get("x_um", 0.0),
            "enabled": item.get("enabled", False),
            "status": "JSON extracted successfully",
        }
