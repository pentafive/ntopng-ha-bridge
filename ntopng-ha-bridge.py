#!/usr/bin/env python3
"""
ntopng HA Bridge - ntopng Network Monitor to Home Assistant MQTT Bridge
Version: 1.0.0
Author: Jonathan Down (Penta Five)

Polls ntopng REST API for network statistics and publishes to Home Assistant
via MQTT Auto Discovery.
"""

import json
import os
import re
import sys
import threading
import time
from datetime import UTC, datetime

import paho.mqtt.client as mqtt
import requests
from urllib3.exceptions import InsecureRequestWarning

# Suppress SSL warnings for self-signed certs
requests.packages.urllib3.disable_warnings(category=InsecureRequestWarning)

# ==============================================================================
# --- Configuration (via environment variables) ---
# ==============================================================================
print("--- Loading Configuration ---")

# --- ntopng Server Settings ---
NTOPNG_URL = os.environ.get("NTOPNG_URL", "https://localhost:3000")
NTOPNG_USERNAME = os.environ.get("NTOPNG_USERNAME", "admin")
NTOPNG_PASSWORD = os.environ.get("NTOPNG_PASSWORD", "")
NTOPNG_IFID = os.environ.get("NTOPNG_IFID", "0")
NTOPNG_VERIFY_SSL = os.environ.get("NTOPNG_VERIFY_SSL", "false").lower() == "true"

# --- Home Assistant MQTT Broker Configuration ---
HA_MQTT_BROKER = os.environ.get("HA_MQTT_BROKER", "homeassistant.local")
HA_MQTT_PORT = int(os.environ.get("HA_MQTT_PORT", "1883"))
HA_MQTT_USER = os.environ.get("HA_MQTT_USER", "ntopng-ha-bridge")
HA_MQTT_PASS = os.environ.get("HA_MQTT_PASS", None)

# --- Script Operation Settings ---
POLL_INTERVAL_SECONDS = int(os.environ.get("POLL_INTERVAL_SECONDS", "60"))
HA_DISCOVERY_PREFIX = os.environ.get("HA_DISCOVERY_PREFIX", "homeassistant")
HA_ENTITY_BASE = os.environ.get("HA_ENTITY_BASE", "ntopng")
DEBUG_MODE = os.environ.get("DEBUG_MODE", "false").lower() == "true"
TEST_MODE = os.environ.get("TEST_MODE", "false").lower() == "true"
VERSION = "1.0.0"

# ==============================================================================
# --- Global Variables ---
# ==============================================================================

ha_mqtt_client = None
device_id = "ntopng_wan_monitor"
interface_name = "unknown"
stop_event = threading.Event()

# Statistics tracking
stats = {
    'start_time': time.time(),
    'total_updates': 0,
    'total_errors': 0,
    'consecutive_errors': 0,
    'last_error': None,
    'last_error_time': None,
    'update_durations': [],
    'last_bytes': 0,
    'last_bytes_time': 0,
}

# ==============================================================================
# --- Helper Functions ---
# ==============================================================================

def debug_log(message):
    """Print debug messages if DEBUG_MODE is enabled"""
    if DEBUG_MODE:
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        print(f"[DEBUG {timestamp}] {message}")

def sanitize_for_mqtt(text):
    """Sanitize strings for MQTT topic/entity ID compatibility"""
    if text is None:
        return "unknown"
    sanitized = str(text).replace(".", "_").replace("/", "_")
    sanitized = sanitized.replace("#", "").replace("+", "")
    sanitized = re.sub(r'[^a-zA-Z0-9_-]', '_', sanitized)
    return sanitized.lower()

def get_iso_timestamp():
    """Get current timestamp in ISO 8601 format"""
    return datetime.now(UTC).isoformat()

def format_bytes(bytes_val):
    """Format bytes to human-readable string"""
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if abs(bytes_val) < 1024.0:
            return f"{bytes_val:.2f} {unit}"
        bytes_val /= 1024.0
    return f"{bytes_val:.2f} PB"

def format_bps(bps):
    """Format bits per second to human-readable string"""
    for unit in ['bps', 'Kbps', 'Mbps', 'Gbps']:
        if abs(bps) < 1000.0:
            return f"{bps:.2f} {unit}"
        bps /= 1000.0
    return f"{bps:.2f} Tbps"

