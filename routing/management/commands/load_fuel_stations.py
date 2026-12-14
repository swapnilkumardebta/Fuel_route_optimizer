from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from routing.services.csv_importer import import_fuel_stations_from_csv


class Command(BaseCommand):
    help = 'Import US fuel stations from CSV and geocode them via US Census Geocoder.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--csv',
            type=str,
            default=str(settings.BASE_DIR / 'fuel-prices-for-be-assessment.csv'),
            help='Path to the fuel prices CSV file.',
        )
        parser.add_argument(
            '--skip-geocode',
            action='store_true',
            help='Import CSV records without calling the US Census Geocoder.',
        )

    def handle(self, *args, **options):
        csv_path = Path(options['csv'])
        geocode = not options['skip_geocode']

        try:
            saved, geocoded = import_fuel_stations_from_csv(csv_path, geocode=geocode)
        except FileNotFoundError as exc:
            raise CommandError(str(exc)) from exc

        self.stdout.write(
            self.style.SUCCESS(
                f'Successfully imported {saved} US fuel stations ({geocoded} newly geocoded).'
            )
        )

