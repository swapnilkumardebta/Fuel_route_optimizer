import math
from typing import Any, Dict, List

MAX_RANGE_MILES = 500.0
MPG = 10.0
TANK_CAPACITY_GALLONS = MAX_RANGE_MILES / MPG  # 50.0 gallons
EARTH_RADIUS_MILES = 3958.8


def haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate great-circle distance in miles between two (lat, lon) points."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)

    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def compute_cost_summary(
    stops: List[Dict[str, Any]],
    total_distance_miles: float,
) -> Dict[str, Any]:
    """
    Compute transparent fuel consumption and expenditure breakdown.

    Assumptions:
    - Vehicle starts with a full 50-gallon tank (500-mile range at 10 MPG).
    - Total gallons consumed = total_distance_miles / 10 MPG.
    - Additional fuel purchased is the sum of gallons bought at recommended stops.
    """
    total_gallons = round(total_distance_miles / MPG, 2)
    additional_gallons = round(sum(stop['gallons_purchased'] for stop in stops), 2)
    additional_cost = round(sum(stop['refuel_cost_usd'] for stop in stops), 2)

    return {
        'total_gallons_consumed': total_gallons,
        'additional_gallons_purchased': additional_gallons,
        'total_estimated_fuel_cost_usd': additional_cost,
        'cost_breakdown': {
            'initial_tank_gallons': TANK_CAPACITY_GALLONS,
            'initial_tank_assumption': 'Vehicle starts with a full 50-gallon tank (500-mile range).',
            'additional_gallons_purchased': additional_gallons,
            'additional_fuel_cost_usd': additional_cost,
            'total_gallons_consumed': total_gallons,
            'total_estimated_fuel_cost_usd': additional_cost,
        },
    }