# ==============================================================================
# --- ntopng API Functions ---
# ==============================================================================

def ntopng_get(endpoint):
    """
    Make a GET request to ntopng REST API.

    Uses HTTP Basic Authentication.
    Handles self-signed certificates based on NTOPNG_VERIFY_SSL setting.
    """
    url = f"{NTOPNG_URL}{endpoint}"

    try:
        debug_log(f"API request: {url}")
        response = requests.get(
            url,
            auth=(NTOPNG_USERNAME, NTOPNG_PASSWORD),
            verify=NTOPNG_VERIFY_SSL,
            timeout=30
        )

        if response.status_code != 200:
            print(f"API error: HTTP {response.status_code}")
            return None

        data = response.json()

        # Check ntopng return code
        rc = data.get('rc', -1)
        if rc != 0:
            rc_str = data.get('rc_str', 'Unknown error')
            print(f"API error: rc={rc}: {rc_str}")
            return None

        return data.get('rsp', {})

    except requests.exceptions.Timeout:
        print(f"API timeout: {url}")
        return None
    except requests.exceptions.ConnectionError as e:
        print(f"API connection error: {e}")
        return None
    except json.JSONDecodeError as e:
        print(f"API JSON decode error: {e}")
        return None
    except Exception as e:
        print(f"API error: {e}")
        return None

def get_interface_data():
    """Get interface statistics from ntopng"""
    return ntopng_get(f"/lua/rest/v2/get/interface/data.lua?ifid={NTOPNG_IFID}")

def get_ntopng_info():
    """Get ntopng system information"""
    return ntopng_get("/lua/rest/v2/get/ntopng/info.lua")

# ==============================================================================
# --- MQTT Connection ---
# ==============================================================================

def on_connect_ha(client, userdata, flags, rc, properties=None):
    """Callback when connected to Home Assistant MQTT broker"""
    if rc == 0:
        print("Connected to Home Assistant MQTT broker")
    else:
        print(f"Failed to connect to MQTT broker, return code {rc}")

def on_disconnect_ha(client, userdata, flags, rc, properties=None):
    """Callback when disconnected from HA MQTT broker"""
    if rc != 0:
        print(f"Unexpected MQTT disconnect, return code {rc}")

def connect_mqtt():
    """Connect to Home Assistant MQTT broker"""
    global ha_mqtt_client

    print(f"Connecting to MQTT broker at {HA_MQTT_BROKER}:{HA_MQTT_PORT}...")

    ha_mqtt_client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id="ntopng-ha-bridge"
    )

    ha_mqtt_client.on_connect = on_connect_ha
    ha_mqtt_client.on_disconnect = on_disconnect_ha

    if HA_MQTT_USER and HA_MQTT_PASS:
        ha_mqtt_client.username_pw_set(HA_MQTT_USER, HA_MQTT_PASS)

    try:
        ha_mqtt_client.connect(HA_MQTT_BROKER, HA_MQTT_PORT, 60)
        ha_mqtt_client.loop_start()

        # Wait for connection to be established
        timeout = 10
        start_time = time.time()
        while not ha_mqtt_client.is_connected() and (time.time() - start_time) < timeout:
            time.sleep(0.1)

        if not ha_mqtt_client.is_connected():
            print("MQTT connection timeout")
            return False

        return True
    except Exception as e:
        print(f"MQTT connection failed: {e}")
        return False

def publish_mqtt(topic, payload, retain=False, qos=0):
    """Publish message to MQTT broker"""
    global ha_mqtt_client

    if ha_mqtt_client is None:
        return False

    try:
        if isinstance(payload, dict):
            payload = json.dumps(payload)

        result = ha_mqtt_client.publish(topic, payload, qos=qos, retain=retain)

        if result.rc == mqtt.MQTT_ERR_SUCCESS:
            debug_log(f"Published to {topic}: {len(str(payload))} bytes")
            return True
        else:
            print(f"MQTT publish failed to {topic}, rc={result.rc}")
            return False

    except Exception as e:
        print(f"MQTT publish exception: {e}")
        return False

# ==============================================================================
# --- Home Assistant Discovery ---
# ==============================================================================

