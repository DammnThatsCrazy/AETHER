"""One coarsening rule for every address a provider hands Aether (C3).

Only country (ISO 3166-1 alpha-2), region / state code and city are ever read.
Street lines, postcode and names are never copied, so a provider address cannot
carry finer-than-city detail into events, location facts or the graph.
"""

from __future__ import annotations

from typing import Any, Optional

_COUNTRY_KEYS = ("country_code", "countryCode", "countryCodeV2", "country")
_REGION_KEYS = ("region_code", "regionCode", "province_code", "provinceCode", "state", "region")
_CITY_KEYS = ("city", "locality", "town")


def _first(data: dict, keys: tuple[str, ...], limit: int = 96) -> Optional[str]:
    for key in keys:
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:limit]
    return None


def coarse_address(address: Any) -> Optional[dict[str, Optional[str]]]:
    """``{"country", "region", "city"}`` from any address shape, or None."""
    if not isinstance(address, dict):
        return None
    country = _first(address, _COUNTRY_KEYS)
    if not country or len(country) != 2 or not country.isalpha():
        return None
    return {"country": country.upper(), "region": _first(address, _REGION_KEYS),
            "city": _first(address, _CITY_KEYS)}


__all__ = ["coarse_address"]
