"""Location normalization — country, state, city, work mode."""

import re
from dataclasses import dataclass

GLOBAL_CITIES = {
    "london": ("United Kingdom", "England", "London"),
    "stockholm": ("Sweden", None, "Stockholm"),
    "toronto": ("Canada", "Ontario", "Toronto"),
    "berlin": ("Germany", None, "Berlin"),
    "amsterdam": ("Netherlands", None, "Amsterdam"),
    "sydney": ("Australia", None, "Sydney"),
    "tokyo": ("Japan", None, "Tokyo"),
    "dubai": ("UAE", None, "Dubai"),
}

INDIA_CITIES = {
    "bangalore": ("India", "Karnataka", "Bangalore"),
    "bengaluru": ("India", "Karnataka", "Bangalore"),
    "mumbai": ("India", "Maharashtra", "Mumbai"),
    "pune": ("India", "Maharashtra", "Pune"),
    "hyderabad": ("India", "Telangana", "Hyderabad"),
    "chennai": ("India", "Tamil Nadu", "Chennai"),
    "delhi": ("India", "Delhi", "Delhi NCR"),
    "ncr": ("India", "Delhi", "Delhi NCR"),
    "gurgaon": ("India", "Haryana", "Gurgaon"),
    "gurugram": ("India", "Haryana", "Gurgaon"),
    "noida": ("India", "Uttar Pradesh", "Noida"),
    "kolkata": ("India", "West Bengal", "Kolkata"),
    "ahmedabad": ("India", "Gujarat", "Ahmedabad"),
    "kochi": ("India", "Kerala", "Kochi"),
    "indore": ("India", "Madhya Pradesh", "Indore"),
}

US_STATES = {
    "al": "Alabama", "ak": "Alaska", "az": "Arizona", "ar": "Arkansas", "ca": "California",
    "co": "Colorado", "ct": "Connecticut", "de": "Delaware", "fl": "Florida", "ga": "Georgia",
    "hi": "Hawaii", "id": "Idaho", "il": "Illinois", "in": "Indiana", "ia": "Iowa",
    "ks": "Kansas", "ky": "Kentucky", "la": "Louisiana", "me": "Maine", "md": "Maryland",
    "ma": "Massachusetts", "mi": "Michigan", "mn": "Minnesota", "ms": "Mississippi", "mo": "Missouri",
    "mt": "Montana", "ne": "Nebraska", "nv": "Nevada", "nh": "New Hampshire", "nj": "New Jersey",
    "nm": "New Mexico", "ny": "New York", "nc": "North Carolina", "nd": "North Dakota", "oh": "Ohio",
    "ok": "Oklahoma", "or": "Oregon", "pa": "Pennsylvania", "ri": "Rhode Island", "sc": "South Carolina",
    "sd": "South Dakota", "tn": "Tennessee", "tx": "Texas", "ut": "Utah", "vt": "Vermont",
    "va": "Virginia", "wa": "Washington", "wv": "West Virginia", "wi": "Wisconsin", "wy": "Wyoming",
    "dc": "District of Columbia",
}

COUNTRY_ALIASES = {
    "india": "India", "usa": "USA", "us": "USA", "united states": "USA", "u.s.": "USA",
    "uk": "United Kingdom", "united kingdom": "United Kingdom", "england": "United Kingdom",
    "germany": "Germany", "deutschland": "Germany", "netherlands": "Netherlands",
    "singapore": "Singapore", "uae": "UAE", "united arab emirates": "UAE",
    "australia": "Australia", "canada": "Canada", "japan": "Japan", "europe": "Europe",
    "brasil": "Brazil", "brazil": "Brazil", "polska": "Poland", "poland": "Poland",
    "schweiz": "Switzerland", "switzerland": "Switzerland", "saudi arabia": "Saudi Arabia",
    "المملكة العربية السعودية": "Saudi Arabia",
}

WORLDWIDE_COUNTRIES = [
    "India", "USA", "Canada", "Germany", "Netherlands", "Singapore",
    "UAE", "Australia", "Japan", "United Kingdom",
]


@dataclass
class LocationResult:
    country: str | None
    state: str | None
    city: str | None
    is_remote: bool
    is_hybrid: bool
    is_onsite: bool
    work_mode: str  # remote, hybrid, onsite, unknown
    normalized: str
    india_priority_score: float  # 0-100 for India-first mode


