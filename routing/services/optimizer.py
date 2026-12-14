import logging
from typing import Any, Dict, List, Tuple

from routing.models import FuelStation
from routing.services.cost_calculator import (
    MAX_RANGE_MILES,
    MPG,
    compute_cost_summary,
    haversine_miles,
)

logger = logging.getLogger(__name__)


class OptimizationError(Exception):
    """Raised when no valid fuel-stop plan can be found within the 500-mile range."""


def _build_route_milestones(
    coordinates: List[List[float]],
) -> List[Tuple[float, float, float]]:
    """
    Convert GeoJSON LineString coordinates ([lon, lat]) into
    a list of (lat, lon, cumulative_miles) tuples.
    """
    if not coordinates:
        return []

    milestones: List[Tuple[float, float, float]] = [
        (coordinates[0][1], coordinates[0][0], 0.0)
    ]
    cumulative = 0.0
    for idx in range(1, len(coordinates)):
        prev_lon, prev_lat = coordinates[idx - 1]
        lon, lat = coordinates[idx]
        cumulative += haversine_miles(prev_lat, prev_lon, lat, lon)
        milestones.append((lat, lon, cumulative))
    return milestones


def _sample_milestones(
    milestones: List[Tuple[float, float, float]],
    step_miles: float = 10.0,
) -> List[Tuple[float, float, float]]:
    """Downsample route milestones roughly every `step_miles` for fast corridor matching."""
    if not milestones:
        return []
    sampled = [milestones[0]]
    last_mile = 0.0
    for pt in milestones[1:-1]:
        if pt[2] - last_mile >= step_miles:
            sampled.append(pt)
            last_mile = pt[2]
    if milestones[-1] != sampled[-1]:
        sampled.append(milestones[-1])
    return sampled


def _find_corridor_stations(
    sampled_route: List[Tuple[float, float, float]],
    corridor_miles: float = 25.0,
) -> List[Dict[str, Any]]:
    """
    Query geocoded stations within the route's bounding box and project
    those within `corridor_miles` onto their nearest route mile-marker.
    """
    lats = [pt[0] for pt in sampled_route]
    lons = [pt[1] for pt in sampled_route]
    deg_pad = corridor_miles / 50.0  # ~0.5 deg buffer

    candidates = FuelStation.objects.filter(
        is_geocoded=True,
        latitude__gte=min(lats) - deg_pad,
        latitude__lte=max(lats) + deg_pad,
        longitude__gte=min(lons) - deg_pad,
        longitude__lte=max(lons) + deg_pad,
    ).values('opis_id', 'name', 'address', 'city', 'state', 'retail_price', 'latitude', 'longitude')

    corridor_stations: List[Dict[str, Any]] = []
    for st in candidates:
        best_dist = float('inf')
        best_mile = 0.0
        s_lat, s_lon = st['latitude'], st['longitude']
        for r_lat, r_lon, r_mile in sampled_route:
            d = haversine_miles(s_lat, s_lon, r_lat, r_lon)
            if d < best_dist:
                best_dist = d
                best_mile = r_mile

        if best_dist <= corridor_miles:
            corridor_stations.append({
                'opis_id': st['opis_id'],
                'name': st['name'],
                'address': st['address'],
                'city': st['city'],
                'state': st['state'],
                'price_per_gallon': float(st['retail_price']),
                'latitude': s_lat,
                'longitude': s_lon,
                'route_mile': round(best_mile, 2),
                'distance_from_route_miles': round(best_dist, 2),
            })

    corridor_stations.sort(key=lambda s: s['route_mile'])
    return corridor_stations


def optimize_fuel_stops(
    geometry: Dict[str, Any],
    total_distance_miles: float,
    corridor_miles: float = 25.0,
) -> Dict[str, Any]:
    """
    Select cost-effective fuel stops along the route while never exceeding
    the 500-mile maximum range between refuelling stops.

    Assumptions:
    - Vehicle starts with a full tank (500-mile range / 50 gallons at 10 MPG).
    - At each stop, the vehicle refuels to full (or only what is needed to reach
      the destination if within 500 miles).
    """
    if total_distance_miles <= MAX_RANGE_MILES:
        return {
            'fuel_stops': [],
            **compute_cost_summary([], total_distance_miles),
        }

    coordinates = geometry.get('coordinates', [])
    milestones = _build_route_milestones(coordinates)
    if not milestones:
        raise OptimizationError('Route geometry contains no coordinates.')

    sampled = _sample_milestones(milestones, step_miles=10.0)
    stations = _find_corridor_stations(sampled, corridor_miles=corridor_miles)

    selected_stops: List[Dict[str, Any]] = []
    current_mile = 0.0

    while current_mile + MAX_RANGE_MILES < total_distance_miles:
        max_reach = current_mile + MAX_RANGE_MILES
        reachable = [
            s for s in stations
            if current_mile < s['route_mile'] <= max_reach
        ]
        if not reachable:
            raise OptimizationError(
                f'No fuel stations found within {MAX_RANGE_MILES} miles after mile {current_mile:.1f}.'
            )

        # Pick the cheapest reachable station; tie-break by farthest along route
        chosen = min(reachable, key=lambda s: (s['price_per_gallon'], -s['route_mile']))
        distance_since_last = round(chosen['route_mile'] - current_mile, 2)
        gallons_purchased = round(distance_since_last / MPG, 2)
        refuel_cost = round(gallons_purchased * chosen['price_per_gallon'], 2)

        selected_stops.append({
            'opis_id': chosen['opis_id'],
            'name': chosen['name'],
            'address': chosen['address'],
            'city': chosen['city'],
            'state': chosen['state'],
            'price_per_gallon': round(chosen['price_per_gallon'], 4),
            'latitude': chosen['latitude'],
            'longitude': chosen['longitude'],
            'distance_from_start_miles': chosen['route_mile'],
            'distance_from_previous_stop_miles': distance_since_last,
            'gallons_purchased': gallons_purchased,
            'refuel_cost_usd': refuel_cost,
        })

        current_mile = chosen['route_mile']

    cost_summary = compute_cost_summary(selected_stops, total_distance_miles)
    return {
        'fuel_stops': selected_stops,
        **cost_summary,
    }

