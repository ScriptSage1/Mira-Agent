"""Keep diagnostics on the teacher side, including for older demo snapshots."""


def public_feedback(text: str) -> str:
    return "" if text.lstrip().startswith("[DEMO: keyword overlap") else text
