from decimal import Decimal
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from routing.models import FuelStation
from routing.services.cost_calculator import compute_cost_summary, haversine_miles
from routing.services.optimizer import OptimizationError, optimize_fuel_stops
from routing.services.routing_service import RoutingError


class CostCalculatorTests(TestCase):
    def test_haversine_known_distance(self):
        dist = haversine_miles(40.7128, -74.0060, 40.7357, -74.1724)
        self.assertGreater(dist, 7.0)
        self.assertLess(dist, 12.0)

    def test_compute_cost_summary(self):
        stops = [
            {'gallons_purchased': 25.0, 'refuel_cost_usd': 100.0},
            {'gallons_purchased': 15.0, 'refuel_cost_usd': 55.5},
        ]
        summary = compute_cost_summary(stops, total_distance_miles=600.0)
        self.assertEqual(summary['total_gallons_consumed'], 60.0)
        self.assertEqual(summary['additional_gallons_purchased'], 40.0)
        self.assertEqual(summary['total_estimated_fuel_cost_usd'], 155.5)
        self.assertEqual(summary['cost_breakdown']['initial_tank_gallons'], 50.0)


class FuelOptimizerTests(TestCase):
    def setUp(self):
        # Straight line along lat 40.0: -74 -> -78 (~212 mi) -> -82 (~424 mi) -> -86 (~636 mi) -> -90 (~848 mi)
        self.geometry = {
            'type': 'LineString',
            'coordinates': [
                [-74.0, 40.0],
                [-78.0, 40.0],
                [-82.0, 40.0],
                [-86.0, 40.0],
                [-90.0, 40.0],
            ],
        }
        FuelStation.objects.create(
            opis_id=1,
            name='Expensive Stop',
            address='I-80',
            city='Testville',
            state='PA',
            retail_price=Decimal('4.50000'),
            latitude=40.0,
            longitude=-78.0,
            is_geocoded=True,
        )
        FuelStation.objects.create(
            opis_id=2,
            name='Cheap Stop',
            address='I-80',
            city='Budgetown',
            state='OH',
            retail_price=Decimal('3.00000'),
            latitude=40.0,
            longitude=-82.0,
            is_geocoded=True,
        )
        FuelStation.objects.create(
            opis_id=3,
            name='Far Stop',
            address='I-80',
            city='Farville',
            state='IN',
            retail_price=Decimal('2.80000'),
            latitude=40.0,
            longitude=-86.0,
            is_geocoded=True,
        )

    def test_short_trip_no_stops_needed(self):
        result = optimize_fuel_stops(self.geometry, total_distance_miles=300.0)
        self.assertEqual(result['fuel_stops'], [])
        self.assertEqual(result['total_gallons_consumed'], 30.0)
        self.assertEqual(result['total_estimated_fuel_cost_usd'], 0.0)

    def test_exact_500_mile_boundary_no_stops(self):
        result = optimize_fuel_stops(self.geometry, total_distance_miles=500.0)
        self.assertEqual(result['fuel_stops'], [])

    def test_long_trip_selects_cheapest_reachable_stop_and_tracks_fuel(self):
        result = optimize_fuel_stops(self.geometry, total_distance_miles=636.0)
        self.assertGreaterEqual(len(result['fuel_stops']), 1)
        stop = result['fuel_stops'][0]
        self.assertEqual(stop['opis_id'], 2)
        self.assertGreater(stop['fuel_remaining_before_gallons'], 0.0)
        self.assertGreater(stop['gallons_purchased'], 0.0)
        self.assertLessEqual(stop['fuel_remaining_after_gallons'], 50.0)

    def test_multi_stop_cross_country_route(self):
        result = optimize_fuel_stops(self.geometry, total_distance_miles=848.0)
        self.assertGreaterEqual(len(result['fuel_stops']), 1)
        self.assertGreater(result['total_estimated_fuel_cost_usd'], 0.0)

    def test_no_stations_in_range_raises_error(self):
        FuelStation.objects.all().delete()
        with self.assertRaises(OptimizationError):
            optimize_fuel_stops(self.geometry, total_distance_miles=636.0)


class OptimizeRouteAPITests(APITestCase):
    def setUp(self):
        cache.clear()
        FuelStation.objects.create(
            opis_id=10,
            name='Midway Fuel',
            address='I-80 Exit 10',
            city='Midway',
            state='OH',
            retail_price=Decimal('3.25000'),
            latitude=40.0,
            longitude=-80.0,
            is_geocoded=True,
        )

    @patch('routing.views.fetch_driving_route')
    def test_optimize_route_success_and_caching(self, mock_route):
        mock_route.return_value = {
            'start_coords': (40.7128, -74.0060),
            'destination_coords': (41.8781, -87.6298),
            'distance_miles': 790.0,
            'duration_minutes': 720.0,
            'geometry': {
                'type': 'LineString',
                'coordinates': [
                    [-74.0, 40.0],
                    [-80.0, 40.0],
                    [-87.6, 40.0],
                ],
            },
        }

        url = reverse('optimize-route')
        resp1 = self.client.post(url, {'start': 'New York, NY', 'destination': 'Chicago, IL'}, format='json')
        self.assertEqual(resp1.status_code, status.HTTP_200_OK)
        self.assertEqual(resp1.data['total_distance_miles'], 790.0)
        self.assertEqual(len(resp1.data['fuel_stops']), 1)
        self.assertIn('cost_breakdown', resp1.data)

        # Second call should hit cache and NOT call fetch_driving_route again
        resp2 = self.client.post(url, {'start': 'New York, NY', 'destination': 'Chicago, IL'}, format='json')
        self.assertEqual(resp2.status_code, status.HTTP_200_OK)
        self.assertEqual(mock_route.call_count, 1)

    @patch('routing.views.fetch_driving_route', side_effect=RoutingError('External API down'))
    def test_external_api_failure_returns_502(self, _mock_route):
        url = reverse('optimize-route')
        resp = self.client.post(url, {'start': 'New York, NY', 'destination': 'Chicago, IL'}, format='json')
        self.assertEqual(resp.status_code, status.HTTP_502_BAD_GATEWAY)

    def test_same_start_and_destination_validation(self):
        url = reverse('optimize-route')
        resp = self.client.post(url, {'start': 'New York, NY', 'destination': 'New York, NY'}, format='json')
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_missing_fields_validation(self):
        url = reverse('optimize-route')
        resp = self.client.post(url, {}, format='json')
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
