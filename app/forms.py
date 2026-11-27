"""Small helpers shared by the form pages (Escenario, Catálogo): raw YAML values <-> widgets."""

from __future__ import annotations

import hashlib
import json
from typing import Any

import streamlit as st
import yaml


def digest(value: Any) -> str:
    """Short content hash used in widget keys, so widgets reset when the file changes."""
    return hashlib.sha1(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:8]


def parse(text: str) -> Any:
    """Form text -> YAML value: '' -> None, numbers -> float/int, the rest stays a string."""
    text = text.strip()
    if not text:
        return None
    try:
        value = yaml.safe_load(text)
    except yaml.YAMLError:
        return text
    return value if isinstance(value, int | float | str) else text


def show(value: Any) -> str:
    return "" if value is None else str(value)


def put(target: dict[str, Any], key: str, value: Any) -> None:
    """Set ``key`` or drop it when empty (so schema defaults apply)."""
    if value is None or value in ("", {}):
        target.pop(key, None)
    else:
        target[key] = value


def show_save_message(message: dict[str, Any], subject: str) -> None:
    """Outcome of the last save (kept in session_state across the rerun that follows it)."""
    if not message["saved"]:
        st.error(f"No se ha guardado ({message['what']}): el esquema no es válido.")
    elif message["errors"]:
        st.warning(f"Guardado ({message['what']}), pero el {subject} todavía no es válido.")
    else:
        st.success(f"Guardado ({message['what']}). {subject.capitalize()} válido.")
    for error in message["errors"]:
        st.markdown(f"- :red[**Error:**] {error}")
    for warning in message.get("warnings", []):
        st.markdown(f"- :orange[**Aviso:**] {warning}")