def get_device_config():
    """Generate device configuration for MQTT discovery"""
    global interface_name

    return {
        "identifiers": [device_id],
        "name": f"ntopng ({interface_name})",
        "manufacturer": "ntop",
        "model": "ntopng Network Monitor",
        "sw_version": VERSION,
        "via_device": "ntopng-ha-bridge",
        "configuration_url": NTOPNG_URL
    }

def publish_sensor_discovery(sensor_id, sensor_name, unit=None, device_class=None,
                             icon=None, state_class=None, entity_category=None):
    """Publish MQTT discovery config for a sensor"""
    unique_id = f"{device_id}_{sensor_id}"

    config = {
        "name": sensor_name,
        "unique_id": unique_id,
        "state_topic": f"{HA_ENTITY_BASE}/sensor/{device_id}/{sensor_id}/state",
        "json_attributes_topic": f"{HA_ENTITY_BASE}/sensor/{device_id}/{sensor_id}/attributes",
        "device": get_device_config()
    }

    if unit:
        config["unit_of_measurement"] = unit
    if device_class:
        config["device_class"] = device_class
    if icon:
        config["icon"] = icon
    if state_class:
        config["state_class"] = state_class
    if entity_category:
        config["entity_category"] = entity_category

    discovery_topic = f"{HA_DISCOVERY_PREFIX}/sensor/{device_id}/{sensor_id}/config"
    publish_mqtt(discovery_topic, config, retain=True, qos=1)
    time.sleep(0.05)

# ==============================================================================
# --- Sensor Publishing ---
# ==============================================================================

def publish_sensor_state(sensor_id, value, attributes=None):
    """Publish sensor state and attributes"""
    state_topic = f"{HA_ENTITY_BASE}/sensor/{device_id}/{sensor_id}/state"
    publish_mqtt(state_topic, str(value), qos=1)

    if attributes:
        attr_topic = f"{HA_ENTITY_BASE}/sensor/{device_id}/{sensor_id}/attributes"
        publish_mqtt(attr_topic, attributes, qos=1)

# ==============================================================================
# --- Data Collection ---
# ==============================================================================

def collect_metrics():
    """Collect all metrics from ntopng"""
    global interface_name, stats

    start_time = time.time()

    data = get_interface_data()
    if not data:
        stats['total_errors'] += 1
        stats['consecutive_errors'] += 1
        stats['last_error'] = "Failed to fetch interface data"
        stats['last_error_time'] = get_iso_timestamp()
        return None

    # Update interface name if available
    if 'ifname' in data:
        interface_name = data['ifname']

    # Calculate upload/download rates
    current_bytes = data.get('bytes', 0)
    current_time = time.time()

    # Calculate bytes per second since last poll
    bytes_rate = 0
    if stats['last_bytes_time'] > 0:
        time_diff = current_time - stats['last_bytes_time']
        if time_diff > 0:
            bytes_diff = current_bytes - stats['last_bytes']
            bytes_rate = max(0, bytes_diff / time_diff)  # bytes per second

    stats['last_bytes'] = current_bytes
    stats['last_bytes_time'] = current_time

    metrics = {
        # ntopng calls it bps, but these are bytes per second
        'throughput_bps': data.get('throughput_bps', 0) * 8,
        'throughput_pps': data.get('throughput_pps', 0),
        'bytes_total': current_bytes,
        'bytes_rate': bytes_rate * 8,  # Convert to bits per second
        'packets': data.get('packets', 0),
        'drops': data.get('drops', 0),
        'num_hosts': data.get('num_hosts', 0),
        'num_local_hosts': data.get('num_local_hosts', 0),
        'num_flows': data.get('num_flows', 0),
        'engaged_alerts': data.get('engaged_alerts', 0),
        'speed': data.get('speed', 0),
        'uptime': data.get('uptime', 'unknown'),
    }

    # Get system stats if available
    sys_stats = data.get('system_host_stats', {})
    if sys_stats:
        metrics['cpu_load'] = sys_stats.get('cpu_load', 0)
        metrics['mem_used_kb'] = sys_stats.get('mem_used', 0)

    duration = (time.time() - start_time) * 1000
    stats['update_durations'].append(duration)
    if len(stats['update_durations']) > 100:
        stats['update_durations'].pop(0)

    debug_log(f"Metrics collected in {duration:.0f}ms")
    return metrics

# ==============================================================================
# --- Main Monitoring Loop ---
# ==============================================================================

