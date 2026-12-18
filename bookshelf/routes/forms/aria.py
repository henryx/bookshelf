"""
Ties a field's errors to it for screen readers (WCAG 1.3.1, 4.1.3), as template
globals: the field's <input> takes `field_aria(id, errors, hint)` (WTForms:
`**field_aria(...)`; a plain tag: `field_aria(...) | xmlattr`), and each of its
errors is rendered with the id `error_id(id, n)`, n from 1, as `field_errors` of
`_field_errors.html` does.
"""

from collections.abc import Sequence


def error_id(field_id: str, n: int) -> str:
    """The id of the field's nth error, from 1."""
    return f"{field_id}-error-{n}"


def field_aria(
    field_id: str, errors: Sequence[object], hint: str | None = None
) -> dict[str, str]:
    """aria-describedby (its hint, then its errors) and aria-invalid, when it has any."""
    described_by = [hint] if hint else []
    described_by += [error_id(field_id, n) for n in range(1, len(errors) + 1)]
    attrs = {"aria-describedby": " ".join(described_by)} if described_by else {}
    if errors:
        attrs["aria-invalid"] = "true"
    return attrs
