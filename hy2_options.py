import re


FIELDS = {
    "up": (0, 0, 100000),
    "down": (0, 0, 100000),
    "udp_idle": (60, 4, 600),
    "quic_idle": (30, 4, 120),
    "streams": (1024, 8, 65535),
}
FLAGS = {"udp": True, "speed_test": False, "ignore_client_bandwidth": False,
         "disable_pmtu": False}
DEFAULT = {**{k: limits[0] for k, limits in FIELDS.items()}, **FLAGS, "congestion": "bbr"}


def validate_options(data):
    if not isinstance(data, dict) or data.keys() != DEFAULT.keys():
        raise ValueError("Invalid server configuration fields")
    for key, (_, least, most) in FIELDS.items():
        if type(data[key]) is not int or not least <= data[key] <= most:
            raise ValueError(f"{key}: {least}–{most}")
    if any(type(data[key]) is not bool for key in FLAGS):
        raise ValueError("Invalid server configuration switch")
    if data["congestion"] not in ("bbr", "reno"):
        raise ValueError("Invalid congestion control")
    return data


def from_form(form):
    values = {}
    for key in FIELDS:
        raw = form.get(key, [""])[0]
        if not re.fullmatch(r"[0-9]{1,6}", raw):
            raise ValueError(f"{key}: требуется целое число")
        values[key] = int(raw)
    values.update({key: form.get(key) == ["1"] for key in FLAGS})
    values["congestion"] = form.get("congestion", [""])[0]
    return validate_options(values)


def configure(config, options):
    options = validate_options(options)
    config.update(disableUDP=not options["udp"], udpIdleTimeout=f"{options['udp_idle']}s",
                  speedTest=options["speed_test"], ignoreClientBandwidth=options["ignore_client_bandwidth"],
                  congestion={"type": options["congestion"]})
    config["quic"] = {**config.get("quic", {}), "maxIdleTimeout": f"{options['quic_idle']}s",
                      "maxIncomingStreams": options["streams"],
                      "disablePathMTUDiscovery": options["disable_pmtu"]}
    # These are the server's outbound (download) and inbound (upload) rates.
    bandwidth = {key: f"{options[value]} mbps" for key, value in (("up", "down"), ("down", "up"))
                 if options[value]}
    if bandwidth:
        config["bandwidth"] = bandwidth
    else:
        config.pop("bandwidth", None)
    return config
