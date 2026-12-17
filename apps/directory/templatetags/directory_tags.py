from datetime import UTC

from django import template

register = template.Library()


@register.filter
def utc(value):
    """Show a timestamp the way the Excel did: dd-mm-yy hh:mmz (UTC)."""
    if not value:
        return ""
    return value.astimezone(UTC).strftime("%d-%m-%y %H:%Mz")


@register.filter
def days(value):
    """Steaming days without trailing zeros (2.000 -> 2, 3.333 -> 3.333)."""
    if value is None:
        return ""
    text = format(value.normalize(), "f")
    return text
