import logging
from typing import Any, Dict, Tuple

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

ORS_GEOCODE_URL = 'https://api.openrouteservice.org/geocode/search'
ORS_DIRECTIONS_URL = 'https://api.openrouteservice.org/v2/directions/driving-car/geojson'
METERS_PER_MILE = 1609.344


class RoutingError(Exception):
    """Raised when geocoding or route retrieval fails."""


def _parse_lat_lon(value: str) -> Tuple[float, float] | None:
    """Parse 'lat,lon' string if provided directly."""
    parts = [p.strip() for p in value.split(',')]
    if len(parts) == 2:
        try:
            lat, lon = float(parts[0]), float(parts[1])
            if -90 <= lat <= 90 and -180 <= lon <= 180:
                return lat, lon
        except ValueError:
            return None
    return None


def resolve_us_location(location: str, timeout: int = 10) -> Tuple[float, float]:
    """Resolve a US location string or 'lat,lon' to (latitude, longitude)."""
    parsed = _parse_lat_lon(location)
    if parsed is not None:
        return parsed

    api_key = settings.ORS_API_KEY
    if not api_key:
        raise RoutingError('ORS_API_KEY is not configured.')

    params = {
        'api_key': api_key,
        'text': location,
        'boundary.country': 'US',
        'size': 1,
    }
    try:
        resp = requests.get(ORS_GEOCODE_URL, params=params, timeout=timeout)
        resp.raise_for_status()
        features = resp.json().get('features', [])
        if not features:
            raise RoutingError(f'Location not found within the USA: "{location}"')
        lon, lat = features[0]['geometry']['coordinates']
        return float(lat), float(lon)
    except requests.RequestException as exc:
        logger.error('ORS geocode error for "%s": %s', location, exc)
        raise RoutingError(f'Failed to geocode location "{location}": {exc}') from exc


def fetch_driving_route(start: str, destination: str, timeout: int = 20) -> Dict[str, Any]:
    """
    Fetch the driving route between `start` and `destination` using OpenRouteService.

    Returns:
        {
            'start_coords': (lat, lon),
            'destination_coords': (lat, lon),
            'distance_miles': float,
            'duration_minutes': float,
            'geometry': dict (GeoJSON LineString),
        }
    """
    api_key = settings.ORS_API_KEY
    if not api_key:
        raise RoutingError('ORS_API_KEY is not configured.')

    start_lat, start_lon = resolve_us_location(start)
    dest_lat, dest_lon = resolve_us_location(destination)

    headers = {
        'Authorization': api_key,
        'Content-Type': 'application/json',
    }
    payload = {
        'coordinates': [
            [start_lon, start_lat],
            [dest_lon, dest_lat],
        ]
    }

    try:
        resp = requests.post(ORS_DIRECTIONS_URL, json=payload, headers=headers, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        feature = data['features'][0]
        summary = feature['properties']['summary']
        return {
            'start_coords': (start_lat, start_lon),
            'destination_coords': (dest_lat, dest_lon),
            'distance_miles': round(summary['distance'] / METERS_PER_MILE, 2),
            'duration_minutes': round(summary['duration'] / 60.0, 1),
            'geometry': feature['geometry'],
        }
    except (requests.RequestException, KeyError, IndexError) as exc:
        logger.error('ORS directions error (%s -> %s): %s', start, destination, exc)
        raise RoutingError(f'Failed to retrieve driving route: {exc}') from exc

