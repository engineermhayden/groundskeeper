"""WGS84 coordinates stored as [longitude, latitude] in decimal degrees."""
from rest_framework.exceptions import ValidationError


def coordinate_pair(longitude, latitude):
    try:
        x, y = float(longitude), float(latitude)
    except (ValueError, TypeError):
        raise ValidationError("Supply numeric longitude and latitude.")
    if not (-180 <= x <= 180 and -90 <= y <= 90):
        raise ValidationError("Coordinates are outside the WGS84 bounds.")
    return [x, y]
