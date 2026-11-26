"""DATEX II parsing for the NDW snelheden_en_intensiteiten feeds.

Adapted from the course reference script getTrafficReadings.py
(download_and_decompress / build_index_map / extract_measurements).
Two changes, both driven by running on a 1 GB t3.micro:

* Streaming: the gzipped feed (~1-2 MB) is decompressed *while* parsing
  instead of into one 70-160 MB bytes object.
* Single pass: all four sites are extracted in one walk over the XML
  instead of one full parse per site.
"""

from __future__ import annotations

import gzip
import io
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import IO, Iterable

USER_AGENT = "airbreda-student-project/1.0"


def local_tag(tag: str) -> str:
    return tag.split("}")[-1] if "}" in tag else tag


def download(url: str, timeout: float) -> bytes:
    """Download the *compressed* feed bytes."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def open_gzip(compressed: bytes) -> IO[bytes]:
    """File-like object that decompresses lazily as the XML parser reads it."""
    return gzip.GzipFile(fileobj=io.BytesIO(compressed))


def build_index_maps(config_source: IO[bytes] | str, site_ids: Iterable[str]) -> dict[str, dict[str, dict]]:
    """For each site: {measurement index -> {"type": trafficFlow|trafficSpeed, "vehicle": ...}}."""
    wanted = set(site_ids)
    maps: dict[str, dict[str, dict]] = {s: {} for s in wanted}
    context = ET.iterparse(config_source, events=("start", "end"))
    _, root = next(context)

    current_site = None
    current_index = None
    current_type = None
    current_vehicle = None

    for event, elem in context:
        tag = local_tag(elem.tag)
        if event == "start" and tag == "measurementSite":
            site = elem.attrib.get("id")
            current_site = site if site in wanted else None
        elif current_site and tag == "measurementSpecificCharacteristics" and "index" in elem.attrib:
            if event == "start":
                current_index, current_type, current_vehicle = elem.attrib["index"], None, None
            elif current_type:
                maps[current_site][current_index] = {
                    "type": current_type,
                    "vehicle": current_vehicle or "specific-class",
                }
        elif current_site and event == "end" and tag == "specificMeasurementValueType":
            current_type = (elem.text or "").strip()
        elif current_site and event == "end" and tag == "vehicleType":
            current_vehicle = (elem.text or "").strip()

        if event == "end" and tag == "measurementSite":
            current_site = None
            root.clear()
    return maps


def extract_measurements(measured_source: IO[bytes] | str, site_ids: Iterable[str]) -> dict[str, list[dict]]:
    """For each site: list of {"index", "type", "value", "timestamp"} (values as strings)."""
    wanted = set(site_ids)
    results: dict[str, list[dict]] = {s: [] for s in wanted}
    context = ET.iterparse(measured_source, events=("start", "end"))
    _, root = next(context)

    current_site = None
    site_rows: list[dict] = []
    timestamp = None
    index = value_type = value = None

    for event, elem in context:
        tag = local_tag(elem.tag)
        if event == "start" and tag == "siteMeasurements":
            current_site, site_rows, timestamp = None, [], None
        elif event == "start" and tag == "measurementSiteReference":
            site = elem.attrib.get("id")
            current_site = site if site in wanted else None
        elif current_site and event == "start" and tag == "physicalQuantity" and "index" in elem.attrib:
            index, value_type, value = elem.attrib["index"], None, None
        elif current_site and event == "start" and tag == "basicData":
            for key, attr in elem.attrib.items():
                if local_tag(key) == "type":
                    value_type = attr.split(":")[-1]
        elif current_site and event == "end" and tag == "vehicleFlowRate":
            value = (elem.text or "").strip()
        elif current_site and event == "end" and tag == "speed" and value_type == "TrafficSpeed":
            value = (elem.text or "").strip()
        elif current_site and event == "end" and tag == "timeValue":
            timestamp = (elem.text or "").strip()
        elif (current_site and event == "end" and tag == "physicalQuantity"
              and index is not None and value is not None):
            site_rows.append({"index": index, "type": value_type, "value": value})
            index = value_type = value = None

        if event == "end" and tag == "siteMeasurements":
            if current_site:
                results[current_site].extend({**r, "timestamp": timestamp} for r in site_rows)
            current_site = None
            root.clear()
    return results


@dataclass(frozen=True)
class Lane:
    lane: int
    flow_veh_per_hr: float | None
    speed_kmh: float | None


def to_lanes(index_map: dict[str, dict], readings: list[dict]) -> tuple[Lane, ...]:
    """Pair each lane's anyVehicle flow with its speed (indices are ordered per lane)."""
    def indices(kind: str) -> list[str]:
        return sorted(
            (i for i, info in index_map.items() if info["type"] == kind and info["vehicle"] == "anyVehicle"),
            key=int,
        )

    by_index = {r["index"]: r["value"] for r in readings}
    flows, speeds = indices("trafficFlow"), indices("trafficSpeed")
    lanes = []
    for n, flow_idx in enumerate(flows, start=1):
        speed_idx = speeds[n - 1] if n - 1 < len(speeds) else None
        lanes.append(Lane(
            lane=n,
            flow_veh_per_hr=_as_float(by_index.get(flow_idx)),
            speed_kmh=_as_float(by_index.get(speed_idx)) if speed_idx else None,
        ))
    return tuple(lanes)


def _as_float(value: str | None) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except ValueError:
        return None
