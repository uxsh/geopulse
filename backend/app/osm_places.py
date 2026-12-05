from dataclasses import dataclass
from pathlib import Path
from typing import Iterator
import xml.etree.ElementTree as ET


@dataclass(frozen=True)
class OSMPlace:
    osm_type: str
    osm_id: int
    name: str | None
    category: str
    subtype: str
    geometry_wkt: str


HEALTHCARE_AMENITIES = {"hospital", "clinic", "doctors", "dentist", "pharmacy"}
HEALTHCARE_TYPES = {"hospital", "clinic", "doctor", "dentist", "pharmacy"}
EDUCATION_AMENITIES = {"school", "kindergarten", "college", "university"}
EMERGENCY_AMENITIES = {"fire_station", "police", "ambulance_station"}
EMERGENCY_TYPES = EMERGENCY_AMENITIES | {"defibrillator"}
GROCERY_SHOPS = {"supermarket", "convenience"}


def classify_place(tags: dict[str, str]) -> tuple[str, str] | None:
    amenity = tags.get("amenity")
    healthcare = tags.get("healthcare")
    shop = tags.get("shop")
    emergency = tags.get("emergency")

    if amenity in HEALTHCARE_AMENITIES:
        return "healthcare", amenity
    if healthcare in HEALTHCARE_TYPES:
        return "healthcare", healthcare
    if amenity in EDUCATION_AMENITIES:
        return "education", amenity
    if amenity in EMERGENCY_AMENITIES:
        return "emergency", amenity
    if emergency in EMERGENCY_TYPES:
        return "emergency", emergency
    if shop in GROCERY_SHOPS:
        return "grocery", shop
    return None


def _tags(element: ET.Element) -> dict[str, str]:
    return {tag.attrib["k"]: tag.attrib["v"] for tag in element.findall("tag")}


def _way_geometry_wkt(
    refs: list[str], node_coordinates: dict[str, tuple[float, float]]
) -> str | None:
    if len(refs) < 2 or any(ref not in node_coordinates for ref in refs):
        return None

    coordinates = [node_coordinates[ref] for ref in refs]
    points = ", ".join(f"{lon:.7f} {lat:.7f}" for lon, lat in coordinates)
    if len(refs) >= 4 and refs[0] == refs[-1]:
        return f"POLYGON(({points}))"
    return f"LINESTRING({points})"


def iter_osm_places(path: Path) -> Iterator[OSMPlace]:
    node_coordinates: dict[str, tuple[float, float]] = {}

    context = ET.iterparse(path, events=("start", "end"))
    _, root = next(context)
    for event, element in context:
        if event != "end":
            continue
        if element.tag == "node":
            osm_id = element.attrib["id"]
            lon = float(element.attrib["lon"])
            lat = float(element.attrib["lat"])
            node_coordinates[osm_id] = (lon, lat)
            tags = _tags(element)
            place_type = classify_place(tags)
            if place_type is not None:
                category, subtype = place_type
                yield OSMPlace(
                    osm_type="node",
                    osm_id=int(osm_id),
                    name=tags.get("name"),
                    category=category,
                    subtype=subtype,
                    geometry_wkt=f"POINT({lon:.7f} {lat:.7f})",
                )
            root.clear()
        elif element.tag == "way":
            tags = _tags(element)
            place_type = classify_place(tags)
            if place_type is not None:
                refs = [node.attrib["ref"] for node in element.findall("nd")]
                geometry_wkt = _way_geometry_wkt(refs, node_coordinates)
                if geometry_wkt is not None:
                    category, subtype = place_type
                    yield OSMPlace(
                        osm_type="way",
                        osm_id=int(element.attrib["id"]),
                        name=tags.get("name"),
                        category=category,
                        subtype=subtype,
                        geometry_wkt=geometry_wkt,
                    )
            root.clear()
        elif element.tag == "relation":
            root.clear()
