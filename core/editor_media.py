"""Location search for the parking editor."""
import requests
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_GET

@login_required
@require_GET
def search_places(request):
    q = request.GET.get('q', '').strip()[:200]
    if len(q) < 2:
        return JsonResponse({'error': 'Enter at least two characters.'}, status=400)
    try:
        response = requests.get('https://nominatim.openstreetmap.org/search',
            params={'q': q, 'format': 'json', 'limit': 5, 'addressdetails': 1},
            headers={'User-Agent': 'WyoParking/1.0 (location search; contact site administrator)'}, timeout=9)
        response.raise_for_status()
        return JsonResponse({'results': [
            {'name': x['display_name'], 'lat': float(x['lat']), 'lon': float(x['lon']),
             'boundingbox': x.get('boundingbox')} for x in response.json()]})
    except (requests.RequestException, ValueError, KeyError):
        return JsonResponse({'error': 'Location service is unavailable. Try again later.'}, status=502)


