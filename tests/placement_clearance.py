"""Shared XY clearance geometry for physical Stations and Roguelite cabinets."""

import math

# Speed Cola xmodel bounds: local -Y front, +Y back (18.49/13.08u),
# X width -24.86..26.10u. Conservatively round both half-extents outward.
VENDING_HALF_EXTENTS = (19.0, 27.0)
USE_RADIUS = 64.0


def edge_distance(origin, yaw, half_extents, point):
    """Shortest horizontal distance from an oriented kiosk rectangle to a point."""
    fx, fy = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
    dx, dy = point[0] - origin[0], point[1] - origin[1]
    depth = abs(dx * fx + dy * fy)
    width = abs(-dx * fy + dy * fx)
    half_d, half_w = half_extents
    return math.hypot(max(0, depth - half_d), max(0, width - half_w))


def assert_barricade_clearance(case, origin, yaw, half_extents, entity):
    """Repair-trigger cylinders cover the actual use area, not the exterior AI goal."""
    point = entity["origin"]
    radius = entity["barricade_footprint"]["radius"]
    label = f"{entity['targetname']} at {point}"
    center = math.dist(origin[:2], point[:2])
    gap = edge_distance(origin, yaw, half_extents, point) - radius
    case.assertGreaterEqual(center, USE_RADIUS + radius, f"Use areas overlap: {label}")
    case.assertGreaterEqual(gap, 50.0, f"Cabinet footprint only {gap:.1f}u from {label}")
