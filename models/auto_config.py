import os
import sys
import time
from typing import Optional, Tuple

import requests

try:
    from hue_setup import find_hue_bridge, create_hue_user
except ImportError:  # pragma: no cover - module always present in repo
    find_hue_bridge = create_hue_user = None  # type: ignore


def _is_interactive() -> bool:
    stdin = getattr(sys, "stdin", None)
    return bool(stdin and hasattr(stdin, "isatty") and stdin.isatty())


DISCOVERY_MAX_RETRIES = int(os.getenv("HUE_DISCOVERY_MAX_RETRIES", "5"))
DISCOVERY_INITIAL_BACKOFF = float(os.getenv("HUE_DISCOVERY_BACKOFF", "2"))


def _prompt(prompt: str) -> str:
    try:
        return input(prompt).strip()
    except EOFError:
        return ""


def _discover_bridge_with_retry() -> Optional[str]:
    if not find_hue_bridge:
        return None

    backoff = DISCOVERY_INITIAL_BACKOFF
    last_error: Optional[Exception] = None

    for attempt in range(1, DISCOVERY_MAX_RETRIES + 1):
        try:
            bridge_ip = find_hue_bridge()
            if bridge_ip:
                return bridge_ip
            last_error = None
        except requests.HTTPError as exc:  # type: ignore[attr-defined]
            last_error = exc
            status = getattr(exc.response, "status_code", None)
            if status == 429 and attempt < DISCOVERY_MAX_RETRIES:
                wait = max(backoff, 1.0)
                print(
                    f"⏳ Découverte Hue surchargée (429). Nouvelle tentative dans {wait:.0f}s...",
                    flush=True,
                )
                time.sleep(wait)
                backoff *= 2
                continue
            break
        except Exception as exc:
            last_error = exc
            break

        if attempt < DISCOVERY_MAX_RETRIES:
            wait = max(backoff, 1.0)
            time.sleep(wait)
            backoff = min(backoff * 2, 60.0)

    if last_error:
        print(f"⚠️ Échec de la découverte Hue : {last_error}", flush=True)
    return None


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
    env_ip = os.getenv("HUE_BRIDGE_IP")
    env_user = os.getenv("HUE_USERNAME")
    if env_ip and env_user:
        print(
            "📄 Configuration Hue chargée depuis les variables d'environnement.",
            flush=True,
        )
        _validate_credentials(env_ip, env_user)
        return env_ip, env_user

    print(
        f"⚙️  Configuration Hue automatique ({mode_label}) – aucune information trouvée.",
        flush=True,
    )

    interactive = _is_interactive()
    bridge_ip = _discover_bridge_with_retry()
    if not bridge_ip and interactive:
        bridge_ip = _prompt("👉 Entrez l'IP du pont Hue : ")
    if not bridge_ip:
        raise RuntimeError(
            "Impossible de déterminer l'IP du pont Hue automatiquement. "
            "Définissez les variables HUE_BRIDGE_IP et HUE_USERNAME ou exécutez "
            "hue_setup.py depuis un terminal interactif."
        )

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
    if not username and interactive:
        username = _prompt(
            "👉 Entrez le nom d'utilisateur Hue existant (token à 32 caractères) : "
        )
    if not username:
        raise RuntimeError(
            "Impossible de créer ou de récupérer automatiquement un utilisateur Hue. "
            "Définissez HUE_BRIDGE_IP/HUE_USERNAME ou lancez hue_setup.py pour "
            "générer un token, puis relancez le service."
        )

    _validate_credentials(bridge_ip, username)

    print("✅ Configuration Hue validée.", flush=True)
    return bridge_ip, username
