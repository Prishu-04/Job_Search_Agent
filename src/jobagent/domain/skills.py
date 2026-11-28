"""Skill/tool evidence records and the deterministic evidence check.

Rules enforced here AND in the database (job_skills CHECK constraints):
  * explicit items need a verbatim quote and the section it came from;
  * inferred items are never requirements: requirement_level is 'unclear' and an agent_note is mandatory;
  * years/proficiency exist only if the posting states them.
"""

from __future__ import annotations

import re
import unicodedata

from pydantic import Field, model_validator

from jobagent.domain.common import USAGE_NOT_SPECIFIED, DomainModel
from jobagent.domain.enums import Provenance, RequirementLevel, SkillCategory

_WS = re.compile(r"\s+")
_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-"})


def _canon(text: str) -> str:
    text = unicodedata.normalize("NFC", text).translate(_QUOTES).replace(" ", " ")
    return _WS.sub(" ", text).strip()


class SkillRecord(DomainModel):
    name: str = Field(min_length=1)
    category: SkillCategory
    requirement_level: RequirementLevel
    years_explicit: int | None = Field(default=None, ge=0, le=60)
    proficiency_explicit: str | None = None
    usage_description: str = USAGE_NOT_SPECIFIED
    evidence_quote: str | None = None
    evidence_section: str | None = None
    provenance: Provenance
    confidence: float = Field(ge=0.0, le=1.0)
    agent_note: str | None = None

    @model_validator(mode="after")
    def _provenance_rules(self) -> SkillRecord:
        if self.provenance is Provenance.EXPLICIT:
            if not (self.evidence_quote and self.evidence_quote.strip()):
                raise ValueError("explicit skills need a verbatim evidence_quote")
            if not (self.evidence_section and self.evidence_section.strip()):
                raise ValueError("explicit skills need an evidence_section")
        else:
            if self.requirement_level is not RequirementLevel.UNCLEAR:
                raise ValueError("inferred skills must have requirement_level 'unclear'")
            if not (self.agent_note and self.agent_note.strip()):
                raise ValueError("inferred skills must carry an agent_note")
            if self.years_explicit is not None or self.proficiency_explicit is not None:
                raise ValueError("years/proficiency may only come from explicit text")
        return self

    @property
    def is_employer_requirement(self) -> bool:
        """Only explicit required/preferred/bonus items may be presented as employer requirements."""
        return self.provenance is Provenance.EXPLICIT and self.requirement_level in {
            RequirementLevel.REQUIRED,
            RequirementLevel.PREFERRED,
            RequirementLevel.BONUS,
        }


def evidence_is_verbatim(skill: SkillRecord, raw_description: str) -> bool:
    """Deterministic anti-hallucination gate: the quoted evidence must appear in the source text.

    Comparison ignores whitespace runs and typographic quotes/dashes only. Explicit skills that fail
    this check must be demoted or dropped by the Verification agent's deterministic tool.
    """
    if skill.provenance is Provenance.INFERRED:
        return True  # nothing is claimed to be quoted
    if skill.evidence_quote is None:  # unreachable via the model validator; fail closed regardless
        return False
    return _canon(skill.evidence_quote) in _canon(raw_description)
