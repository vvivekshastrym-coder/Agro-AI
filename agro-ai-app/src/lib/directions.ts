/** Turn-by-turn directions in the phone's maps app. A plain link: no key, no API charge.
 *  The app shell opens outside links in other apps, so nothing native is needed. */
export function directionsUrl(pin: { lat: number | null; lng: number | null } | null, parts: (string | null | undefined)[]): string {
  const destination = pin && pin.lat !== null && pin.lng !== null
    ? `${pin.lat},${pin.lng}`
    : [...parts, "India"].filter(Boolean).join(", ");
  return `https://www.google.com/maps/dir/?api=1&travelmode=driving&destination=${encodeURIComponent(destination)}`;
}
