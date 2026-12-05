import tempfile
import unittest
from pathlib import Path

from app.osm_places import classify_place, iter_osm_places


class OSMPlaceTests(unittest.TestCase):
    def test_classifies_supported_service_categories(self) -> None:
        self.assertEqual(classify_place({"amenity": "hospital"}), ("healthcare", "hospital"))
        self.assertEqual(classify_place({"amenity": "school"}), ("education", "school"))
        self.assertEqual(classify_place({"amenity": "fire_station"}), ("emergency", "fire_station"))
        self.assertEqual(
            classify_place({"emergency": "defibrillator"}),
            ("emergency", "defibrillator"),
        )
        self.assertEqual(classify_place({"shop": "supermarket"}), ("grocery", "supermarket"))
        self.assertIsNone(classify_place({"amenity": "restaurant"}))

    def test_extracts_point_and_polygon_places_from_osm_xml(self) -> None:
        osm_xml = """\
        <osm>
          <node id="1" lat="42.5000000" lon="1.5000000">
            <tag k="amenity" v="hospital" />
            <tag k="name" v="Central Clinic" />
          </node>
          <node id="2" lat="42.5000000" lon="1.5010000" />
          <node id="3" lat="42.5010000" lon="1.5010000" />
          <node id="4" lat="42.5010000" lon="1.5000000" />
          <way id="20">
            <nd ref="2" />
            <nd ref="3" />
            <nd ref="4" />
            <nd ref="2" />
            <tag k="amenity" v="school" />
            <tag k="name" v="North School" />
          </way>
        </osm>
        """
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "places.osm"
            path.write_text(osm_xml, encoding="utf-8")
            places = list(iter_osm_places(path))

        self.assertEqual([(place.osm_type, place.osm_id) for place in places], [("node", 1), ("way", 20)])
        self.assertEqual(places[0].geometry_wkt, "POINT(1.5000000 42.5000000)")
        self.assertTrue(places[1].geometry_wkt.startswith("POLYGON(("))
        self.assertEqual(places[1].category, "education")


if __name__ == "__main__":
    unittest.main()
