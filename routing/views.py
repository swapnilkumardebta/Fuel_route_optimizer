import hashlib
import logging

from django.core.cache import cache
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from routing.serializers import RouteOptimizeRequestSerializer
from routing.services.cost_calculator import MAX_RANGE_MILES, MPG, TANK_CAPACITY_GALLONS
from routing.services.optimizer import OptimizationError, optimize_fuel_stops
from routing.services.routing_service import RoutingError, fetch_driving_route

logger = logging.getLogger(__name__)


class OptimizeRouteView(APIView):
    """
    POST /api/v1/optimize-route/
    Returns the driving route, optimal fuel stops, and fuel cost breakdown.
    """

    def post(self, request):
        serializer = RouteOptimizeRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        start = serializer.validated_data['start']
        destination = serializer.validated_data['destination']

        raw_key = f'{start.lower()}::{destination.lower()}'
        cache_key = 'route_opt_' + hashlib.md5(raw_key.encode('utf-8')).hexdigest()

        cached = cache.get(cache_key)
        if cached is not None:
            logger.info('Cache hit for route: %s -> %s', start, destination)
            return Response(cached, status=status.HTTP_200_OK)

        try:
            route = fetch_driving_route(start, destination)
        except RoutingError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_502_BAD_GATEWAY)

        try:
            optimization = optimize_fuel_stops(
                geometry=route['geometry'],
                total_distance_miles=route['distance_miles'],
            )
        except OptimizationError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_422_UNPROCESSABLE_ENTITY)

        response_payload = {
            'start': start,
            'destination': destination,
            'start_coords': route['start_coords'],
            'destination_coords': route['destination_coords'],
            'total_distance_miles': route['distance_miles'],
            'estimated_duration_minutes': route['duration_minutes'],
            'vehicle_specifications': {
                'max_range_miles': MAX_RANGE_MILES,
                'fuel_efficiency_mpg': MPG,
                'tank_capacity_gallons': TANK_CAPACITY_GALLONS,
            },
            'fuel_stops': optimization['fuel_stops'],
            'corridor_stations': optimization['corridor_stations'],
            'total_gallons_consumed': optimization['total_gallons_consumed'],
            'additional_gallons_purchased': optimization['additional_gallons_purchased'],
            'total_estimated_fuel_cost_usd': optimization['total_estimated_fuel_cost_usd'],
            'cost_breakdown': optimization['cost_breakdown'],
            'route_geometry': route['geometry'],
        }

        cache.set(cache_key, response_payload)
        return Response(response_payload, status=status.HTTP_200_OK)
