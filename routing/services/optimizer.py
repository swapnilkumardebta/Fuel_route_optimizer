import logging
import math
from typing import Any, Dict, List, Tuple

from routing.models import FuelStation
from routing.services.cost_calculator import (
    MAX_RANGE_MILES,
    MPG,
    TANK_CAPACITY_GALLONS,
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
    Optimal Gas-Station Refueling Algorithm (minimum-cost with 500-mile range):
    - Vehicle starts at mile 0 with a full 50-gallon tank (500-mile range at 10 MPG).
    - At each step, if the destination is reachable with remaining fuel, no stop is needed.
    - Otherwise, we look ahead within the next 500 miles:
      * If there is a cheaper station reachable before running out, we only buy enough
        fuel to reach that cheaper station.
      * If no cheaper station is within 500 miles, we fill the tank to 50 gallons (or
        just enough to reach the destination if within 500 miles).
    """
    coordinates = geometry.get('coordinates', [])
    milestones = _build_route_milestones(coordinates)
    if not milestones and total_distance_miles > MAX_RANGE_MILES:
        raise OptimizationError('Route geometry contains no coordinates.')

    sampled = _sample_milestones(milestones, step_miles=10.0) if milestones else []
    stations = _find_corridor_stations(sampled, corridor_miles=corridor_miles) if sampled else []

    if total_distance_miles <= MAX_RANGE_MILES:
        return {
            'fuel_stops': [],
            'corridor_stations': stations,
            **compute_cost_summary([], total_distance_miles),
        }

    selected_stops: List[Dict[str, Any]] = []
    current_mile = 0.0
    fuel_in_tank = TANK_CAPACITY_GALLONS  # starts full (50 gal = 500 miles)

    # First, pick the best first stop within initial 500-mile range
    while current_mile + (fuel_in_tank * MPG) < total_distance_miles:
        max_reach = current_mile + (fuel_in_tank * MPG)
        reachable = [
            s for s in stations
            if current_mile < s['route_mile'] <= max_reach
        ]
        if not reachable:
            raise OptimizationError(
                f'No fuel stations found within {MAX_RANGE_MILES} miles after mile {current_mile:.1f}.'
            )

        # Pick the cheapest reachable station (tie-break by farthest along route)
        chosen = min(reachable, key=lambda s: (s['price_per_gallon'], -s['route_mile']))
        leg_miles = round(chosen['route_mile'] - current_mile, 2)
        fuel_used = leg_miles / MPG
        fuel_before = round(fuel_in_tank - fuel_used, 2)

        # Look ahead from `chosen` up to 500 miles for any cheaper station
        lookahead_end = chosen['route_mile'] + MAX_RANGE_MILES
        cheaper_ahead = [
            s for s in stations
            if chosen['route_mile'] < s['route_mile'] <= lookahead_end
            and s['price_per_gallon'] < chosen['price_per_gallon']
        ]

        if cheaper_ahead:
            target_mile = cheaper_ahead[0]['route_mile']
            gallons_needed = max(0.0, (target_mile - chosen['route_mile']) / MPG - fuel_before)
        elif chosen['route_mile'] + MAX_RANGE_MILES >= total_distance_miles:
            gallons_needed = max(0.0, (total_distance_miles - chosen['route_mile']) / MPG - fuel_before)
        else:
            gallons_needed = max(0.0, TANK_CAPACITY_GALLONS - fuel_before)

        gallons_purchased = math.ceil(gallons_needed * 100) / 100.0
        fuel_after = round(fuel_before + gallons_purchased, 2)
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
            'distance_from_previous_stop_miles': leg_miles,
            'fuel_remaining_before_gallons': fuel_before,
            'gallons_purchased': gallons_purchased,
            'fuel_remaining_after_gallons': fuel_after,
            'refuel_cost_usd': refuel_cost,
        })

        current_mile = chosen['route_mile']
        fuel_in_tank = fuel_after

    cost_summary = compute_cost_summary(selected_stops, total_distance_miles)
    return {
        'fuel_stops': selected_stops,
        'corridor_stations': stations,
        **cost_summary,
    }
