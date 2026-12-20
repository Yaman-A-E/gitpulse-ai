"""Requirement traceability (WP-28; NFR-014, AT-15).

Every requirement id of ``docs/REQUIREMENTS.md`` (FR, SAFE, SEC, NFR, AT) must be named by
at least one test file. ``docs/TRACEABILITY.md`` lists, per id, the test files that name
it; it is generated from the tests and checked by ``tests/unit/test_traceability.py``.

A test file naming an id is a pointer for reviewers, not proof that every aspect of the
requirement is tested; the test results and reports remain the evidence.

Regenerate after changing tests::

    python -m tests.support.traceability --write
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
REQUIREMENTS = REPO_ROOT / "docs" / "REQUIREMENTS.md"
DOCUMENT = REPO_ROOT / "docs" / "TRACEABILITY.md"
_ID = re.compile(r"\b(FR-\d{3}|SAFE-\d{3}|SEC-\d{3}|NFR-\d{3}|AT-\d{2})\b")
_RANGE = re.compile(r"\b(FR|SAFE|SEC|NFR)-(\d{3})\s*[-\u2013]\s*(?:(?:FR|SAFE|SEC|NFR)-)?(\d{3})\b")
_AT_RANGE = re.compile(r"\bAT-(\d{2})\s*[-\u2013]\s*(?:AT-)?(\d{2})\b")
_ORDER = {"FR": 0, "SAFE": 1, "SEC": 2, "NFR": 3, "AT": 4}


def _key(requirement: str) -> tuple[int, int]:
    prefix, number = requirement.split("-")
    return _ORDER[prefix], int(number)


def requirement_ids() -> list[str]:
    return sorted(set(_ID.findall(REQUIREMENTS.read_text(encoding="utf-8"))), key=_key)


def named_ids(text: str) -> set[str]:
    """Ids named in a text, ranges such as ``FR-028-FR-032`` included."""
    found = set(_ID.findall(text))
    for prefix, first, last in _RANGE.findall(text):
        found.update(f"{prefix}-{n:03d}" for n in range(int(first), int(last) + 1))
    for first, last in _AT_RANGE.findall(text):
        found.update(f"AT-{n:02d}" for n in range(int(first), int(last) + 1))
    return found


def test_files() -> list[Path]:
    """Test files that may count as references (this check's own test does not)."""
    tests = REPO_ROOT / "tests"
    files = [*tests.rglob("test_*.py"), *tests.rglob("*.test.mjs")]
    return sorted(path for path in files if path.name != "test_traceability.py")


def references() -> dict[str, list[str]]:
    wanted = requirement_ids()
    found: dict[str, set[str]] = {requirement: set() for requirement in wanted}
    for path in test_files():
        for requirement in named_ids(path.read_text(encoding="utf-8")):
            if requirement in found:
                found[requirement].add(path.relative_to(REPO_ROOT).as_posix())
    return {requirement: sorted(files) for requirement, files in found.items()}


def render() -> str:
    rows = [
        "# GitPulse AI — Gereksinim izlenebilirliği",
        "",
        "Bu tablo `docs/REQUIREMENTS.md` içindeki her gereksinim kimliği için, kimliği anan test",
        "dosyalarını listeler. Testlerden üretilir:",
        "`python -m tests.support.traceability --write`. Doğruluğunu",
        "`tests/unit/test_traceability.py` denetler.",
        "",
        "Bir test dosyasının kimliği anması, gereksinimin her yönünün test edildiğinin kanıtı",
        "değildir; gözden geçirme için bir işarettir. Kanıt, testlerin sonuçlarıdır. Canlı GitHub,",
        "dil modeli, Docker ve tarayıcı testleri ayrıca açıkça seçilerek çalıştırılır",
        "(`-m live`, `--gitpulse-db`, `-m e2e`).",
        "",
        "| Kimlik | Test dosyaları |",
        "|---|---|",
    ]
    for requirement, files in references().items():
        listed = ", ".join(f"`{name}`" for name in files[:6])
        more = f" (+{len(files) - 6})" if len(files) > 6 else ""
        rows.append(f"| {requirement} | {listed or '—'}{more} |")
    return "\n".join(rows) + "\n"


if __name__ == "__main__":
    if "--write" in sys.argv:
        DOCUMENT.write_text(render(), encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(render())
