"""
Pre-canned AI prompts (Step 14).

A small, curated library of starter prompts surfaced in the AI Assistant UI so
users have one-tap entry points. Grouped by feature; the frontend renders them
as quick-prompt chips. Kept generic-branded (no provider name).
"""
from __future__ import annotations

PRECANNED_PROMPTS = [
    {
        "feature": "work_order",
        "label": "Draft a work order",
        "prompt": (
            "Draft a clear maintenance work order from this description. Include a "
            "concise title, a detailed scope of work, a suggested priority, and a "
            "checklist of steps for the technician:\n\n"
        ),
    },
    {
        "feature": "work_order",
        "label": "Suggest a fix",
        "prompt": (
            "A tenant reports the following maintenance issue. Suggest the most "
            "likely causes, the parts/tools a technician should bring, and safety "
            "precautions:\n\n"
        ),
    },
    {
        "feature": "work_order",
        "label": "Summarize this thread",
        "prompt": (
            "Summarize the following work-order comment thread into a short status "
            "update and list any outstanding action items:\n\n"
        ),
    },
    {
        "feature": "moveout_summary",
        "label": "Summarize a move-out",
        "prompt": (
            "Summarize this move-out file for the archive. Note the tenant, key "
            "dates, deposit held, deductions, and the final refund or balance "
            "owed:\n\n"
        ),
    },
    {
        "feature": "assistant",
        "label": "Write a tenant notice",
        "prompt": (
            "Write a professional, friendly notice to a tenant about the following. "
            "Keep it under 150 words:\n\n"
        ),
    },
    {
        "feature": "assistant",
        "label": "Explain a lease clause",
        "prompt": (
            "Explain the following lease clause in plain language for a tenant. Do "
            "not give legal advice:\n\n"
        ),
    },
]


def for_feature(feature: str = ""):
    """Return prompts, optionally filtered to a single ``feature``."""
    if not feature:
        return PRECANNED_PROMPTS
    return [p for p in PRECANNED_PROMPTS if p["feature"] == feature]
