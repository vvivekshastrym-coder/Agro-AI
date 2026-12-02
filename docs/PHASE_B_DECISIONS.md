# Phase B Decision Notes (Deferred Until After Real Driver Testing)

*None of the options below are integrated in Phase A.*

## 1. Multi-Farm Route Optimization
- **Use case:** Sequencing 3–10 farm pickups into one truck trip.
- **Cost & Quotas:** Google Route Optimization API / Fleet Routing is billed per optimized vehicle/waypoint (higher SKU cost than standard Routes API).
- **Terms:** Output waypoints/sequence cannot be mixed onto a non-Google map.
- **Test Plan:** Compare driver-chosen pickup order vs. Google Route Optimization across 20 real multi-farm Mandya/Kolar trips; adopt only if fuel/km savings exceed API cost by >= 5x.

## 2. Mappls (MapmyIndia) Geocoding / eLoc Fallback
- **Use case:** Rural Indian village/taluk addressing and 6-character eLoc pins as a second opinion.
- **Cost & Quotas:** Developer trial credits, then per-1,000-request or annual enterprise license.
- **Terms:** Prohibits mixing Mappls outputs onto Google Maps; must render Mappls data on Mappls tiles if displayed.
- **Test Plan:** Benchmark eLoc + Mappls Geocoding hit rate vs. Google Geocoding on 100 rural Karnataka farm addresses.

## 3. Mapbox Offline Regions
- **Use case:** Offline map tile caching in zero-connectivity rural corridors.
- **Cost & Quotas:** Mapbox Mobile SDK MAU + offline tile pack quotas.
- **Terms:** Strict tile pack limits; Google Maps turn-by-turn intent already supports offline Google Maps areas at \$0 API cost.
- **Test Plan:** Measure driver drop-off rate in low-network zones using Google Maps device intent first; add Mapbox offline only if device intent proves insufficient.
