"""Email addresses Hika remembers, so you can write to people by name.

An address is not a secret, so these live in a plain file (not the keyring).
Hika never guesses an address: a name it hasn't been taught has no address.
"""
import json
import re
from pathlib import Path

SAVED = Path.home() / ".local/share/jarvis/contacts.json"
ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


class ContactError(Exception):
    """A problem worth showing to the person, in plain words."""


def _key(name: str) -> str:
    """A name reduced to a stable lookup key: lowercase, no my/the/to, no 's."""
    name = (name or "").strip().lower()
    name = re.sub(r"^(?:my|the|to|our)\s+", "", name)
    name = re.sub(r"[\u2019']s$", "", name)            # "boss's" -> "boss"
    return re.sub(r"\s+", " ", name).strip(" .,'\u2019")


def _load() -> dict:
    try:
        data = json.loads(SAVED.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(data: dict) -> None:
    SAVED.parent.mkdir(parents=True, exist_ok=True)
    tmp = SAVED.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True))
    tmp.replace(SAVED)


def look_up(name: str) -> str:
    """The saved address for a name, or '' if the name hasn't been taught."""
    record = _load().get(_key(name))
    if isinstance(record, dict):
        return record.get("address", "")
    return record or ""                                 # tolerate an older flat file


def remember(name: str, address: str) -> dict:
    """Save (or update) the address for a name. Returns the new state."""
    key = _key(name)
    address = (address or "").strip()
    if not key:
        raise ContactError("I need a name to save an email under.")
    if not ADDRESS.fullmatch(address):
        raise ContactError("That doesn't look like an email address.")
    data = _load()
    data[key] = {"name": name.strip(), "address": address}
    _write(data)
    return state()


def forget(name: str) -> dict:
    data = _load()
    data.pop(_key(name), None)
    _write(data)
    return state()


def everyone() -> list:
    """Each saved contact as {name, address}, sorted by name."""
    people = []
    for key, record in _load().items():
        if isinstance(record, dict):
            people.append({"name": record.get("name", key), "address": record.get("address", "")})
        else:
            people.append({"name": key, "address": record})
    return sorted(people, key=lambda c: c["name"].lower())


def state() -> dict:
    """What the page may see: the list of people (names and addresses)."""
    return {"people": everyone()}
