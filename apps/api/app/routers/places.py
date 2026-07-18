from app.services.geocoding import NominatimGeocoder
from fastapi import APIRouter, Query

router = APIRouter(prefix="/places", tags=["places"])


@router.get("/search")
def search_places(q: str = Query(min_length=3, max_length=120)) -> list[dict]:
    suggestions = NominatimGeocoder().search(q)
    return [{"label": place.label, "lat": place.lat, "lon": place.lon} for place in suggestions]
