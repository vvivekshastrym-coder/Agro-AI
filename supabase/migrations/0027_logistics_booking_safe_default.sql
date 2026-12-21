-- Logistics booking: app only, and closed until the Super Admin opens it.
-- Web = preview_app_required (shows only "Get the app"), App = full, Global = OFF.
-- Also allows web_mode 'off' and records the change in the audit log with old and new values.

ALTER TABLE public.app_feature_configs DROP CONSTRAINT IF EXISTS app_feature_configs_web_mode_check;
ALTER TABLE public.app_feature_configs
  ADD CONSTRAINT app_feature_configs_web_mode_check CHECK (web_mode IN ('off', 'preview_app_required', 'full'));

INSERT INTO public.admin_audit_logs (id, actor_id, actor_role, action, target_entity, target_id, details)
SELECT gen_random_uuid()::text, NULL, 'system', 'app_feature_config_updated', 'app_feature_configs', 'logistics_booking',
       jsonb_build_object('old', jsonb_build_object('enabled_globally', enabled_globally, 'web_mode', web_mode, 'app_mode', app_mode),
                          'new', jsonb_build_object('enabled_globally', false, 'web_mode', 'preview_app_required', 'app_mode', 'full'),
                          'source', 'migration 0027')
FROM public.app_feature_configs
WHERE feature_key = 'logistics_booking'
  AND (enabled_globally IS DISTINCT FROM false OR web_mode IS DISTINCT FROM 'preview_app_required' OR app_mode IS DISTINCT FROM 'full');

UPDATE public.app_feature_configs
   SET enabled_globally = FALSE, web_mode = 'preview_app_required', app_mode = 'full', updated_at = NOW()
 WHERE feature_key = 'logistics_booking';