class LocationNormalizer:
    def normalize(self, location: str | None, description: str | None = None) -> LocationResult:
        loc = (location or "").strip()
        text = f"{loc} {description or ''}".lower()

        is_remote = self._is_remote(text)
        is_hybrid = "hybrid" in text
        is_onsite = not is_remote and not is_hybrid and bool(loc)

        if is_remote and is_hybrid:
            work_mode = "hybrid"
        elif is_hybrid:
            work_mode = "hybrid"
        elif is_remote:
            work_mode = "remote"
        elif is_onsite:
            work_mode = "onsite"
        else:
            work_mode = "unknown"

        country, state, city = self._parse_location(loc, text)

        normalized_parts = [p for p in [city, state, country] if p]
        if is_remote and not normalized_parts:
            if "india" in text:
                normalized = "Remote India"
                country = country or "India"
            elif any(c in text for c in ["worldwide", "global", "anywhere", "europe remote"]):
                normalized = "Remote Worldwide"
            else:
                normalized = "Remote"
        else:
            normalized = ", ".join(normalized_parts) if normalized_parts else loc or "Unknown"

        priority = self._india_priority(country, normalized, is_remote, text)

        return LocationResult(
            country=country, state=state, city=city,
            is_remote=is_remote, is_hybrid=is_hybrid, is_onsite=is_onsite,
            work_mode=work_mode, normalized=normalized,
            india_priority_score=priority,
        )

    def _is_remote(self, text: str) -> bool:
        return any(k in text for k in [
            "remote", "work from home", "wfh", "distributed", "anywhere",
            "work remotely", "telecommute", "europe remote",
        ])

    def _parse_location(self, loc: str, text: str) -> tuple[str | None, str | None, str | None]:
        loc_lower = loc.lower().strip()
        if not loc_lower:
            return self._parse_from_text_only(text)

        for city_key, (country, state, city) in INDIA_CITIES.items():
            if city_key in loc_lower:
                return country, state, city

        for city_key, (country, state, city) in GLOBAL_CITIES.items():
            if city_key in loc_lower:
                return country, state, city

        if "india" in loc_lower or "india" in text:
            for city_key, (country, state, city) in INDIA_CITIES.items():
                if city_key in loc_lower:
                    return country, state, city
            city = loc.split(",")[0].strip() if loc else None
            return "India", None, city

        for alias, country in COUNTRY_ALIASES.items():
            if re.search(rf"\b{re.escape(alias)}\b", loc_lower):
                parts = [p.strip() for p in loc.split(",") if p.strip()]
                city = parts[0] if parts and parts[0].lower() != alias else None
                return country, None, city

        parts = [p.strip() for p in loc.split(",") if p.strip()]
        if len(parts) >= 3:
            country = self._normalize_country(parts[-1])
            state = parts[-2]
            city = parts[0]
            if len(parts) == 3 and self._is_us_state(parts[-2]):
                state = US_STATES.get(parts[-2].lower(), parts[-2])
                country = "USA"
            return country, state, city

        if len(parts) == 2:
            first, second = parts[0], parts[1]
            second_lower = second.lower()
            if self._is_us_state(second):
                return "USA", US_STATES.get(second_lower, second), first
            country = self._normalize_country(second)
            if country:
                return country, None, first
            return None, second, first

        if len(parts) == 1:
            token = parts[0]
            token_lower = token.lower()
            if self._is_us_state(token):
                return "USA", US_STATES.get(token_lower, token), None
            country = self._normalize_country(token)
            if country:
                return country, None, None
            return None, None, token

        return None, None, None

    def _parse_from_text_only(self, text: str) -> tuple[str | None, str | None, str | None]:
        for city_key, (country, state, city) in INDIA_CITIES.items():
            if city_key in text:
                return country, state, city
        for alias, country in COUNTRY_ALIASES.items():
            if re.search(rf"\b{re.escape(alias)}\b", text):
                return country, None, None
        return None, None, None

    def _is_us_state(self, value: str) -> bool:
        return value.lower() in US_STATES

    def _normalize_country(self, value: str) -> str | None:
        lower = value.lower().strip()
        if lower in COUNTRY_ALIASES:
            return COUNTRY_ALIASES[lower]
        if self._is_us_state(value):
            return "USA"
        if len(value) == 2 and value.isalpha() and value.lower() not in US_STATES:
            return None
        if value in WORLDWIDE_COUNTRIES:
            return value
        return value if len(value) > 2 else None

    def _india_priority(
        self, country: str | None, normalized: str, is_remote: bool, text: str
    ) -> float:
        if country == "India":
            return 100.0
        if is_remote and "india" in text.lower():
            return 90.0
        if is_remote and any(k in text.lower() for k in ["worldwide", "global", "anywhere", "europe remote"]):
            return 70.0
        if country and country != "India":
            return 30.0
        if is_remote:
            return 75.0
        return 50.0
