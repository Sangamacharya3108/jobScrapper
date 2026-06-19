"""Visa sponsorship and relocation detection."""

import re
from dataclasses import dataclass


@dataclass
class VisaResult:
    visa_sponsorship: bool | None
    relocation_support: bool | None
    international_accepted: bool | None
    signals: list[str]


class VisaDetector:
    VISA_PATTERNS = [
        r"visa sponsorship", r"work visa", r"h1b", r"h-1b", r"skilled worker visa",
        r"sponsor.*visa", r"immigration support", r"work permit sponsorship",
    ]
    RELOCATION_PATTERNS = [
        r"relocation support", r"relocation assistance", r"relocation package",
        r"relocation provided", r"moving assistance",
    ]
    INTERNATIONAL_PATTERNS = [
        r"international applicants", r"international candidates",
        r"global candidates welcome", r"open to international",
        r"worldwide applicants", r"any nationality",
    ]
    NO_SPONSOR_PATTERNS = [
        r"no visa sponsorship", r"unable to sponsor", r"must be authorized to work",
        r"without sponsorship", r"no sponsorship",
    ]

    def detect(self, title: str, description: str | None = None) -> VisaResult:
        text = f"{title} {description or ''}".lower()
        signals: list[str] = []

        if any(re.search(p, text) for p in self.NO_SPONSOR_PATTERNS):
            signals.append("no_sponsorship")
            return VisaResult(False, False, False, signals)

        visa = any(re.search(p, text) for p in self.VISA_PATTERNS)
        relocation = any(re.search(p, text) for p in self.RELOCATION_PATTERNS)
        international = any(re.search(p, text) for p in self.INTERNATIONAL_PATTERNS)

        if visa:
            signals.append("visa_sponsorship")
        if relocation:
            signals.append("relocation")
        if international:
            signals.append("international")

        return VisaResult(
            visa_sponsorship=True if visa else (None if not text else False),
            relocation_support=True if relocation else None,
            international_accepted=True if international else None,
            signals=signals,
        )
