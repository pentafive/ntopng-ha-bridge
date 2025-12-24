# ntopng HA Bridge

A Python bridge that connects [ntopng](https://www.ntop.org/products/traffic-analysis/ntopng/) network monitoring to Home Assistant via MQTT Auto Discovery.

## Features

- Real-time network throughput monitoring
- Active hosts and flows tracking
- Alert count monitoring
- Packet drop tracking
- MQTT Auto Discovery for seamless Home Assistant integration
- Docker deployment ready
- Works with ntopng Community Edition (no paid license required)

## Sensors

| Sensor | Description | Unit |
|--------|-------------|------|
| Network Throughput | Current network throughput | bit/s |
| Total Bytes | Total bytes transferred | bytes |
| Total Packets | Total packets processed | packets |
| Packet Drops | Dropped packets | packets |
| Active Hosts | Number of active hosts | hosts |
| Local Hosts | Number of local hosts | hosts |
| Active Flows | Number of active flows | flows |
| Active Alerts | Number of engaged alerts | alerts |
| Bridge Uptime | Bridge script uptime | seconds |

## Requirements

- ntopng (Community Edition or higher)
- Home Assistant with MQTT integration
- MQTT broker (e.g., Mosquitto)
- Python 3.9+ or Docker

## Installation

### Option 1: Docker (Recommended)

1. Clone the repository:
```bash
git clone https://github.com/pentafive/ntopng-ha-bridge.git
cd ntopng-ha-bridge
```

2. Copy and configure environment:
```bash
cp .env.example .env
# Edit .env with your settings
```

3. Build and run:
```bash
docker-compose up -d
```

### Option 2: Python Virtual Environment

1. Clone and setup:
```bash
git clone https://github.com/pentafive/ntopng-ha-bridge.git
cd ntopng-ha-bridge
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

2. Configure environment variables:
```bash
export NTOPNG_URL="https://your-ntopng:3000"
export NTOPNG_TOKEN="your_api_token"
export HA_MQTT_BROKER="homeassistant.local"
export HA_MQTT_PASS="your_mqtt_password"
```

3. Run:
```bash
python3 ntopng-ha-bridge.py
```

## Configuration

### Getting an ntopng API Token

1. Log into ntopng web interface
2. Go to Settings -> Users
3. Edit your user or create a new one
4. Copy the API Token

### Environment Variables

| Variable | Description | Default |
|----------|-------------|---------|
| `NTOPNG_URL` | ntopng server URL | `https://localhost:3000` |
| `NTOPNG_TOKEN` | API authentication token | (required) |
| `NTOPNG_IFID` | Interface ID to monitor | `0` |
| `NTOPNG_VERIFY_SSL` | Verify SSL certificate | `false` |
| `HA_MQTT_BROKER` | MQTT broker hostname | `homeassistant.local` |
| `HA_MQTT_PORT` | MQTT broker port | `1883` |
| `HA_MQTT_USER` | MQTT username | `ntopng-ha-bridge` |
| `HA_MQTT_PASS` | MQTT password | (required) |
| `POLL_INTERVAL_SECONDS` | Polling interval | `60` |
| `DEBUG_MODE` | Enable debug logging | `false` |

### Finding the Interface ID

1. Open ntopng web interface
2. Look at the URL when viewing an interface
3. The `ifid` parameter is your interface ID (e.g., `ifid=0`)

## Home Assistant Setup

### MQTT Integration

Ensure you have the MQTT integration configured in Home Assistant:

1. Go to Settings -> Devices & Services
2. Add the MQTT integration if not already configured
3. Create a dedicated MQTT user for the bridge

### Example Dashboard Card

```yaml
type: entities
title: Network Monitor
entities:
  - entity: sensor.ntopng_wan_monitor_throughput
    name: Network Throughput
  - entity: sensor.ntopng_wan_monitor_active_hosts
    name: Active Hosts
  - entity: sensor.ntopng_wan_monitor_active_flows
    name: Active Flows
  - entity: sensor.ntopng_wan_monitor_engaged_alerts
    name: Active Alerts
  - entity: sensor.ntopng_wan_monitor_drops
    name: Packet Drops
```

## Test Mode

Run a quick test without starting the monitoring loop:

```bash
# With environment variables set
TEST_MODE=true python3 ntopng-ha-bridge.py

# Or with Docker
docker run --rm -e NTOPNG_URL=... -e NTOPNG_TOKEN=... -e TEST_MODE=true ntopng-ha-bridge
```

## Troubleshooting

### API Connection Issues

1. Verify ntopng is accessible: `curl -k https://your-ntopng:3000`
2. Test API token: `curl -k -H "Authorization: Token YOUR_TOKEN" https://your-ntopng:3000/lua/rest/v2/get/ntopng/info.lua`
3. Check interface ID is correct

### MQTT Connection Issues

1. Verify MQTT broker is running
2. Test with `mosquitto_pub` / `mosquitto_sub`
3. Check Home Assistant MQTT integration logs

### No Sensors in Home Assistant

1. Check MQTT broker receives messages (use MQTT Explorer)
2. Verify discovery prefix matches HA configuration
3. Look for errors in Home Assistant logs

## License

Apache License 2.0 - See [LICENSE](LICENSE) for details.

## Contributing

Contributions welcome! Please open an issue or pull request.

## Related Projects

- [8311-ha-bridge](https://github.com/pentafive/8311-ha-bridge) - Similar bridge for WAS-110 XGS-PON monitoring
- [ntopng](https://github.com/ntop/ntopng) - The network monitoring tool this bridge integrates with
