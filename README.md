![pytest workflow](https://github.com/dgomes/dali2mqtt/actions/workflows/pytest.yml/badge.svg)

# dali2mqtt
DALI <-> MQTT bridge

## About

This daemon is inspired in [zigbee2mqtt](https://github.com/Koenkk/zigbee2mqtt) and provides the means to integrate a DALI light controller into your Home Assistant setup.

Previously I developed a Home Assistant custom component (https://github.com/dgomes/home-assistant-custom-components/tree/master/light) but I've since decided to run Home Assistant in another device, away from the physical DALI Bus.

## Supported Devices

This daemon relies in [python-dali](https://github.com/sde1000/python-dali) so all devices supported by this library should also be supported by dali2mqtt.

### BeagleBone PRU driver (`dalibb`)

The optional [dalibb](https://github.com/jp99567/dalibb) backend uses a Linux
`AF_UNIX/SOCK_SEQPACKET` socket served by the BeagleBone control process, which
owns the PRU via RPMsg. It does not open a USB device, RPMsg endpoint, or GPIO
directly. The bridge discovers already-addressed control gear and publishes
Home Assistant MQTT light discovery, switching and brightness topics.

On the BeagleBone (Linux, Python 3.9 or newer):

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements-dalibb.txt
```

This separate requirements file pins the hardware-tested dalibb revision and
the existing MQTT/configuration dependencies, without installing USB/HID
drivers. Git must be available to install dalibb. If your ARM distribution
lacks a wheel for a dependency, install the corresponding build prerequisites.
For other DALI backends, keep using `requirements.txt`.

Start the control process first, then configure `config.yaml`, for example:

```yaml
dali_driver: dalibb
dali_socket: /run/dali.sock
mqtt_server: 192.168.1.10  # replace with your MQTT broker's address
mqtt_port: 1883
mqtt_base_topic: dali2mqtt
ha_discovery_prefix: homeassistant
```

If the broker requires authentication, also set `mqtt_username` and
`mqtt_password` in the YAML file; restrict its filesystem permissions. Use the
actual socket path and ensure the service user has permission to connect.
Alternatively, supply the driver and path on the command line:

```bash
python -m dali2mqtt.dali2mqtt --dali-driver dalibb --dali-socket /run/dali.sock
```

The `dalibb` socket has a single-client owner. Stop `dalibb`'s standalone scan
or monitor before running the MQTT bridge. The bridge scans all short addresses
0–63 and reads levels without writing brightness during discovery. It does not
commission new gear; use the dalibb commissioning example separately on a test
bus. Restart the bridge after changing the backend or socket path. If its IPC
connection is lost, the bridge closes its session and reconnects with backoff;
it does not automatically replay a command with an unknown TX outcome. For
dalibb, broker-retained control commands delivered on subscription are ignored
to prevent unintended writes after reconnecting; publish switch and brightness
commands without the retain flag. Discovery and state messages are retained.

In Home Assistant, enable the MQTT integration and discovery (normally the
default). Use the same broker and discovery prefix as the bridge. Discovered
lights appear as MQTT light entities under the DALI Lights device. To rescan
already-addressed gear, publish to `dali2mqtt/find` (with the configured base
topic). The `devices.yaml` file continues to define friendly names. Names are
slugified consistently in both MQTT discovery and command topics.

This integration covers basic control gear on a single-master bus. It inherits
upstream group discovery; groups whose members return conflicting query
responses may not be exposed. DT8 colour control, commissioning via MQTT,
polling external brightness changes and physical-bus timing validation are
not part of this integration. The MQTT `/light/brightness/get` topic explicitly
queries a lamp's current level.

## How to use

#### Install Operating System Dependencies

### Python3 library
This package depends on https://github.com/trezor/cython-hidapi

### Create a Virtual Environment (recommended) and install the requirements
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### Create a configuration file
You can create a configuration file when you call the daemon the first time

```bash
venv/bin/python3 -m dali2mqtt.dali2mqtt
```

Then just edit the file accordingly. You can also create the file with the right values, by using the arguments of dali_mqtt_daemon.py:

```
  --config CONFIG       configuration file
  --mqtt-server MQTT_SERVER
                        MQTT server
  --mqtt-port MQTT_PORT
                        MQTT port
  --mqtt-username MQTT_USERNAME
                        MQTT user name
  --mqtt-password MQTT_PASSWORD
                        MQTT password
  --mqtt-base-topic MQTT_BASE_TOPIC
                        MQTT base topic
  --dali-driver {hasseb,tridonic,dali_server,dalibb,dummy}
                        DALI device driver
  --dali-socket DALI_SOCKET
                        UNIX socket path for dalibb (default: /run/dali.sock)
  --dali-lamps DALI_LAMPS
                        Number of lamps to scan
  --ha-discover-prefix HA_DISCOVER_PREFIX
                        HA discover mqtt prefix
  --log-level {critical,error,warning,info,debug}  
                        Log level  
  --log-color Coloring output
```

### Devices friendly names
Default all lamps will be displayed in Home Assistant by short address, numbers from 0 to 63
You can give lamps special names to help you identify lamps by name. On the first execution, `devices.yaml` file will be create with all lamps available.
Example `devices.yaml`:
```yaml
0: 
  "friendly_name": "Lamp in kitchen"
8:
  "friendly_name": "Lamp in bathroom"
```
Please note that MQTT topics support a minimum set of characters, therefore friendly names are converted to slug strings, so a lamp with address 0 (as an example) in MQTT will be named "lamp-in-kitchen"

### Setup systemd
edit dali2mqtt.service and change the path of python3 to the path of your venv, after:

```bash
sudo cp dali2mqtt.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable dali2mqtt.service 
```

### Give your user permissions to access the USB device
```bash
sudo adduser homeassistant plugdev 
cp 50-hasseb.rules /etc/udev/rules.d/
```
You might need to reboot your device after the last change.

In this example the user is **homeassistant**

### Check everything is OK
```bash
sudo systemctl start dali2mqtt.service 
sudo systemctl status dali2mqtt.service 
```

### Command line arguments and configuration file

When the daemon first runs, it creates a default `config.yaml` file.
You can edit the file to customize your setup.
