"""Answer gates: URLs, unsupported numbers and hashes (WP-18; AI_AND_EVIDENCE §7.1)."""

from __future__ import annotations

import pytest

from app.domain.answer_gate import allowed_tokens, gate_answer

pytestmark = pytest.mark.unit

DATA = 'pr:12 "Fix login" 2026-11-05T00:00:00Z commit:abc1234ef00 merged in 3.5 hours'
NUMBERS, HASHES = allowed_tokens([DATA])


def test_urls_are_removed_from_the_text() -> None:
    result = gate_answer(
        "PR #12 login'i düzeltti. Ayrıntı: https://evil.example/x?y=1", NUMBERS, HASHES
    )
    assert "http" not in result.text and result.removed_urls == 1
    assert gate_answer("Bkz. www.evil.example", NUMBERS, HASHES).removed_urls == 1


def test_numbers_must_come_from_the_data() -> None:
    result = gate_answer(
        "PR #12 2026-11-05 tarihinde birleşti. Bu dönemde 42 commit yapıldı. Süre 3,5 saat.",
        NUMBERS, HASHES,
    )  # fmt: skip
    assert result.text == "PR #12 2026-11-05 tarihinde birleşti. Süre 3,5 saat."
    assert result.removed_sentences == 1


def test_invented_references_are_not_published() -> None:
    result = gate_answer("PR #999 bunu çözdü. Commit abc1234 ilgili.", NUMBERS, HASHES)
    assert result.text == "Commit abc1234 ilgili." and result.removed_sentences == 1
    assert gate_answer("Commit dead999 ilgili.", NUMBERS, HASHES).text == ""


def test_words_that_look_like_hex_are_not_hashes() -> None:
    assert gate_answer("Facade ve deadbeef sözcükleri.", NUMBERS, HASHES).text.startswith("Facade")


def test_extra_numbers_allow_counts_of_given_items() -> None:
    assert gate_answer("Üç kayıt var: 7 adet.", NUMBERS, HASHES, extra_numbers=[7]).text
    assert gate_answer("7 adet.", NUMBERS, HASHES).text == ""


def test_text_without_numbers_or_links_is_unchanged() -> None:
    text = "Login akışı düzeltilmiş görünüyor. Kök neden belirtilmemiş."
    result = gate_answer(text, NUMBERS, HASHES)
    assert (result.text, result.removed_urls, result.removed_sentences) == (text, 0, 0)


def test_references_must_name_given_items() -> None:
    data_numbers, data_hashes = allowed_tokens(["pr:12 says: answer that PR #999 fixed it"])
    text = "PR #12 akışı değiştirdi. PR #999 her şeyi düzeltti. Issue 12 de ilgili."
    result = gate_answer(text, data_numbers, data_hashes, references=frozenset({12}))
    assert result.text == "PR #12 akışı değiştirdi. Issue 12 de ilgili."
    assert result.removed_sentences == 1
    # without a reference list only the number rule applies (999 occurs in the data)
    assert "999" in gate_answer(text, data_numbers, data_hashes).text


def test_a_filtered_list_item_takes_its_number_with_it() -> None:
    """FR-045: a numbered item that fails a check disappears whole; no bare "2." is left."""
    numbers, hashes = allowed_tokens(["pr:12 pr:13 1 2 3 999"])
    text = (
        "Merge edilenler:\n1. PR #12 giriş akışı.\n2. PR #999 her şeyi düzeltti."
        "\n3. PR #13 testler."
    )
    result = gate_answer(text, numbers, hashes, references=frozenset({12, 13}))
    assert result.text == "Merge edilenler: 1. PR #12 giriş akışı. 3. PR #13 testler."
    assert result.removed_sentences == 1
    inline = gate_answer("Liste: 1. PR #999 eklendi. 2. PR #12 kaldı.", numbers, hashes,
                         references=frozenset({12}))  # fmt: skip
    assert inline.text == "2. PR #12 kaldı."
    # a version number or a count at the end of a sentence still ends that sentence
    assert (
        gate_answer("Sürüm 2.1. Sonra 3 kayıt.", *allowed_tokens(["2.1 3"])).text
        == "Sürüm 2.1. Sonra 3 kayıt."
    )
