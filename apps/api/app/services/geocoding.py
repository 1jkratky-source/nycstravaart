from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx


@dataclass(frozen=True)
class PlaceSuggestion:
    label: str
    lat: float
    lon: float


class NominatimGeocoder:
    def __init__(self, base_url: str = "https://nominatim.openstreetmap.org", timeout_seconds: float = 8):
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds

    def search(self, query: str, limit: int = 5) -> list[PlaceSuggestion]:
        normalized = query.strip()
        if len(normalized) < 3:
            return []

        params = {
            "q": normalized,
            "format": "jsonv2",
            "limit": max(1, min(limit, 8)),
        }
        payload = self._get_json(f"{self.base_url}/search?{urlencode(params)}")
        return [
            PlaceSuggestion(label=item["display_name"], lat=float(item["lat"]), lon=float(item["lon"]))
            for item in payload
            if item.get("display_name") and item.get("lat") and item.get("lon")
        ]

    def _get_json(self, url: str):
        headers = {"User-Agent": "BikeArtMVP/0.1 local-development"}
        try:
            response = httpx.get(url, headers=headers, timeout=self.timeout_seconds)
            response.raise_for_status()
            return response.json()
        except httpx.ConnectError as error:
            if "ssl" not in str(error).lower() or "handshake" not in str(error).lower():
                raise
            result = subprocess.run(
                [
                    "curl",
                    "-sS",
                    "--fail",
                    "--max-time",
                    str(self.timeout_seconds),
                    "-H",
                    f"User-Agent: {headers['User-Agent']}",
                    url,
                ],
                capture_output=True,
                check=True,
                text=True,
            )
            return json.loads(result.stdout)
