# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.0.1] - 2026-12-20

### Fixed
- **Configure dialog crash** - Opening the integration's options failed with `AttributeError: property 'config_entry' of 'NtopngOptionsFlow' object has no setter` on Home Assistant 2025.12 and newer, so the scan interval could not be changed. Home Assistant provides the config entry itself; the handler no longer assigns it.
- **Reconfigure reloaded twice** - Saving new connection settings reloaded the integration once through its update listener and again directly. It now reloads exactly once, including when nothing changed or when setup had never finished.

### Added
- **Marketplace metadata** - `categories` and `connectivity` in the manifest.
- **Tests** - First test suite (options dialog, reconfiguration), run in CI on pushes and pull requests to `master`.

### Changed
- Minimum Home Assistant version is now **2024.12** (`hacs.json`).
- README install steps describe the Home Assistant Marketplace (HACS on Home Assistant older than 2026.11).
- CI: weekly and manual runs of the validation workflows; current action versions.

---

## [2.0.0] - 2026-01-26

### Added

#### HACS Integration
- **Native Home Assistant custom component** with ConfigFlow UI
- **DataUpdateCoordinator** for proper async data fetching
- **Automatic interface detection** during setup
- **Options flow** for scan interval adjustment

#### Traffic Sensors (10 total)
- `throughput` - Combined network throughput (bit/s)
- `throughput_upload` - Upload speed (bit/s) **NEW**
- `throughput_download` - Download speed (bit/s) **NEW**
- `bytes_total` - Total bytes transferred
- `bytes_upload` - Total bytes uploaded **NEW**
- `bytes_download` - Total bytes downloaded **NEW**
- `local2remote` - LAN → WAN traffic **NEW**
- `remote2local` - WAN → LAN traffic **NEW**
- `packets_total` - Total packets processed
- `drops` - Packet drops

#### Network Sensors (3 total)
- `active_hosts` - Number of active hosts
- `local_hosts` - Number of local hosts
- `active_flows` - Number of active flows

#### Alert Sensors (4 total)
- `engaged_alerts` - Total engaged alerts (with severity breakdown)
- `engaged_alerts_error` - Critical alerts **NEW**
- `engaged_alerts_warning` - Warning alerts **NEW**
- `alerted_flows` - Flows triggering alerts **NEW**

#### Anomaly Detection Sensors (2 total) **NEW**
- `remote_hosts_anomalies` - Remote host anomalies detected
- `local_hosts_anomalies` - Local host anomalies detected

#### TCP Health Sensors (3 total) **NEW**
- `tcp_retransmissions` - TCP retransmission count
- `tcp_lost` - TCP lost packet count
- `tcp_out_of_order` - TCP out-of-order packet count

#### System Sensors (6 total)
- `cpu_load` - Host CPU load (%)
- `memory_used` - Memory used (MB)
- `memory_total` - Total memory (MB) **NEW**
- `memory_ntopng` - ntopng process memory (MB) **NEW**
- `uptime` - Human-readable uptime
- `uptime_seconds` - Numeric uptime for templates **NEW**

#### Flow Aggregate Sensors (5 total) **NEW**
- `top_protocol` - Most common L7 protocol by flow count
- `top_protocol_by_bytes` - L7 protocol with most traffic
- `unique_countries` - Number of unique countries in flows
- `udp_flows` - Count of UDP flows
- `tcp_flows` - Count of TCP flows

#### Host Aggregate Sensors (2 total) **NEW**
- `blacklisted_hosts` - Count of blacklisted hosts
- `total_risk_score` - Aggregate risk score of all hosts

#### Health/Diagnostic Sensors (4 total)
- `api_status` - API health status
- `api_latency` - API response latency (ms)
- `total_polls` - Total polling count
- `connection_status` - Connection status with version info

#### Binary Sensors (3 total)
- `api_healthy` - API connectivity status
- `has_alerts` - Problem indicator for alerts
- `has_blacklisted_hosts` - Security indicator **NEW**

#### CI/CD
- GitHub Actions workflows for HACS validation
- Hassfest validation
- Ruff linting

#### Documentation
- Comprehensive README with dual deployment instructions
- Full translation support (strings.json)

### Changed
- Restructured as dual-deployment project (HACS + Docker/MQTT)
- Updated .gitignore to exclude local-only files
- Modernized project structure following pskr-ha-bridge patterns

### Summary
- **39 sensors** (up from 12)
- **3 binary sensors** (up from 2)
- **3 API calls** per update cycle (interface data, active flows, active hosts)

---

## [1.0.0] - 2025-12-23

### Added
- Initial release
- Docker/MQTT bridge architecture
- Core sensors:
  - Network Throughput (bit/s)
  - Total Bytes
  - Total Packets
  - Packet Drops
  - Active Hosts
  - Local Hosts
  - Active Flows
  - Engaged Alerts
  - Bridge Uptime
- MQTT Auto Discovery for Home Assistant
- Environment variable configuration
- Test mode for connectivity verification
- Docker Compose deployment
