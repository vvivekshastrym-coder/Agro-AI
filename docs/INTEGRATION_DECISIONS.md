# Integration decisions: maps

Provider: Google Maps Platform (owner's key). Terms and pricing read on 2026-12-14 by an automated page reader. Confirm them yourself before launch; only the first part of the service terms was read word for word.

## Sources

- Service terms (last modified 2026-12-09): https://cloud.google.com/maps-platform/terms/maps-service-terms
- Places policies: https://developers.google.com/maps/documentation/places/web-service/policies
- Geocoding policies: https://developers.google.com/maps/documentation/geocoding/policies
- Routes policies: https://developers.google.com/maps/documentation/routes/policies
- India pricing: https://developers.google.com/maps/billing-and-pricing/pricing-india

## Storage and display rules, and what we do

| Rule | What we do |
|---|---|
| Latitude and longitude from Geocoding, Places and Routes may be cached for up to 30 days | We store no Google coordinates. Pickup points use the phone's own GPS. |
| Geocoding addresses may be kept longer only for the same user's own use | Farm setup keeps the district and village the farmer confirms |
| An address the user selects, and could have typed, is not restricted | A chosen suggestion fills only the village name |
| These results must not be used with a non-Google map | Any future map must be a Google map |
| "Google Maps" attribution is required where results appear without a map | Shown under suggestions and in the location note |
| Place IDs may be stored | Not stored |
| Storing route distance and duration was **not found to be permitted** | **Open question for step 6.3**, which planned to snapshot them on each quote. Decide before building. |

No India-specific usage or caching terms were found on these pages.

## Price (India, USD per 1,000; free events per month)

| Service | Free | Price |
|---|---|---|
| Geocoding | 70,000 | $1.50 |
| Autocomplete (per request) | 70,000 | $0.85 |
| Compute Routes Essentials | 70,000 | $1.50 |
| Compute Routes Pro (traffic-aware) | 35,000 | $3.00 |

The code requests traffic-aware routes, which is probably billed as Pro. The rupee estimates in `map_provider.py` are higher than these list prices, so the budget stops early rather than late.

## Coverage, caching and rural notes

- Live check on 2026-12-14: Mandya and Mysuru resolved correctly, with district, village and PIN. A point near Dudda returned a neighbouring village (Madchakanahalli), so the farmer must be asked to check it.
- Rural road accuracy has not been field tested.
- Other providers (Mappls, Ola Maps, OpenStreetMap routing) have not been compared.

## Configuration

- `GOOGLE_MAPS_SERVER_KEY`: server only (Vercel environment settings).
- `MAPS_PROVIDER`: defaults to `google`; any other value turns provider calls off. No second provider is implemented yet.
- `maps_address_search` switch: off by default. The Super Admin turns it on in the admin console.
- No browser or Android key is needed yet: no map is drawn.
