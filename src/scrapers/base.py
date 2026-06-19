"""Discovered job data transfer object."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class DiscoveredJob:
    title: str
    company_name: str
    source: str
    source_url: str
    application_url: str
    location: Optional[str] = None
    description: Optional[str] = None
    external_id: Optional[str] = None
    requisition_id: Optional[str] = None
    posted_at: Optional[datetime] = None
    is_remote: bool = False
    is_hybrid: bool = False
    is_internship: bool = False
    visa_sponsorship: Optional[bool] = None
    experience_min: Optional[int] = None
    experience_max: Optional[int] = None
    salary_min: Optional[float] = None
    salary_max: Optional[float] = None
    salary_currency: Optional[str] = None
    employment_type: Optional[str] = None
    ats_url: Optional[str] = None
    official_url: Optional[str] = None
    required_skills: list[str] = field(default_factory=list)
    preferred_skills: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)
