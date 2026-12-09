CREATE TABLE IF NOT EXISTS admins (
  id {PK}, username VARCHAR(64) UNIQUE NOT NULL, password_hash TEXT NOT NULL, created_at TEXT NOT NULL,
  role VARCHAR(16) NOT NULL DEFAULT 'admin', active INTEGER NOT NULL DEFAULT 1,
  must_change_password INTEGER NOT NULL DEFAULT 0, source VARCHAR(8) NOT NULL DEFAULT 'local');
CREATE TABLE IF NOT EXISTS devices (
  id {PK}, hostname VARCHAR(63) UNIQUE NOT NULL, win_user TEXT, department TEXT, ip TEXT, mac TEXT,
  agent_version TEXT, ring VARCHAR(16) NOT NULL DEFAULT 'pilot', api_key_hash VARCHAR(64) NOT NULL,
  last_seen TEXT, created_at TEXT NOT NULL,
  os_family VARCHAR(16) NOT NULL DEFAULT 'unknown', os_version VARCHAR(160), architecture VARCHAR(32),
  cpu_percent REAL, memory_total_mb BIGINT, memory_used_mb BIGINT, disk_total_mb BIGINT, disk_used_mb BIGINT,
  uptime_seconds BIGINT, telemetry_at TEXT, monitoring_status VARCHAR(20) NOT NULL DEFAULT 'unknown', monitoring_message TEXT);
CREATE TABLE IF NOT EXISTS file_events (
  id {PK}, ts TEXT NOT NULL, win_user TEXT, device TEXT, ip TEXT, action TEXT NOT NULL,
  file TEXT, process TEXT, result TEXT NOT NULL, event_key VARCHAR(64) UNIQUE,
  source_event_id INTEGER, record_id VARCHAR(32), logon_id VARCHAR(32), handle_id VARCHAR(32),
  access_mask VARCHAR(16), share_name VARCHAR(128), client_device VARCHAR(63), client_match VARCHAR(16));
CREATE TABLE IF NOT EXISTS device_ip_history (
  id {PK}, device_id INTEGER NOT NULL, ip VARCHAR(45) NOT NULL,
  seen_from VARCHAR(40) NOT NULL, seen_to VARCHAR(40));
CREATE TABLE IF NOT EXISTS requests (
  id {PK}, requester TEXT NOT NULL, action TEXT NOT NULL, path TEXT NOT NULL, reason TEXT NOT NULL,
  status VARCHAR(20) NOT NULL DEFAULT 'pending', created_at TEXT NOT NULL,
  decided_by TEXT, decided_at TEXT, expires_at TEXT, revoked_at TEXT);
