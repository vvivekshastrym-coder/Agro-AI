-- Stops new transport bookings at once. Existing bookings are not touched.
update public.platform_features set state = 'disabled', changed_at = now() where key = 'logistics_booking';
update public.app_feature_configs set enabled_globally = false, updated_at = now() where feature_key = 'logistics_booking';
