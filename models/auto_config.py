import os
import sys
from typing import Tuple

import requests

try:
    from hue_setup import find_hue_bridge, create_hue_user
except ImportError:  # pragma: no cover - module always present in repo
    find_hue_bridge = create_hue_user = None  # type: ignore


def _ensure_interactive() -> None:
    """Vérifie que l'exécution est interactive pour pouvoir poser des questions."""
    stdin = getattr(sys, "stdin", None)
    if not stdin or not stdin.isatty():
        raise RuntimeError(
            "Configuration Hue requise mais impossible d'interagir avec l'utilisateur. "
            "Définissez les variables HUE_BRIDGE_IP et HUE_USERNAME ou lancez hue_setup.py."
        )


def _prompt(prompt: str) -> str:
    try:
        return input(prompt).strip()
    except EOFError:
        return ""


def _validate_credentials(bridge_ip: str, username: str) -> None:
    url = f"http://{bridge_ip}/api/{username}/config"
    try:
        response = requests.get(url, timeout=5)
        response.raise_for_status()
        payload = response.json()
        if isinstance(payload, list):
            # Les erreurs Hue sont renvoyées dans une liste de dicts
            raise RuntimeError(str(payload))
    except Exception as exc:  # pragma: no cover - nécessite le pont Hue réel
        raise RuntimeError(
            "Impossible de valider l'accès au pont Hue. Vérifiez l'IP, l'utilisateur "
            "et que le bouton du pont est pressé, ou exécutez hue_setup.py."
        ) from exc


def auto_configure(mode_label: str) -> Tuple[str, str]:
    """Assistant interactif réutilisable pour récupérer IP et utilisateur Hue."""
    _ensure_interactive()

    print(
        f"⚙️  Configuration Hue automatique ({mode_label}) – aucune information trouvée.",
        flush=True,
    )

    bridge_ip = None
    if find_hue_bridge:
        try:
            bridge_ip = find_hue_bridge()
        except Exception:
            bridge_ip = None
    if not bridge_ip:
        bridge_ip = _prompt("👉 Entrez l'IP du pont Hue : ")
    if not bridge_ip:
        raise RuntimeError("IP du pont Hue manquante, configuration annulée.")

    username = None
    if create_hue_user:
        print(
            "⚠️  Appuyez sur le bouton du pont Hue lorsque demandé pour générer un nouvel utilisateur.",
            flush=True,
        )
        try:
            username = create_hue_user(bridge_ip)
        except Exception:
            username = None
    if not username:
        username = _prompt(
            "👉 Entrez le nom d'utilisateur Hue existant (token à 32 caractères) : "
        )
    if not username:
        raise RuntimeError(
            "Utilisateur Hue manquant, configuration annulée. "
            "Vous pouvez relancer hue_setup.py pour générer un token."
        )

    _validate_credentials(bridge_ip, username)

    print("✅ Configuration Hue validée.", flush=True)
    return bridge_ip, username
