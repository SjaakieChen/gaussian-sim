"""YASE source bytes, not duplicate generated programs, define execution."""
import hashlib
from pathlib import Path
import sys

import pytest

PYTHON_ENV = Path(__file__).resolve().parents[1] / "python_env"
sys.path.insert(0, str(PYTHON_ENV))

import standard_cleanroom_xseq_adapter as adapter
from xseq_program_source import PROGRAM_SOURCES, load_source, source_path


def write_source(path, text="First"):
    raw = ('<?xml version="1.0" encoding="ISO-8859-1"?>\r\n'
           '<Sequence><Statement Label="begin" Name="SetStrConst" Library="String">'
           f'<Parameter Name="String" Type="String" Direction="Input" StringValue="{text}"/>'
           '</Statement></Sequence>').encode("iso-8859-1")
    path.write_bytes(raw)
    return raw


def test_native_encoding_labels_and_parameters_are_read_directly(tmp_path):
    path = tmp_path / "source.xseq"
    raw = write_source(path, "10 µm")
    program = load_source(path, program_id="source")
    assert program["source_format"] == "yase_xseq"
    assert program["source_sha256"] == hashlib.sha256(raw).hexdigest()
    assert program["labels"] == {"begin": 0}
    assert program["statements"][0]["parameters"][0]["StringValue"] == "10 µm"
    assert program["statement_count"] == 1
    assert list(tmp_path.iterdir()) == [path]


def test_cache_uses_source_bytes_and_returned_views_cannot_change_program(tmp_path):
    path = tmp_path / "source.xseq"
    write_source(path)
    first = load_source(path)
    first["statements"][0]["name"] = "Corrupted"
    first["labels"]["other"] = 0
    unchanged = load_source(path)
    assert unchanged["statements"][0]["name"] == "SetStrConst"
    assert unchanged["labels"] == {"begin": 0}
    write_source(path, "Second")
    changed = load_source(path)
    assert changed["source_sha256"] != unchanged["source_sha256"]
    assert changed["statements"][0]["parameters"][0]["StringValue"] == "Second"


@pytest.mark.parametrize("source,match", [
    ('<Other/>', "Sequence root"), ('<Sequence/>', "no statements"),
    ('<Sequence><Statement Name="A" Label="same"/><Statement Name="B" Label="same"/></Sequence>', "Duplicate YASE label"),
    ('<Sequence><Statement Name="A"><Parameter Name="x"/><Parameter Name="x"/></Statement></Sequence>', "parameter names"),
])
def test_malformed_xseq_fails_instead_of_running_partial_program(tmp_path, source, match):
    path = tmp_path / "source.xseq"
    path.write_text(source)
    with pytest.raises(ValueError, match=match):
        load_source(path)


def test_active_program_rejects_source_edits_before_next_step(tmp_path, monkeypatch):
    path = tmp_path / "source.xseq"
    raw = write_source(path)
    monkeypatch.setattr(adapter, "_program_path", lambda program_id: path)
    state = adapter.initial_state("source")
    assert state["program_digest"] == hashlib.sha256(raw).hexdigest()
    write_source(path, "Changed")
    with pytest.raises(adapter.BytecodeError, match="YASE source changed"):
        adapter.advance("source", state, {}, None)


def test_registered_sources_are_real_deployed_xseq_and_unknown_ids_are_rejected():
    assert len(PROGRAM_SOURCES) == 13
    for program_id, relative in PROGRAM_SOURCES.items():
        assert source_path(program_id).name == Path(relative).name
        assert source_path(program_id).suffix == ".xseq"
    with pytest.raises(ValueError, match="Unknown YASE program"):
        source_path("../outside")
