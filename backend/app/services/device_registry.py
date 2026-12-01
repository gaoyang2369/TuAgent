"""Display identities for the read-only telemetry sources."""

from dataclasses import asdict, dataclass

from tuagent.telemetry.contracts import PROFILE, TableName


@dataclass(frozen=True)
class Device:
    table_name: TableName
    device_id: str
    display_name: str
    model_series: str = "SINAMICS G120"
    profile_version: str = PROFILE


DEVICES = (
    Device("sim_normal", "DEV-01", "1# 变频电机"),
    Device("sim_f07900_blocked", "DEV-02", "2# 变频电机"),
    Device("sim_f30002_overvoltage", "DEV-03", "3# 变频电机"),
    Device("sim_f07011_overtemp", "DEV-04", "4# 变频电机"),
)


def device_aliases() -> dict[str, str]:
    return {device.table_name: device.display_name for device in DEVICES}


def source_list() -> list[dict[str, str]]:
    return [
        {**asdict(device), "description": device.display_name} for device in DEVICES
    ]
