import unittest

from app.cache import coverage_cache_key, isochrone_cache_key, route_cache_key


class CacheKeyTests(unittest.TestCase):
    def test_route_key_distinguishes_nearby_coordinates(self) -> None:
        first = route_cache_key(42.5063, 1.5218, 42.5070, 1.5220)
        nearby = route_cache_key(42.5064, 1.5218, 42.5070, 1.5220)

        self.assertNotEqual(first, nearby)

    def test_route_key_preserves_direction(self) -> None:
        forward = route_cache_key(42.5063, 1.5218, 42.5070, 1.5220)
        reverse = route_cache_key(42.5070, 1.5220, 42.5063, 1.5218)

        self.assertNotEqual(forward, reverse)

    def test_isochrone_key_includes_cost_limit_and_exact_origin(self) -> None:
        base = isochrone_cache_key(42.5063, 1.5218, 600)

        self.assertNotEqual(base, isochrone_cache_key(42.5063, 1.5218, 300))
        self.assertNotEqual(base, isochrone_cache_key(42.5064, 1.5218, 600))

    def test_coverage_key_includes_origin_category_and_distance(self) -> None:
        base = coverage_cache_key("way", 123, "healthcare", 3000)

        self.assertNotEqual(base, coverage_cache_key("node", 123, "healthcare", 3000))
        self.assertNotEqual(base, coverage_cache_key("way", 123, "education", 3000))
        self.assertNotEqual(base, coverage_cache_key("way", 123, "healthcare", 1500))


if __name__ == "__main__":
    unittest.main()
