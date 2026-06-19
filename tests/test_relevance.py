"""Tests for AI/ML relevance filter."""

import pytest

from src.services.relevance import compute_baseline_score, is_ai_ml_relevant


def test_rejects_operations_role():
    assert not is_ai_ml_relevant("Operations Executive", "banking transactions")


def test_accepts_ml_engineer():
    assert is_ai_ml_relevant("Machine Learning Engineer", "PyTorch deep learning")


def test_accepts_data_scientist_intern():
    assert is_ai_ml_relevant("Data Scientist Intern", "Python pandas")


def test_baseline_score_internship():
    score = compute_baseline_score("ML Intern", "Python pytorch", "Bangalore, India", False)
    assert score >= 50


def test_baseline_remote_bonus():
    remote = compute_baseline_score("AI Engineer", "LLM RAG", "Remote", True)
    onsite = compute_baseline_score("AI Engineer", "LLM RAG", "New York", False)
    assert remote >= onsite