CREATE TABLE IF NOT EXISTS audit (
  id {PK}, ts TEXT NOT NULL, actor TEXT, action TEXT NOT NULL, target TEXT NOT NULL,
  outcome TEXT NOT NULL, prev_hash VARCHAR(64) UNIQUE NOT NULL, hash VARCHAR(64) NOT NULL,
  source_machine VARCHAR(63) NOT NULL DEFAULT '', source_ip VARCHAR(45) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS settings (key_name VARCHAR(64) PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS folders (id {PK}, path {PATH_TYPE} NOT NULL, state VARCHAR(40) NOT NULL DEFAULT 'Monitored', target_os VARCHAR(16) NOT NULL DEFAULT 'windows', target_host VARCHAR(63) NOT NULL DEFAULT '', UNIQUE(path,target_os,target_host));
CREATE TABLE IF NOT EXISTS probes (id {PK}, ts TEXT NOT NULL, folder TEXT NOT NULL, result TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS device_commands (
  id {PK}, device_id INTEGER NOT NULL, command TEXT NOT NULL, status VARCHAR(20) NOT NULL DEFAULT 'pending',
  output TEXT, created_at TEXT NOT NULL, executed_at TEXT);
CREATE TABLE IF NOT EXISTS recovery_events (
  id {PK}, event_key VARCHAR(64) UNIQUE NOT NULL, ts VARCHAR(40) NOT NULL, device_id INTEGER NOT NULL,
  kind VARCHAR(32) NOT NULL, relative_path VARCHAR(4000) NOT NULL, version_id VARCHAR(64),
  sha256 VARCHAR(64), bytes BIGINT, grant_id VARCHAR(64), message TEXT NOT NULL,
  received_at VARCHAR(40) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS enrollment_settings (
  id {PK}, open INTEGER NOT NULL DEFAULT 0, token_hash VARCHAR(64) NOT NULL DEFAULT '',
  expires_at VARCHAR(40) NOT NULL DEFAULT '', updated_at VARCHAR(40) NOT NULL DEFAULT '',
  updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS repository_settings (
  id {PK}, repository_root VARCHAR(400) NOT NULL DEFAULT '', repository_name VARCHAR(120) NOT NULL DEFAULT '',
  verified_at VARCHAR(40) NOT NULL DEFAULT '',
  updated_at VARCHAR(40) NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS repository_tests (
  id {PK}, ts VARCHAR(40) NOT NULL, path VARCHAR(400) NOT NULL, check_name VARCHAR(16) NOT NULL,
  status VARCHAR(16) NOT NULL, ran_from VARCHAR(63) NOT NULL DEFAULT '', detail TEXT NOT NULL,
  elapsed_ms INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS recovery_agents (
  device_id INTEGER PRIMARY KEY, host_name VARCHAR(63) NOT NULL, mode VARCHAR(16) NOT NULL,
  protected_root VARCHAR(400) NOT NULL, monitoring_status VARCHAR(20) NOT NULL,
  message TEXT NOT NULL, reported_at VARCHAR(40) NOT NULL);
CREATE TABLE IF NOT EXISTS ad_settings (
  id {PK}, enabled INTEGER NOT NULL DEFAULT 0, server TEXT NOT NULL DEFAULT '', port INTEGER NOT NULL DEFAULT 636,
  transport VARCHAR(10) NOT NULL DEFAULT 'ldaps', base_dn TEXT NOT NULL DEFAULT '', bind_dn TEXT NOT NULL DEFAULT '',
  group_map TEXT NOT NULL DEFAULT '{}', ca_cert_file TEXT NOT NULL DEFAULT '',
  plaintext_acknowledged INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS alert_settings (
  id {PK}, enabled INTEGER NOT NULL DEFAULT 0, smtp_host TEXT NOT NULL DEFAULT '', smtp_port INTEGER NOT NULL DEFAULT 587,
  smtp_security VARCHAR(10) NOT NULL DEFAULT 'starttls', smtp_username TEXT NOT NULL DEFAULT '',
  mail_from TEXT NOT NULL DEFAULT '', recipients TEXT NOT NULL DEFAULT '',
  offline_seconds INTEGER NOT NULL DEFAULT 30, cooldown_minutes INTEGER NOT NULL DEFAULT 60,
  updated_at TEXT NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS alert_state (
  device_id INTEGER PRIMARY KEY, state VARCHAR(10) NOT NULL, alerted_at VARCHAR(40) NOT NULL,
  detail TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS worker_config_state (
  device_id INTEGER PRIMARY KEY, version INTEGER NOT NULL, reported_at VARCHAR(40) NOT NULL);
CREATE TABLE IF NOT EXISTS worker_settings (
  id {PK}, configured INTEGER NOT NULL DEFAULT 0, version INTEGER NOT NULL DEFAULT 1,
  include_extensions TEXT NOT NULL DEFAULT '', exclude_extensions TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS burst_settings (
  id {PK}, enabled INTEGER NOT NULL DEFAULT 1, window_seconds INTEGER NOT NULL DEFAULT 60,
  threshold_files INTEGER NOT NULL DEFAULT 300, cooldown_minutes INTEGER NOT NULL DEFAULT 30,
  updated_at TEXT NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS security_alerts (
  id {PK}, ts VARCHAR(40) NOT NULL, kind VARCHAR(24) NOT NULL, device VARCHAR(63) NOT NULL,
  detail TEXT NOT NULL, file_count INTEGER NOT NULL DEFAULT 0, event_count INTEGER NOT NULL DEFAULT 0,
  notified TEXT NOT NULL DEFAULT '', acknowledged_by VARCHAR(64), acknowledged_at VARCHAR(40),
  drill INTEGER NOT NULL DEFAULT 0, ovr_ref VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS report_settings (
  id {PK}, enabled INTEGER NOT NULL DEFAULT 1, weekday INTEGER NOT NULL DEFAULT 0,
  hour INTEGER NOT NULL DEFAULT 8, top_n INTEGER NOT NULL DEFAULT 10,
  language VARCHAR(8) NOT NULL DEFAULT 'en',
  last_sent_at VARCHAR(40) NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS canary_settings (
  id {PK}, enabled INTEGER NOT NULL DEFAULT 1, names TEXT NOT NULL DEFAULT '',
  version INTEGER NOT NULL DEFAULT 1,
  updated_at TEXT NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS canaries (
  id {PK}, device VARCHAR(63) NOT NULL, path VARCHAR(400) NOT NULL,
  state VARCHAR(12) NOT NULL DEFAULT 'pending', command_id INTEGER, note VARCHAR(200) NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT '', planted_at TEXT, last_touched_at TEXT);
CREATE TABLE IF NOT EXISTS signal_settings (
  id {PK}, shadow_copy INTEGER NOT NULL DEFAULT 1, entropy INTEGER NOT NULL DEFAULT 1,
  extensions INTEGER NOT NULL DEFAULT 1, processes INTEGER NOT NULL DEFAULT 1,
  extension_list TEXT NOT NULL DEFAULT '', process_list TEXT NOT NULL DEFAULT '',
  entropy_threshold REAL NOT NULL DEFAULT 7.5, version INTEGER NOT NULL DEFAULT 1,
  updated_at TEXT NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS signal_events (
  id {PK}, ts VARCHAR(40) NOT NULL, device VARCHAR(63) NOT NULL, kind VARCHAR(32) NOT NULL,
  account VARCHAR(80) NOT NULL DEFAULT '', file VARCHAR(400) NOT NULL DEFAULT '',
  detail TEXT NOT NULL DEFAULT '', confidence REAL NOT NULL DEFAULT 1,
  source VARCHAR(24) NOT NULL DEFAULT 'agent', alert_id INTEGER);
CREATE TABLE IF NOT EXISTS usage_settings (
  id {PK}, enabled INTEGER NOT NULL DEFAULT 1, interval_hours INTEGER NOT NULL DEFAULT 24,
  start_hour INTEGER NOT NULL DEFAULT 2, exclude_names TEXT NOT NULL DEFAULT '',
  version INTEGER NOT NULL DEFAULT 1,
  updated_at TEXT NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS usage_scans (
  id {PK}, device_id INTEGER NOT NULL, root VARCHAR(400) NOT NULL, started_at VARCHAR(40) NOT NULL,
  finished_at VARCHAR(40) NOT NULL, errors TEXT NOT NULL DEFAULT '', owner_count INTEGER NOT NULL DEFAULT 0,
  file_count BIGINT NOT NULL DEFAULT 0, byte_count BIGINT NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS usage_owners (
  id {PK}, scan_id INTEGER NOT NULL, owner VARCHAR(160) NOT NULL, files BIGINT NOT NULL DEFAULT 0,
  bytes BIGINT NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS response_settings (
  id {PK}, auto_respond INTEGER NOT NULL DEFAULT 1, cut_smb INTEGER NOT NULL DEFAULT 1,
  disable_ad INTEGER NOT NULL DEFAULT 1, allow_accounts TEXT NOT NULL DEFAULT '',
  allow_machines TEXT NOT NULL DEFAULT '', backup_window_enabled INTEGER NOT NULL DEFAULT 1,
  backup_start_hour INTEGER NOT NULL DEFAULT 20, backup_end_hour INTEGER NOT NULL DEFAULT 6,
  backup_timezone VARCHAR(64) NOT NULL DEFAULT 'Africa/Cairo',
  armed INTEGER NOT NULL DEFAULT 0, kill_switch INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS security_responses (
  id {PK}, ts VARCHAR(40) NOT NULL, alert_id INTEGER, device VARCHAR(63) NOT NULL,
  account VARCHAR(160) NOT NULL, trigger_file VARCHAR(400) NOT NULL DEFAULT '',
  file_count INTEGER NOT NULL DEFAULT 0, event_count INTEGER NOT NULL DEFAULT 0,
  smb_state VARCHAR(24) NOT NULL DEFAULT 'not requested', smb_detail TEXT NOT NULL DEFAULT '',
  ad_state VARCHAR(24) NOT NULL DEFAULT 'not requested', ad_detail TEXT NOT NULL DEFAULT '',
  command_id INTEGER, reenabled_by VARCHAR(64), reenabled_at VARCHAR(40),
  drill INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS recovery_purges (
  id {PK}, grant_key VARCHAR(64) UNIQUE NOT NULL, ts VARCHAR(40) NOT NULL, device_id INTEGER NOT NULL,
  relative_path VARCHAR(4000) NOT NULL, reason VARCHAR(200) NOT NULL, actor VARCHAR(64) NOT NULL,
  expires_at VARCHAR(40) NOT NULL, state VARCHAR(16) NOT NULL DEFAULT 'approved', applied_at VARCHAR(40));
-- An approval is used once. The request ID is also the idempotency key, so a retried request
-- returns the same answer and a reused ID with different metadata is refused instead of overwriting.
-- A device retry with the same X-Request-Id replays this row instead of doing the work twice.
CREATE TABLE IF NOT EXISTS agent_requests (
  id {PK}, request_key VARCHAR(160) UNIQUE NOT NULL, device_id INTEGER NOT NULL,
  body_hash VARCHAR(64) NOT NULL, status INTEGER NOT NULL DEFAULT 0, response TEXT NOT NULL DEFAULT '',
  created_at VARCHAR(40) NOT NULL);
CREATE TABLE IF NOT EXISTS approval_requests (
  id {PK}, request_id VARCHAR(64) UNIQUE NOT NULL, kind VARCHAR(40) NOT NULL,
  payload_hash VARCHAR(64) NOT NULL, payload TEXT NOT NULL, actor VARCHAR(64) NOT NULL,
  state VARCHAR(16) NOT NULL DEFAULT 'approved', created_at VARCHAR(40) NOT NULL,
  expires_at VARCHAR(40) NOT NULL, consumed_at VARCHAR(40), consumed_by VARCHAR(64));
CREATE TABLE IF NOT EXISTS upload_requests (
  id {PK}, storage_key VARCHAR(32) UNIQUE NOT NULL, file_name VARCHAR(255) NOT NULL,
  sha256 VARCHAR(64) NOT NULL, bytes BIGINT NOT NULL, reason TEXT NOT NULL,
  status VARCHAR(16) NOT NULL DEFAULT 'pending', submitted_by VARCHAR(64) NOT NULL,
  created_at VARCHAR(40) NOT NULL, decided_by VARCHAR(64), decided_at VARCHAR(40));

CREATE TABLE IF NOT EXISTS whatsapp_settings (
  id {PK}, enabled INTEGER NOT NULL DEFAULT 0, provider VARCHAR(16) NOT NULL DEFAULT 'cloud_api',
  recipients TEXT NOT NULL DEFAULT '', phone_number_id VARCHAR(32) NOT NULL DEFAULT '',
  template_name VARCHAR(64) NOT NULL DEFAULT 'fileguard_alert',
  template_language VARCHAR(16) NOT NULL DEFAULT 'ar',
  api_version VARCHAR(16) NOT NULL DEFAULT 'v21.0', gateway_url VARCHAR(400) NOT NULL DEFAULT '',
  notify_burst INTEGER NOT NULL DEFAULT 1, notify_signals INTEGER NOT NULL DEFAULT 1,
  updated_at TEXT NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS whatsapp_log (
  id {PK}, ts VARCHAR(40) NOT NULL, kind VARCHAR(24) NOT NULL, device VARCHAR(63) NOT NULL DEFAULT '',
  recipient VARCHAR(32) NOT NULL DEFAULT '', state VARCHAR(12) NOT NULL DEFAULT '',
  detail VARCHAR(300) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS afterhours_settings (
  id {PK}, enabled INTEGER NOT NULL DEFAULT 1, work_start_hour INTEGER NOT NULL DEFAULT 8,
  work_end_hour INTEGER NOT NULL DEFAULT 19, weekend_days VARCHAR(16) NOT NULL DEFAULT '4,5',
  weekend_all_day INTEGER NOT NULL DEFAULT 1, timezone VARCHAR(64) NOT NULL DEFAULT 'Africa/Cairo',
  min_files INTEGER NOT NULL DEFAULT 5, cooldown_minutes INTEGER NOT NULL DEFAULT 120,
  attendance_grace_minutes INTEGER NOT NULL DEFAULT 15,
  allow_accounts TEXT NOT NULL DEFAULT '', allow_machines TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS afterhours_state (
  id {PK}, device VARCHAR(63) NOT NULL, account VARCHAR(160) NOT NULL,
  alerted_at VARCHAR(40) NOT NULL, files INTEGER NOT NULL DEFAULT 0,
  detail VARCHAR(300) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS removable_settings (
  id {PK}, enabled INTEGER NOT NULL DEFAULT 1, alert_on_connect INTEGER NOT NULL DEFAULT 1,
  min_files INTEGER NOT NULL DEFAULT 5, window_minutes INTEGER NOT NULL DEFAULT 10,
  cooldown_minutes INTEGER NOT NULL DEFAULT 60, allow_devices TEXT NOT NULL DEFAULT '',
  allow_accounts TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS removable_devices (
  id {PK}, device VARCHAR(63) NOT NULL, volume VARCHAR(8) NOT NULL,
  label VARCHAR(64) NOT NULL DEFAULT '', serial VARCHAR(64) NOT NULL DEFAULT '',
  first_seen VARCHAR(40) NOT NULL, last_seen VARCHAR(40) NOT NULL,
  present INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS removable_writes (
  id {PK}, ts VARCHAR(40) NOT NULL, device VARCHAR(63) NOT NULL, volume VARCHAR(8) NOT NULL,
  account VARCHAR(160) NOT NULL DEFAULT '', file VARCHAR(400) NOT NULL DEFAULT '',
  action VARCHAR(40) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS removable_state (
  id {PK}, device VARCHAR(63) NOT NULL, volume VARCHAR(8) NOT NULL,
  alerted_at VARCHAR(40) NOT NULL, detail VARCHAR(300) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS sensitive_settings (
  id {PK}, enabled INTEGER NOT NULL DEFAULT 1, patterns TEXT NOT NULL DEFAULT '',
  min_files INTEGER NOT NULL DEFAULT 10, window_minutes INTEGER NOT NULL DEFAULT 10,
  cooldown_minutes INTEGER NOT NULL DEFAULT 60, allow_accounts TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS sensitive_hits (
  id {PK}, ts VARCHAR(40) NOT NULL, device VARCHAR(63) NOT NULL,
  account VARCHAR(160) NOT NULL DEFAULT '', file VARCHAR(400) NOT NULL DEFAULT '',
  action VARCHAR(40) NOT NULL DEFAULT '', pattern VARCHAR(80) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS sensitive_state (
  id {PK}, device VARCHAR(63) NOT NULL, account VARCHAR(160) NOT NULL,
  alerted_at VARCHAR(40) NOT NULL, detail VARCHAR(300) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS afterhours_overrides (
  id {PK}, account VARCHAR(160) NOT NULL, work_start_hour INTEGER NOT NULL DEFAULT 19,
  work_end_hour INTEGER NOT NULL DEFAULT 7, weekend_days VARCHAR(16) NOT NULL DEFAULT '4,5',
  note VARCHAR(120) NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS gahar_settings (
  id {PK}, hospital_name VARCHAR(120) NOT NULL DEFAULT 'Nile of Hope Hospital',
  policy_refs TEXT NOT NULL DEFAULT '', period_days INTEGER NOT NULL DEFAULT 30,
  updated_at TEXT NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS drill_settings (
  id {PK}, enabled INTEGER NOT NULL DEFAULT 0, file_count INTEGER NOT NULL DEFAULT 500,
  account VARCHAR(160) NOT NULL DEFAULT 'NILEHOPE\fire-drill',
  device VARCHAR(63) NOT NULL DEFAULT 'DRILL-DECOY-01',
  send_email INTEGER NOT NULL DEFAULT 1,
  updated_at TEXT NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS drill_runs (
  id {PK}, ts VARCHAR(40) NOT NULL, actor VARCHAR(64) NOT NULL,
  file_count INTEGER NOT NULL DEFAULT 0, detected INTEGER NOT NULL DEFAULT 0,
  alerted INTEGER NOT NULL DEFAULT 0, mailed VARCHAR(120) NOT NULL DEFAULT '',
  responded INTEGER NOT NULL DEFAULT 0, cleaned INTEGER NOT NULL DEFAULT 0,
  result VARCHAR(16) NOT NULL DEFAULT 'failed', detail VARCHAR(400) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS drill_steps (
  id {PK}, run_id INTEGER NOT NULL, position INTEGER NOT NULL, name VARCHAR(40) NOT NULL,
  state VARCHAR(12) NOT NULL DEFAULT 'pass', detail VARCHAR(400) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS baseline_settings (
  id {PK}, enabled INTEGER NOT NULL DEFAULT 1, learning_days INTEGER NOT NULL DEFAULT 14,
  multiplier REAL NOT NULL DEFAULT 8, min_files INTEGER NOT NULL DEFAULT 200,
  updated_at TEXT NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS baseline_days (
  id {PK}, account VARCHAR(160) NOT NULL, day VARCHAR(10) NOT NULL,
  files INTEGER NOT NULL DEFAULT 0, events INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS baseline_state (
  id {PK}, account VARCHAR(160) NOT NULL, day VARCHAR(10) NOT NULL,
  alerted_at VARCHAR(40) NOT NULL, detail VARCHAR(300) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS twofa_settings (
  id {PK}, enabled INTEGER NOT NULL DEFAULT 0, enforce_after_days INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS admin_2fa (
  admin_id INTEGER PRIMARY KEY, secret VARCHAR(64) NOT NULL, enabled INTEGER NOT NULL DEFAULT 0,
  confirmed_at VARCHAR(40) NOT NULL DEFAULT '', last_step BIGINT NOT NULL DEFAULT 0,
  created_at VARCHAR(40) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS admin_recovery_codes (
  id {PK}, admin_id INTEGER NOT NULL, code_hash VARCHAR(64) NOT NULL,
  used_at VARCHAR(40) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS management_settings (
  id {PK}, enabled INTEGER NOT NULL DEFAULT 0, weekday INTEGER NOT NULL DEFAULT 0,
  hour INTEGER NOT NULL DEFAULT 8, recipients TEXT NOT NULL DEFAULT '',
  last_sent_at VARCHAR(40) NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS lockdown_settings (
  id {PK}, cut_sessions INTEGER NOT NULL DEFAULT 1, disable_accounts INTEGER NOT NULL DEFAULT 1,
  allow_accounts TEXT NOT NULL DEFAULT '', allow_machines TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS lockdown_runs (
  id {PK}, started_at VARCHAR(40) NOT NULL, started_by VARCHAR(64) NOT NULL,
  reason TEXT NOT NULL DEFAULT '', state VARCHAR(16) NOT NULL DEFAULT 'active',
  lifted_at VARCHAR(40) NOT NULL DEFAULT '', lifted_by VARCHAR(64) NOT NULL DEFAULT '',
  devices_cut INTEGER NOT NULL DEFAULT 0, accounts_disabled INTEGER NOT NULL DEFAULT 0,
  accounts_text TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS lockdown_steps (
  id {PK}, run_id INTEGER NOT NULL, kind VARCHAR(16) NOT NULL, target VARCHAR(160) NOT NULL,
  state VARCHAR(24) NOT NULL, detail TEXT NOT NULL DEFAULT '', ts VARCHAR(40) NOT NULL);
CREATE TABLE IF NOT EXISTS retention_settings (
  id {PK}, mode VARCHAR(10) NOT NULL DEFAULT 'forever', days INTEGER NOT NULL DEFAULT 0,
  record_paths TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS offsite_settings (
  id {PK}, enabled INTEGER NOT NULL DEFAULT 0, destination_root VARCHAR(400) NOT NULL DEFAULT '',
  key_file VARCHAR(400) NOT NULL DEFAULT '', interval_minutes INTEGER NOT NULL DEFAULT 60,
  max_files_per_run INTEGER NOT NULL DEFAULT 2000, verify_everything INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS restore_settings (
  id {PK}, enabled INTEGER NOT NULL DEFAULT 0, window_days INTEGER NOT NULL DEFAULT 30,
  daily_files INTEGER NOT NULL DEFAULT 20, approval_over INTEGER NOT NULL DEFAULT 20,
  folder VARCHAR(120) NOT NULL DEFAULT 'Restored',
  updated_at TEXT NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS restore_scopes (
  id {PK}, account VARCHAR(64) NOT NULL, prefix VARCHAR(400) NOT NULL, added_at VARCHAR(40) NOT NULL,
  added_by VARCHAR(64) NOT NULL DEFAULT '', UNIQUE(account,prefix));
CREATE TABLE IF NOT EXISTS restore_requests (
  id {PK}, requested_by VARCHAR(64) NOT NULL, device_id INTEGER NOT NULL,
  relative_path VARCHAR(4000) NOT NULL, destination VARCHAR(4000) NOT NULL,
  status VARCHAR(24) NOT NULL DEFAULT 'pending', created_at VARCHAR(40) NOT NULL,
  decided_by VARCHAR(64), decided_at VARCHAR(40), completed_at VARCHAR(40),
  message TEXT NOT NULL DEFAULT '', kind VARCHAR(16) NOT NULL DEFAULT 'staff');
CREATE TABLE IF NOT EXISTS veeam_settings (
  id {PK}, enabled INTEGER NOT NULL DEFAULT 0, base_url VARCHAR(300) NOT NULL DEFAULT '',
  username VARCHAR(120) NOT NULL DEFAULT '', verify_tls INTEGER NOT NULL DEFAULT 1,
  poll_minutes INTEGER NOT NULL DEFAULT 30,
  updated_at TEXT NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS veeam_jobs (
  id {PK}, name VARCHAR(200) NOT NULL UNIQUE, type VARCHAR(60) NOT NULL DEFAULT '',
  status VARCHAR(40) NOT NULL DEFAULT '', last_result VARCHAR(40) NOT NULL DEFAULT 'None',
  last_run VARCHAR(40) NOT NULL DEFAULT '', duration_seconds INTEGER NOT NULL DEFAULT 0,
  next_run VARCHAR(40) NOT NULL DEFAULT '', schedule TEXT NOT NULL DEFAULT '',
  raw TEXT NOT NULL DEFAULT '', polled_at VARCHAR(40) NOT NULL DEFAULT '',
  alerted_result VARCHAR(40) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS verify_settings (
  id {PK}, enabled INTEGER NOT NULL DEFAULT 0, cadence_days INTEGER NOT NULL DEFAULT 90,
  folder VARCHAR(200) NOT NULL DEFAULT 'FileGuard-Verification',
  updated_at TEXT NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS offsite_probes (
  id {PK}, kind VARCHAR(16) NOT NULL, destination VARCHAR(400) NOT NULL, target VARCHAR(200) NOT NULL,
  device_id INTEGER NOT NULL, status VARCHAR(16) NOT NULL DEFAULT 'pending', output TEXT NOT NULL DEFAULT '',
  requested_at VARCHAR(40) NOT NULL, requested_by VARCHAR(64) NOT NULL DEFAULT '', finished_at VARCHAR(40));
CREATE TABLE IF NOT EXISTS sophos_settings (
  id {PK}, enabled INTEGER NOT NULL DEFAULT 0, token VARCHAR(64) NOT NULL DEFAULT '',
  window_minutes INTEGER NOT NULL DEFAULT 60, updated_at TEXT NOT NULL DEFAULT '',
  updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS sophos_events (
  id {PK}, event_key VARCHAR(64) UNIQUE NOT NULL, ts VARCHAR(40) NOT NULL,
  host VARCHAR(120) NOT NULL DEFAULT '', account VARCHAR(120) NOT NULL DEFAULT '',
  threat VARCHAR(200) NOT NULL DEFAULT '', action VARCHAR(40) NOT NULL DEFAULT '',
  path VARCHAR(400) NOT NULL DEFAULT '', severity VARCHAR(20) NOT NULL DEFAULT '',
  received_at VARCHAR(40) NOT NULL);
CREATE TABLE IF NOT EXISTS attendance_settings (
  id {PK}, enabled INTEGER NOT NULL DEFAULT 0, folder TEXT NOT NULL DEFAULT '',
  pattern VARCHAR(200) NOT NULL DEFAULT '*.csv,*.txt', keep_days INTEGER NOT NULL DEFAULT 90,
  last_import_at VARCHAR(40) NOT NULL DEFAULT '', last_result VARCHAR(300) NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS attendance_files (
  id {PK}, mark VARCHAR(300) UNIQUE NOT NULL, file_name VARCHAR(300) NOT NULL,
  imported_at VARCHAR(40) NOT NULL, punches INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS attendance_punches (
  id {PK}, event_key VARCHAR(64) UNIQUE NOT NULL, clock_id VARCHAR(64) NOT NULL,
  account VARCHAR(160) NOT NULL DEFAULT '', punched_at VARCHAR(40) NOT NULL,
  direction VARCHAR(8) NOT NULL DEFAULT '', source_file VARCHAR(300) NOT NULL DEFAULT '',
  imported_at VARCHAR(40) NOT NULL);
CREATE TABLE IF NOT EXISTS attendance_map (
  clock_id VARCHAR(64) PRIMARY KEY, account VARCHAR(160) NOT NULL,
  updated_at VARCHAR(40) NOT NULL, updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS snoop_settings (
  id {PK}, enabled INTEGER NOT NULL DEFAULT 1, window_minutes INTEGER NOT NULL DEFAULT 60,
  threshold_files INTEGER NOT NULL DEFAULT 20, cooldown_minutes INTEGER NOT NULL DEFAULT 240,
  lookback_days INTEGER NOT NULL DEFAULT 30,
  allow_accounts TEXT NOT NULL DEFAULT '', allow_folders TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS snoop_state (
  id {PK}, account VARCHAR(160) NOT NULL, folder VARCHAR(120) NOT NULL,
  alerted_at VARCHAR(40) NOT NULL, files INTEGER NOT NULL DEFAULT 0,
  detail VARCHAR(300) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS ad_watch_settings (
  id {PK}, enabled INTEGER NOT NULL DEFAULT 1, check_seconds INTEGER NOT NULL DEFAULT 120,
  repeat_minutes INTEGER NOT NULL DEFAULT 60,
  updated_at TEXT NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS ad_watch_state (
  id {PK}, state VARCHAR(12) NOT NULL DEFAULT 'unknown', since VARCHAR(40) NOT NULL DEFAULT '',
  last_ok_at VARCHAR(40) NOT NULL DEFAULT '', last_check_at VARCHAR(40) NOT NULL DEFAULT '',
  last_alert_at VARCHAR(40) NOT NULL DEFAULT '', error VARCHAR(300) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS digest_settings (
  id {PK}, enabled INTEGER NOT NULL DEFAULT 1, hour INTEGER NOT NULL DEFAULT 7,
  timezone VARCHAR(64) NOT NULL DEFAULT 'Africa/Cairo', language VARCHAR(8) NOT NULL DEFAULT 'en',
  last_sent_date VARCHAR(10) NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS ad_alert_settings (
  id {PK}, enabled INTEGER NOT NULL DEFAULT 0, watch TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL DEFAULT '', updated_by VARCHAR(64) NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS ad_events (
  id {PK}, event_key VARCHAR(64) UNIQUE NOT NULL, ts VARCHAR(40) NOT NULL,
  event_id INTEGER NOT NULL, host VARCHAR(63) NOT NULL DEFAULT '',
  actor VARCHAR(120) NOT NULL DEFAULT '', target VARCHAR(160) NOT NULL DEFAULT '',
  detail VARCHAR(400) NOT NULL DEFAULT '', received_at VARCHAR(40) NOT NULL,
  alerted INTEGER NOT NULL DEFAULT 0);
