from app.schemas.routes import RouteCandidate
from xml.sax.saxutils import escape


def build_gpx(route: RouteCandidate) -> str:
    points = "\n".join(
        f'      <trkpt lat="{point.lat:.6f}" lon="{point.lon:.6f}"></trkpt>'
        for point in route.geometry
    )
    route_name = escape(route.name)

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<gpx version="1.1" creator="Bike Art" xmlns="http://www.topografix.com/GPX/1/1">
  <metadata>
    <name>{route_name}</name>
  </metadata>
  <trk>
    <name>{route_name}</name>
    <trkseg>
{points}
    </trkseg>
  </trk>
</gpx>
"""
