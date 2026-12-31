"""Class to represent dali lamps."""
import json
import logging

import dali.gear.general as gear
from dali.exceptions import DALIError, ResponseError
from dali2mqtt.consts import (
    ALL_SUPPORTED_LOG_LEVELS,
    LOG_FORMAT,
    MQTT_AVAILABLE,
    MQTT_BRIGHTNESS_COMMAND_TOPIC,
    MQTT_BRIGHTNESS_STATE_TOPIC,
    MQTT_COMMAND_TOPIC,
    MQTT_DALI2MQTT_STATUS,
    MQTT_NOT_AVAILABLE,
    MQTT_PAYLOAD_OFF,
    MQTT_STATE_TOPIC,
    __version__,
)
from slugify import slugify

logging.basicConfig(format=LOG_FORMAT)
logger = logging.getLogger(__name__)


class Lamp:
    """Representation of a DALI Lamp."""

    def __init__(
        self,
        log_level,
        driver,
        friendly_name,
        short_address,
    ):
        """Initialize Lamp."""
        self.driver = driver
        self.short_address = short_address
        self.friendly_name = friendly_name

        self.device_name = slugify(friendly_name)

        logger.setLevel(ALL_SUPPORTED_LOG_LEVELS[log_level])

        try:
            self.min_physical_level = self._read_level(gear.QueryPhysicalMinimum)
        except DALIError as err:
            self.min_physical_level = None
            logger.warning(
                "Could not query physical minimum for %s: %s",
                short_address,
                err,
            )
        self.min_level = self._read_level(gear.QueryMinLevel)
        self.max_level = self._read_level(gear.QueryMaxLevel)
        if not 1 <= self.min_level <= self.max_level <= 254:
            raise ResponseError("invalid minimum/maximum DALI light levels")
        # Discovery is read-only: do not invoke the DAPC-writing setter.
        self.__level = self._read_level(gear.QueryActualLevel)

    def _read_level(self, command):
        """Reject python-dali's missing/framing-error/MASK string values."""
        result = self.driver.send(command(self.short_address)).value
        if type(result) is not int or not 0 <= result <= 254:
            raise ResponseError(f"{command.__name__} returned {result!r}")
        return result

    def gen_ha_config(self, mqtt_base_topic):
        """Generate a automatic configuration for Home Assistant."""
        json_config = {
            "name": self.friendly_name,
            "def_ent_id": f"light.dali_light_{slugify(self.friendly_name, separator='_')}",
            "uniq_id": f"{type(self.driver).__name__}_{self.short_address}",
            "stat_t": MQTT_STATE_TOPIC.format(mqtt_base_topic, self.device_name),
            "cmd_t": MQTT_COMMAND_TOPIC.format(mqtt_base_topic, self.device_name),
            "pl_off": MQTT_PAYLOAD_OFF.decode("utf-8"),
            "bri_stat_t": MQTT_BRIGHTNESS_STATE_TOPIC.format(
                mqtt_base_topic, self.device_name
            ),
            "bri_cmd_t": MQTT_BRIGHTNESS_COMMAND_TOPIC.format(
                mqtt_base_topic, self.device_name
            ),
            "bri_scl": self.max_level,
            "on_cmd_type": "brightness",
            "avty_t": MQTT_DALI2MQTT_STATUS.format(mqtt_base_topic),
            "pl_avail": MQTT_AVAILABLE,
            "pl_not_avail": MQTT_NOT_AVAILABLE,
            "device": {
                "ids": "dali2mqtt",
                "name": "DALI Lights",
                "sw": f"dali2mqtt {__version__}",
                "mdl": f"{type(self.driver).__name__}",
                "mf": "dali2mqtt",
            },
        }
        return json.dumps(json_config)

    def actual_level(self):
        """Retrieve actual level from ballast."""
        self.__level = self._read_level(gear.QueryActualLevel)

    @property
    def level(self):
        """Return brightness level."""
        return self.__level

    @level.setter
    def level(self, value):
        """Commit level to ballast."""
        if not self.min_level <= value <= self.max_level and value != 0:
            raise ValueError
        self.driver.send(gear.DAPC(self.short_address, value))
        self.__level = value
        logger.debug(
            "Set lamp <%s> brightness level to %s", self.friendly_name, self.level
        )

    def off(self):
        """Turn off ballast."""
        self.driver.send(gear.Off(self.short_address))
        self.__level = 0

    def __str__(self):
        """Serialize lamp information."""
        return (
            f"{self.device_name} - address: {self.short_address.address}, "
            f"actual brightness level: {self.level} (minimum: {self.min_level}, "
            f"max: {self.max_level}, physical minimum: {self.min_physical_level})"
        )
