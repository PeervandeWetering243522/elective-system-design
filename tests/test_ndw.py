import io

from airbreda.ingestion.ingest_traffic import SiteReading, merge_csv, storage_key
from airbreda.ingestion.ndw_parser import Lane, build_index_maps, extract_measurements, to_lanes

FLOW = ("<specificMeasurementValueType>trafficFlow</specificMeasurementValueType>"
        "<vehicleType>anyVehicle</vehicleType>")
SPEED = ("<specificMeasurementValueType>trafficSpeed</specificMeasurementValueType>"
         "<vehicleType>anyVehicle</vehicleType>")

CONFIG_XML = f"""<root>
<measurementSite id="SITE_A">
  <measurementSpecificCharacteristics index="1">{FLOW}</measurementSpecificCharacteristics>
  <measurementSpecificCharacteristics index="2">{SPEED}</measurementSpecificCharacteristics>
</measurementSite>
<measurementSite id="OTHER">
  <measurementSpecificCharacteristics index="1">{FLOW}</measurementSpecificCharacteristics>
</measurementSite>
</root>""".encode()

MEASURED_XML = b"""<root xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<siteMeasurements>
  <measurementSiteReference id="SITE_A"/>
  <measurementTimeDefault><timeValue>2026-11-28T10:12:00Z</timeValue></measurementTimeDefault>
  <physicalQuantity index="1"><basicData xsi:type="TrafficFlow"><vehicleFlow>
    <vehicleFlowRate>600</vehicleFlowRate></vehicleFlow></basicData></physicalQuantity>
  <physicalQuantity index="2"><basicData xsi:type="TrafficSpeed"><averageVehicleSpeed>
    <speed>-1</speed></averageVehicleSpeed></basicData></physicalQuantity>
</siteMeasurements>
<siteMeasurements>
  <measurementSiteReference id="OTHER"/>
  <physicalQuantity index="1"><basicData xsi:type="TrafficFlow"><vehicleFlow>
    <vehicleFlowRate>999</vehicleFlowRate></vehicleFlow></basicData></physicalQuantity>
</siteMeasurements>
</root>"""


def test_parser_extracts_only_requested_site_and_pairs_lanes():
    maps = build_index_maps(io.BytesIO(CONFIG_XML), ["SITE_A"])
    measured = extract_measurements(io.BytesIO(MEASURED_XML), ["SITE_A"])
    assert set(measured) == {"SITE_A"}
    lanes = to_lanes(maps["SITE_A"], measured["SITE_A"])
    assert lanes == (Lane(1, 600.0, -1.0),)
    assert measured["SITE_A"][0]["timestamp"] == "2026-11-28T10:12:00Z"


def test_storage_key_uses_measurement_time_in_utc():
    assert storage_key("hrl", "2026-11-28T23:59:00+01:00") == "ndw/2026-11-28/22-hrl.csv"


def test_merge_csv_appends_and_deduplicates():
    a = SiteReading("hrl", "X", "2026-11-28T10:00:00+00:00", (Lane(1, 100.0, 90.0),))
    b = SiteReading("hrl", "X", "2026-11-28T10:10:00+00:00", (Lane(1, 200.0, 95.0),))
    text = merge_csv(merge_csv(merge_csv(None, a), b), b)
    assert text.count("\n") == 3  # header + 2 unique samples
