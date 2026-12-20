import pytest

pytest.importorskip("pydantic_evals")

from evals.dataset import CASES, _configured_backends, _score_expected_fields


def test_eval_dataset_uses_verified_public_cases():
    assert len(CASES) == 5
    assert {case.name for case in CASES} == {
        "apple-fy2025-q1",
        "apple-fy2025-q2",
        "apple-fy2025-q3",
        "apple-fy2025-q4",
        "nvidia-fy2025-q4",
    }


def test_golden_score_rewards_correct_fields_and_rejects_wrong_values():
    expected = {
        "company": "Apple",
        "period": ("fiscal 2025 first quarter", "Q1 2025"),
        "revenue": ("124.3 billion",),
    }

    assert _score_expected_fields(
        expected,
        {
            "company": "Apple Inc.",
            "period": "Fiscal 2025 first quarter",
            "revenue": "$124.3 billion",
        },
    ) == 1.0
    assert _score_expected_fields(
        expected,
        {
            "company": "Apple",
            "period": "Fiscal 2025 second quarter",
            "revenue": "$124.3 billion",
        },
    ) == pytest.approx(2 / 3)


def test_eval_defaults_to_local_backend(monkeypatch):
    monkeypatch.delenv("EVAL_BACKENDS", raising=False)
    assert _configured_backends() == ["ollama"]


def test_eval_rejects_unsupported_backends(monkeypatch):
    monkeypatch.setenv("EVAL_BACKENDS", "ollama,unknown")
    with pytest.raises(ValueError, match="EVAL_BACKENDS"):
        _configured_backends()
