"""API coverage tests — verify every endpoint is referenced in at least one skill."""

import re
from pathlib import Path

import pytest

from tests.api_specs import DONOR_ENDPOINTS, EXCLUDED_ENDPOINTS

ALL_ENDPOINTS = dict(DONOR_ENDPOINTS)
COVERED_ENDPOINTS = [e for e in ALL_ENDPOINTS if e not in EXCLUDED_ENDPOINTS]


def _all_skill_contents(skills_dir: Path) -> str:
    """Concatenate all SKILL.md files into one searchable string."""
    parts = []
    for skill_file in sorted(skills_dir.glob("*/SKILL.md")):
        parts.append(skill_file.read_text())
    return "\n".join(parts)


_PLACEHOLDER = r"(?:\{[a-z_]+\}|[0-9]+|<[a-z_]+>|\$[A-Z_]+)"


def _endpoint_referenced(endpoint: str, content: str) -> bool:
    """Whether the content writes this endpoint out: its method, then its whole path.

    ``GET /contacts/{id}`` matches ``GET https://host/contacts/42?x=1`` and any placeholder
    name. A bare path, another method on the same path, or a longer path that starts with this
    one does not count.
    """
    method, path = endpoint.split(" ", 1)
    parts = re.split(r"\{[^{}]*\}", path)
    path_pattern = _PLACEHOLDER.join(re.escape(part) for part in parts)
    return re.search(rf"\b{method}[ \t]+(?:https?://[^\s/]+)?{path_pattern}(?![\w/{{<$-])", content) is not None


def test_a_reference_needs_the_method_and_the_whole_path():
    """agent-skills#45: a path on its own, or inside a longer path, used to count, so a skill
    that still said PUT "covered" the PATCH route on the same path."""
    patch = "PATCH /api/v1/gifts/{id}"
    assert _endpoint_referenced(patch, "PATCH https://donor-management.fly.dev/api/v1/gifts/{id}\n")
    assert _endpoint_referenced(patch, "PATCH  /api/v1/gifts/{gift_id}  — update gift")
    assert _endpoint_referenced("GET /api/v1/gifts", "GET /api/v1/gifts?contact_id=42")
    assert not _endpoint_referenced(patch, "PUT /api/v1/gifts/{id}"), "another method on the path counts"
    assert not _endpoint_referenced(patch, "see /api/v1/gifts/{id}"), "a bare path counts"
    assert not _endpoint_referenced(patch, "PATCH /api/v1/gifts/{id}/campaign"), "a longer path counts"
    assert not _endpoint_referenced("GET /api/v1/contacts/{id}", "GET /api/v1/contacts/summaries")


@pytest.mark.parametrize("endpoint", COVERED_ENDPOINTS, ids=lambda e: e)
def test_endpoint_has_skill_coverage(endpoint, skills_dir):
    """Every API endpoint must be referenced in at least one skill."""
    content = _all_skill_contents(skills_dir)
    assert _endpoint_referenced(endpoint, content), (
        f"Endpoint {endpoint} is not referenced in any skill. "
        f"Description: {ALL_ENDPOINTS[endpoint]['description']}"
    )