def publish_all_discovery():
    """Publish discovery configs for all sensors"""
    print("\nPublishing MQTT Auto Discovery configs...")

    # Network Traffic Sensors
    publish_sensor_discovery("throughput", "Network Throughput", "bit/s",
                           "data_rate", "mdi:speedometer", "measurement")
    publish_sensor_discovery("bytes_total", "Total Bytes", "B",
                           "data_size", "mdi:counter", "total_increasing")
    publish_sensor_discovery("packets", "Total Packets", "packets",
                           None, "mdi:package-variant-closed", "total_increasing")
    publish_sensor_discovery("drops", "Packet Drops", "packets",
                           None, "mdi:package-variant-remove", "total_increasing")

    # Host and Flow Sensors
    publish_sensor_discovery("active_hosts", "Active Hosts", "hosts",
                           None, "mdi:devices", "measurement")
    publish_sensor_discovery("local_hosts", "Local Hosts", "hosts",
                           None, "mdi:home-account", "measurement")
    publish_sensor_discovery("active_flows", "Active Flows", "flows",
                           None, "mdi:swap-horizontal", "measurement")

    # Alert Sensor
    publish_sensor_discovery("engaged_alerts", "Active Alerts", "alerts",
                           None, "mdi:alert-circle", "measurement")

    # Bridge Status Sensor
    publish_sensor_discovery("bridge_uptime", "Bridge Uptime", "s",
                           "duration", "mdi:timer-outline", "total_increasing",
                           entity_category="diagnostic")

    print("Discovery configs published\n")

def monitor_ntopng():
    """Main monitoring loop"""
    global stats

    print("\n=== Starting ntopng Monitoring ===\n")
    print(f"  ntopng URL: {NTOPNG_URL}")
    print(f"  Interface ID: {NTOPNG_IFID}")
    print(f"  Poll Interval: {POLL_INTERVAL_SECONDS}s")
    print(f"  Debug Mode: {DEBUG_MODE}")
    print()

    # Test API connection first
    print("Testing ntopng API connection...")
    info = get_ntopng_info()
    if info:
        print(f"  ntopng version: {info.get('version', 'unknown')}")
        print(f"  Edition: {info.get('pro.release', 'Community')}")
        print("API connection successful\n")
    else:
        print("Warning: Could not fetch ntopng info, continuing anyway...\n")

    # Publish all discovery configs
    publish_all_discovery()

    print("Entering monitoring loop (Ctrl+C to stop)...\n")

    # Main monitoring loop
    while not stop_event.is_set():
        try:
            timestamp = get_iso_timestamp()

            # Collect metrics
            metrics = collect_metrics()

            if metrics:
                # Publish throughput
                publish_sensor_state("throughput", round(metrics['throughput_bps'], 2), {
                    "last_update": timestamp,
                    "formatted": format_bps(metrics['throughput_bps']),
                    "packets_per_second": metrics.get('throughput_pps', 0)
                })

                # Publish bytes total
                publish_sensor_state("bytes_total", metrics['bytes_total'], {
                    "last_update": timestamp,
                    "formatted": format_bytes(metrics['bytes_total'])
                })

                # Publish packets
                publish_sensor_state("packets", metrics['packets'], {
                    "last_update": timestamp
                })

                # Publish drops
                publish_sensor_state("drops", metrics['drops'], {
                    "last_update": timestamp,
                    "drop_rate": f"{metrics['drops'] / max(metrics['packets'], 1) * 100:.4f}%"
                })

                # Publish host counts
                publish_sensor_state("active_hosts", metrics['num_hosts'], {
                    "last_update": timestamp
                })

                publish_sensor_state("local_hosts", metrics['num_local_hosts'], {
                    "last_update": timestamp
                })

                # Publish flow count
                publish_sensor_state("active_flows", metrics['num_flows'], {
                    "last_update": timestamp
                })

                # Publish alert count
                publish_sensor_state("engaged_alerts", metrics['engaged_alerts'], {
                    "last_update": timestamp
                })

                # Update statistics
                stats['total_updates'] += 1
                stats['consecutive_errors'] = 0

                # Publish bridge statistics
                uptime = int(time.time() - stats['start_time'])
                avg_duration = sum(stats['update_durations']) / len(stats['update_durations']) if stats['update_durations'] else 0
                error_rate = (stats['total_errors'] / stats['total_updates'] * 100) if stats['total_updates'] > 0 else 0

                publish_sensor_state("bridge_uptime", uptime, {
                    "total_updates": stats['total_updates'],
                    "total_errors": stats['total_errors'],
                    "consecutive_errors": stats['consecutive_errors'],
                    "error_rate_percent": round(error_rate, 2),
                    "last_update": timestamp,
                    "last_error": stats['last_error'],
                    "last_error_time": stats['last_error_time'],
                    "average_update_duration_ms": round(avg_duration, 0),
                    "version": VERSION,
                    "ntopng_interface": interface_name
                })

                throughput_fmt = format_bps(metrics['throughput_bps'])
                print(f"Update #{stats['total_updates']}: {throughput_fmt}, "
                      f"Hosts={metrics['num_hosts']}, Flows={metrics['num_flows']}, "
                      f"Alerts={metrics['engaged_alerts']}")

            else:
                print("Failed to collect metrics")

                # Retry after consecutive failures
                if stats['consecutive_errors'] >= 3:
                    print("Multiple consecutive errors, will retry next cycle")

            # Wait for next poll interval
            stop_event.wait(POLL_INTERVAL_SECONDS)

        except KeyboardInterrupt:
            print("\nReceived keyboard interrupt, shutting down...")
            break
        except Exception as e:
            print(f"Error in monitoring loop: {e}")
            stats['total_errors'] += 1
            stats['consecutive_errors'] += 1
            stats['last_error'] = f"Loop error: {str(e)}"
            stats['last_error_time'] = get_iso_timestamp()
            stop_event.wait(POLL_INTERVAL_SECONDS)

