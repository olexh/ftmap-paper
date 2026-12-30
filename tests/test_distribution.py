"""Checks that require neither a model nor any registry download."""
import hashlib
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
try:
    import prepare_debtors as debtors
    from run_revision import snapshot, verify_distribution
    from score_pilot import reviewed_files
    from withhold_headers import withheld
finally:
    sys.path.pop(0)


def read(path):
    return json.loads((ROOT / "evidence" / path).read_bytes())


def test_study_hashes_describe_both_distributions():
    old = read("repeat/checks.json")["snapshot"]
    release = read("distribution.json")
    verify_distribution(old["sha256"])
    files = old["files"] | release["replacements"]
    assert len(release["replacements"]) == 8
    assert files == snapshot()["files"]
    assert hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest() == release["checkout_sha256"]
    with pytest.raises(ValueError, match="differs"):
        verify_distribution("incorrect")


def test_debtors_line_numbers_include_the_header():
    data = [f"{i};test\r\n".encode() for i in range(1, 405)]
    data[0] = b"name;date\r\n"
    data[199] = b"\xd2\xe5\xf1\xf2;\r\n"
    output = BytesIO()
    assert debtors.sample(BytesIO(b"".join(data)), output) == 2
    assert output.getvalue() == data[0] + data[199] + data[399]


def test_mismatched_archive_cannot_publish_a_sample(tmp_path):
    archive = tmp_path / "file.zip"
    archive.write_bytes(b"wrong archive")
    target = tmp_path / "local.csv"
    with pytest.raises(ValueError, match="Archive differs"):
        debtors.prepare(archive, target)
    assert not target.exists()


def test_sample_is_local():
    rel = debtors.SAMPLE.relative_to(ROOT).as_posix()
    assert read("repeat/checks.json")["inputs"][rel] == debtors.SAMPLE_SHA
    subprocess.run(["git", "check-ignore", "-q", rel], cwd=ROOT, check=True)
    assert not subprocess.check_output(["git", "ls-files", "--", rel], cwd=ROOT)


def test_matching_is_exact_after_normalisation():
    words = {"Thing:name": ["Назва_закладу", "Заклад", "full name"],
             "Address:city": ["Місто", "Назва міста"]}
    kept = withheld(words, [" назва  закладу ", "fullName", "місто", None])
    assert kept == {"Thing:name": ["Заклад"], "Address:city": ["Назва міста"]}
    assert len(words["Thing:name"]) == 3


def test_review_retains_original_labels_and_records_two_changes():
    paths, review = reviewed_files(read("pilot/freeze.json"))
    changes, count = [], 0
    for path in paths:
        reviewed = yaml.safe_load(path.read_text())
        before = yaml.safe_load((ROOT / "evidence/pilot/reference" / path.name).read_text())
        keys = {c for entity in reviewed["entities"] for c in entity["keys"]}
        for old, new in zip(before["columns"], reviewed["columns"], strict=True):
            assert (new["id"], new["header"], new.get("answer")) == (old["id"], old["header"], old.get("answer"))
            assert (new["role"] in ("key", "key+property")) == (new["id"] in keys)
            if new["role"] != old["role"] or new.get("accept") != old.get("accept"):
                changes.append(new["header"])
            count += 1
    assert count == review["columns_reviewed"] == 35
    assert changes == [c["header"] for c in review["changes"]] == ["Holder", "ownershipType"]
    assert review["independent_second_annotation"] is False
    for arm in "AE":
        old = read(f"pilot/pilot-{arm}.json")
        new = read(f"pilot/reviewed/pilot-{arm}.json")
        assert old["run_id"] == new["run_id"]
        assert old["tables"] == new["tables"]
