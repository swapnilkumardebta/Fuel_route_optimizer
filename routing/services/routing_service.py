import hashlib
import logging
from typing import Any, Dict, Tuple

import requests
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

NOMINATIM_GEOCODE_URL = 'https://nominatim.openstreetmap.org/search'
ORS_DIRECTIONS_URL = 'https://api.openrouteservice.org/v2/directions/driving-car/geojson'
OSRM_DIRECTIONS_URL = 'https://router.project-osrm.org/route/v1/driving'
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

    cache_key = 'geo_' + hashlib.md5(location.strip().lower().encode('utf-8')).hexdigest()
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    params = {
        'q': location,
        'countrycodes': 'us',
        'format': 'json',
        'limit': 1,
    }
    headers = {
        'User-Agent': 'USAFuelRouteOptimizer/1.0',
    }
    try:
        resp = requests.get(NOMINATIM_GEOCODE_URL, params=params, headers=headers, timeout=timeout)
        resp.raise_for_status()
        results = resp.json()
        if not results:
            raise RoutingError(f'Location not found within the USA: "{location}"')
        coords = (float(results[0]['lat']), float(results[0]['lon']))
        cache.set(cache_key, coords, timeout=86400)
        return coords
    except requests.RequestException as exc:
        logger.error('Geocode error for "%s": %s', location, exc)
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

    if api_key:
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
            logger.warning('ORS directions unavailable (%s), falling back to OSRM.', exc)

    # Fallback to free OSRM public routing API
    osrm_url = f'{OSRM_DIRECTIONS_URL}/{start_lon},{start_lat};{dest_lon},{dest_lat}'
    try:
        resp = requests.get(
            osrm_url,
            params={'overview': 'full', 'geometries': 'geojson'},
            timeout=timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        route = data['routes'][0]
        return {
            'start_coords': (start_lat, start_lon),
            'destination_coords': (dest_lat, dest_lon),
            'distance_miles': round(route['distance'] / METERS_PER_MILE, 2),
            'duration_minutes': round(route['duration'] / 60.0, 1),
            'geometry': route['geometry'],
        }
    except (requests.RequestException, KeyError, IndexError) as exc:
        logger.error('OSRM directions error (%s -> %s): %s', start, destination, exc)
        raise RoutingError(f'Failed to retrieve driving route: {exc}') from exc