# ==============================================================================
# --- Test Mode ---
# ==============================================================================

def run_test_mode():
    """Connect, fetch metrics once, print to console, and exit."""
    print("\n" + "="*70)
    print("  RUNNING IN TEST MODE")
    print("="*70 + "\n")

    # 1. Test ntopng API
    print("--- 1. Testing ntopng API Connection ---")
    info = get_ntopng_info()
    if info:
        print("ntopng API Connection: SUCCESS")
        print(f"  Version: {info.get('version', 'unknown')}")
        print(f"  Edition: {info.get('pro.release', 'Community')}")
    else:
        print("ntopng API Connection: FAILED")
        print("  Check NTOPNG_URL, NTOPNG_USERNAME and NTOPNG_PASSWORD environment variables")
    print("-" * 35)

    # 2. Test MQTT
    print("\n--- 2. Testing MQTT Connection ---")
    if connect_mqtt():
        print("MQTT Broker Connection: SUCCESS")
        time.sleep(2)
        ha_mqtt_client.disconnect()
        ha_mqtt_client.loop_stop()
    else:
        print("MQTT Broker Connection: FAILED")
    print("-" * 35)

    # 3. Fetch metrics
    print("\n--- 3. Fetching Interface Data ---")
    data = get_interface_data()
    if data:
        print("Interface Data: SUCCESS")
        print(json.dumps(data, indent=2, default=str))
    else:
        print("Interface Data: FAILED")
    print("-" * 35)

    print("\nTest mode finished.")

# ==============================================================================
# --- Main ---
# ==============================================================================

def main():
    """Main entry point"""
    print("\n" + "="*70)
    print(f"  ntopng HA Bridge v{VERSION} - ntopng to Home Assistant")
    print("  Network monitoring via MQTT Auto Discovery")
    print("="*70 + "\n")

    if TEST_MODE:
        run_test_mode()
        sys.exit(0)

    # Validate configuration
    if not NTOPNG_PASSWORD:
        print("ERROR: NTOPNG_PASSWORD environment variable is required")
        sys.exit(1)

    # Connect to MQTT broker
    if not connect_mqtt():
        print("Failed to connect to MQTT broker, exiting")
        sys.exit(1)

    # Wait for MQTT connection to stabilize
    time.sleep(2)

    try:
        # Start monitoring
        monitor_ntopng()
    except KeyboardInterrupt:
        print("\nKeyboard interrupt received")
    finally:
        # Cleanup
        print("\nShutting down...")
        stop_event.set()

        if ha_mqtt_client:
            ha_mqtt_client.loop_stop()
            ha_mqtt_client.disconnect()

        print("Shutdown complete")

if __name__ == "__main__":
    main()
