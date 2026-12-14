import csv
import io
import logging
from typing import Dict, List, Optional, Tuple

import requests

logger = logging.getLogger(__name__)

CENSUS_BATCH_URL = 'https://geocoding.geo.census.gov/geocoder/locations/addressbatch'
CENSUS_SINGLE_URL = 'https://geocoding.geo.census.gov/geocoder/locations/onelineaddress'
BENCHMARK = 'Public_AR_Current'


def batch_geocode_stations(
    stations: List[Dict[str, str]],
    batch_size: int = 500,
    timeout: int = 60,
) -> Dict[int, Tuple[float, float]]:
    """
    Batch-geocode stations using the US Census Geocoder addressbatch endpoint.

    Each item in `stations` must have: `id` (opis_id), `address`, `city`, `state`.
    Returns a dict mapping `opis_id -> (latitude, longitude)`.
    """
    results: Dict[int, Tuple[float, float]] = {}

    for i in range(0, len(stations), batch_size):
        chunk = stations[i : i + batch_size]
        csv_buffer = io.StringIO()
        writer = csv.writer(csv_buffer)
        for s in chunk:
            writer.writerow([s['opis_id'], s['address'], s['city'], s['state'], ''])

        files = {
            'addressFile': ('addresses.csv', csv_buffer.getvalue().encode('utf-8'), 'text/csv'),
        }
        data = {'benchmark': BENCHMARK}

        try:
            resp = requests.post(CENSUS_BATCH_URL, files=files, data=data, timeout=timeout)
            resp.raise_for_status()
        except requests.RequestException as exc:
            logger.warning('US Census batch geocoding failed for chunk %d: %s', i, exc)
            continue

        reader = csv.reader(io.StringIO(resp.text))
        for row in reader:
            if len(row) < 6:
                continue
            try:
                opis_id = int(row[0].strip().strip('"'))
                match_status = row[2].strip().strip('"')
                if match_status == 'Match' and row[5].strip():
                    lon_str, lat_str = row[5].strip().strip('"').split(',')
                    results[opis_id] = (float(lat_str), float(lon_str))
            except (ValueError, IndexError):
                continue

        logger.info(
            'Geocoded batch %d-%d: %d/%d matched',
            i,
            i + len(chunk),
            len(results),
            i + len(chunk),
        )

    return results


def geocode_single_address(address: str, timeout: int = 15) -> Optional[Tuple[float, float]]:
    """Geocode a single US address/city using the US Census Geocoder."""
    params = {
        'address': address,
        'benchmark': BENCHMARK,
        'format': 'json',
    }
    try:
        resp = requests.get(CENSUS_SINGLE_URL, params=params, timeout=timeout)
        resp.raise_for_status()
        matches = resp.json().get('result', {}).get('addressMatches', [])
        if matches:
            coords = matches[0]['coordinates']
            return float(coords['y']), float(coords['x'])
    except (requests.RequestException, KeyError, ValueError) as exc:
        logger.warning('Single address geocode failed for "%s": %s', address, exc)
    return None

