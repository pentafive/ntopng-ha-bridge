# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.1.0] - 2026-12-31

### Added
- **Clear message for a refused login** - A wrong token or password is now reported as such, instead of "Failed to connect".
- **Blacklisted Servers Contacted** - How many blacklisted servers exchanged data with your network in the last hour, with their addresses as an attribute, from up to 100 ntopng alerts. Scans from the internet do not count, so it suits a notification.

### Changed
- **Flow sensors count all flows** - Top Protocol, Top Protocol by Traffic, UDP Flows and TCP Flows were made from a short list of flows, often 100 or fewer, whose length depended on a setting in the ntopng web interface. They now use ntopng's own totals, which also puts less load on ntopng.
- **Host sensors look at up to 1,000 hosts** - Blacklisted Hosts, Total Risk Score and Unique Countries used the same short list. On a network with more active hosts, those with the highest risk score are used. Unique Countries now counts the countries of the active hosts instead of the listed flows.
- Expect a jump in these sensors after the update. The integration now needs ntopng 6.2 or newer for the host sensors.
- **Passwords and tokens are hidden** - The setup dialogs show dots instead of the text you type.
- **Reconfigure** - Shows the current settings. Leave the token or password empty to keep it.
- A URL that contains a username and password is no longer accepted in the dialogs, because the URL is shown on the device page and written to the log.

### Fixed
- **Speeds were 8 times too low** - Network Throughput, Upload Speed and Download Speed showed ntopng's bytes per second as bits per second. The Docker script did the same. The new values are 8 times higher; recorded history is not changed, and limits in your automations need to be raised.
- **CPU Load was not a percentage** - It showed the load average with a % sign. It now shows how busy the processors are; the load average is an attribute.
- **One bad answer no longer makes everything unavailable** - If ntopng answers a request for flows or hosts in an unexpected way, only the sensors made from it are unknown.
- A request that keeps failing is logged once, not on every poll. API Latency always measures the same request.
- **False zeros** - When ntopng did not answer a request for flows or hosts, the sensors made from it showed 0, and Has Blacklisted Hosts showed "off", as if all was well. They now show as unknown.
- **Reconfigure with a new URL made a second set of entities** - The existing entities now stay, with their history. Setting up the same interface twice after such a change is refused.
- After an error, the setup dialog keeps what you typed, except the token or password.
- Reconfigure no longer renames an entry you gave your own name.

### Removed
- The `ntopng_version` and `ntopng_edition` attributes of Connection Status, and the version on the device page. They always said "detected" and "Community", whatever ntopng you run.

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
