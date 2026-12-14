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


class CostCalculatorTests(TestCase):
    def test_haversine_known_distance(self):
        # NYC (40.7128, -74.0060) to Newark, NJ (40.7357, -74.1724) ~ 8.9 miles
        dist = haversine_miles(40.7128, -74.0060, 40.7357, -74.1724)
        self.assertGreater(dist, 7.0)
        self.assertLess(dist, 12.0)

    def test_compute_cost_summary(self):
        stops = [
            {'refuel_cost_usd': 100.0},
            {'refuel_cost_usd': 55.5},
        ]
        summary = compute_cost_summary(stops, total_distance_miles=600.0)
        self.assertEqual(summary['total_gallons_consumed'], 60.0)
        self.assertEqual(summary['total_estimated_fuel_cost_usd'], 155.5)


class FuelOptimizerTests(TestCase):
    def setUp(self):
        # Straight-ish line along latitude 40.0 from lon -74.0 to lon -86.0 (~635 miles)
        self.geometry = {
            'type': 'LineString',
            'coordinates': [
                [-74.0, 40.0],
                [-78.0, 40.0],
                [-82.0, 40.0],
                [-86.0, 40.0],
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

    def test_short_trip_no_stops_needed(self):
        result = optimize_fuel_stops(self.geometry, total_distance_miles=300.0)
        self.assertEqual(result['fuel_stops'], [])
        self.assertEqual(result['total_gallons_consumed'], 30.0)
        self.assertEqual(result['total_estimated_fuel_cost_usd'], 0.0)

    def test_long_trip_selects_cheapest_reachable_stop(self):
        result = optimize_fuel_stops(self.geometry, total_distance_miles=635.0)
        self.assertEqual(len(result['fuel_stops']), 1)
        self.assertEqual(result['fuel_stops'][0]['opis_id'], 2)
        self.assertEqual(result['fuel_stops'][0]['name'], 'Cheap Stop')

    def test_no_stations_in_range_raises_error(self):
        FuelStation.objects.all().delete()
        with self.assertRaises(OptimizationError):
            optimize_fuel_stops(self.geometry, total_distance_miles=635.0)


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
    def test_optimize_route_success(self, mock_route):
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
        resp = self.post_json(url, {'start': 'New York, NY', 'destination': 'Chicago, IL'})
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data['total_distance_miles'], 790.0)
        self.assertEqual(len(resp.data['fuel_stops']), 1)
        self.assertEqual(resp.data['total_gallons_consumed'], 79.0)

    def post_json(self, url, data):
        return self.client.post(url, data, format='json')

    def test_same_start_and_destination_validation(self):
        url = reverse('optimize-route')
        resp = self.post_json(url, {'start': 'New York, NY', 'destination': 'New York, NY'})
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
