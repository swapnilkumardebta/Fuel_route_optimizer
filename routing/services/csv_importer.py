import csv
import logging
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Dict, Tuple

from django.db import transaction

from routing.models import FuelStation
from routing.services.geocoder import batch_geocode_stations

logger = logging.getLogger(__name__)

US_STATES = {
    'AL', 'AK', 'AZ', 'AR', 'CA', 'CO', 'CT', 'DE', 'FL', 'GA',
    'HI', 'ID', 'IL', 'IN', 'IA', 'KS', 'KY', 'LA', 'ME', 'MD',
    'MA', 'MI', 'MN', 'MS', 'MO', 'MT', 'NE', 'NV', 'NH', 'NJ',
    'NM', 'NY', 'NC', 'ND', 'OH', 'OK', 'OR', 'PA', 'RI', 'SC',
    'SD', 'TN', 'TX', 'UT', 'VT', 'VA', 'WA', 'WV', 'WI', 'WY',
    'DC',
}


def import_fuel_stations_from_csv(csv_path: Path, geocode: bool = True) -> Tuple[int, int]:
    """
    Parse the OPIS CSV, filter to US states, deduplicate by OPIS ID (keeping lowest price),
    upsert into PostgreSQL, and optionally batch-geocode missing coordinates.

    Returns (total_saved, total_geocoded).
    """
    if not csv_path.exists():
        raise FileNotFoundError(f'CSV file not found: {csv_path}')

    deduped: Dict[int, dict] = {}
    skipped = 0

    with csv_path.open('r', encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                opis_id = int(row['OPIS Truckstop ID'].strip())
                state = row['State'].strip().upper()
                if state not in US_STATES:
                    skipped += 1
                    continue

                price = Decimal(row['Retail Price'].strip())
                if price <= 0:
                    skipped += 1
                    continue

                rack_raw = row.get('Rack ID', '').strip()
                rack_id = int(rack_raw) if rack_raw else None

                existing = deduped.get(opis_id)
                if existing is None or price < existing['retail_price']:
                    deduped[opis_id] = {
                        'opis_id': opis_id,
                        'name': row['Truckstop Name'].strip(),
                        'address': row['Address'].strip(),
                        'city': row['City'].strip(),
                        'state': state,
                        'rack_id': rack_id,
                        'retail_price': price,
                    }
            except (KeyError, ValueError, InvalidOperation):
                skipped += 1
                continue

    logger.info('Parsed %d unique US stations (%d rows skipped).', len(deduped), skipped)

    with transaction.atomic():
        for item in deduped.values():
            FuelStation.objects.update_or_create(
                opis_id=item['opis_id'],
                defaults={
                    'name': item['name'],
                    'address': item['address'],
                    'city': item['city'],
                    'state': item['state'],
                    'rack_id': item['rack_id'],
                    'retail_price': item['retail_price'],
                },
            )

    geocoded_count = 0
    if geocode:
        pending = list(
            FuelStation.objects.filter(is_geocoded=False).values(
                'opis_id', 'address', 'city', 'state'
            )
        )
        if pending:
            coords_map = batch_geocode_stations(pending)
            for station in FuelStation.objects.filter(opis_id__in=coords_map.keys()):
                lat, lon = coords_map[station.opis_id]
                station.latitude = lat
                station.longitude = lon
                station.is_geocoded = True
                station.save(update_fields=['latitude', 'longitude', 'is_geocoded', 'updated_at'])
                geocoded_count += 1

    return len(deduped), geocoded_count

