"""Build a real workspace with a scripted client for offline privacy checks."""

import openpyxl
import pytest

from ftmap.config import Config
from ftmap.pipeline import run_corpus
from ftmap.plan.prompt import BINDING_MARKER
from ftmap.vocab.catalogue import Catalogue

CFG = Config.load(None)
CAT = Catalogue.load()

# The one cell value the boundary tests search responses for.
SECRET_VALUE = "Коваленко Іван Петрович"


class ScriptedClient:
    """Binds c0 to Person:name and abstains on the rest."""

    calls = 0
    cache_hits = 0

    def complete(self, system, user, schema, max_tokens=None):
        if BINDING_MARKER not in user:
            return {"subject": "Person",
                    "entities": [{"key": "person", "schema": "Person",
                                  "keys": ["c0"]}],
                    "edges": []}
        out = []
        for line in user.splitlines():
            if line.startswith("c") and ":" in line:
                cid = line.split(":", 1)[0].strip()
                binding = "person|Person:name" if cid == "c0" else "unmapped"
                out.append({"column": cid, "binding": binding, "why": "x"})
        return {"bindings": out}


@pytest.fixture
def secret_value() -> str:
    """Return the known value used to detect accidental disclosure."""
    return SECRET_VALUE


@pytest.fixture
def api_out(tmp_path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    wb = openpyxl.Workbook()
    wb.active.title = "арк"
    wb.active.append(["ПІБ", "Дата народження"])
    wb.active.append([SECRET_VALUE, "17.09.1980"])
    wb.save(corpus / "a.xlsx")
    out = str(tmp_path / "work")
    run_corpus(str(corpus), CFG, CAT, ScriptedClient(), out)
    return out
