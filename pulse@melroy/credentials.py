"""Endpoint-scoped tokens in the desktop Secret Service."""

import re

try:
    import gi

    gi.require_version("Secret", "1")
    from gi.repository import GLib, Secret
except (ImportError, ValueError):
    GLib = Secret = None


SCHEMA = Secret.Schema.new(
    "org.melroy.Pulse.Inference",
    Secret.SchemaFlags.NONE,
    {"endpoint": Secret.SchemaAttributeType.STRING},
) if Secret else None


def endpoint_attributes(endpoint):
    match = re.fullmatch(r"http://(?:127\.0\.0\.1|\[::1\]):([0-9]{1,5})", endpoint)
    if not match or not 1 <= int(match[1]) <= 65535:
        raise ValueError("Invalid local inference endpoint")
    return {"endpoint": endpoint}


def normalize_token(value):
    value = value.strip()
    if value[:7].lower() == "bearer ":
        value = value[7:].strip()
    if not re.fullmatch(r"[A-Za-z0-9._~+/-]+=*", value) or len(value) > 8192:
        raise ValueError("Enter one bearer token")
    return value


def lookup_token(endpoint):
    if not Secret:
        return None, "keyring-unavailable"
    try:
        service = Secret.Service.get_sync(Secret.ServiceFlags.NONE)
        items = service.search_sync(
            SCHEMA, endpoint_attributes(endpoint), Secret.SearchFlags.LOAD_SECRETS
        )
        for item in items:
            if not item.get_locked() and (secret := item.get_secret()) is not None:
                return normalize_token(secret.get_text()), None
        return None, "keyring-locked" if items else None
    except (GLib.Error, ValueError, AttributeError):
        return None, "keyring-unavailable"
