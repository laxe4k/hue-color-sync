import json
import os
import socket
import sys
import time
from pathlib import Path
from typing import Optional, Tuple

import requests

try:
    from hue_setup import create_hue_user
except ImportError:  # pragma: no cover - module always present in repo
    create_hue_user = None  # type: ignore


def _is_interactive() -> bool:
    stdin = getattr(sys, "stdin", None)
    return bool(stdin and hasattr(stdin, "isatty") and stdin.isatty())


DISCOVERY_MAX_RETRIES = int(os.getenv("HUE_DISCOVERY_MAX_RETRIES", "5"))
DISCOVERY_INITIAL_BACKOFF = float(os.getenv("HUE_DISCOVERY_BACKOFF", "2"))
DISCOVERY_MAX_WAIT = float(os.getenv("HUE_DISCOVERY_MAX_WAIT", "30"))
DISCOVERY_URL = os.getenv("HUE_DISCOVERY_URL", "https://discovery.meethue.com/")
ALLOW_PROMPT = os.getenv("HUE_ALLOW_PROMPT", "0") == "1"


def _prompt(prompt: str) -> str:
    try:
        return input(prompt).strip()
    except EOFError:
        return ""


def _config_root() -> Path:
    return Path(os.getenv("HUE_CONFIG_ROOT", "/config"))


def _resolve_config_path(raw_path: str) -> Path:
    p = Path(raw_path)
    # Si chemin absolu, on le respecte tel quel
    if p.is_absolute():
        return p
    # Sinon, base par défaut : /config (surchageable via HUE_CONFIG_ROOT)
    root = Path(os.getenv("HUE_CONFIG_ROOT", "/config"))
    return (root / p).resolve()


def _config_path() -> str:
    raw = os.getenv("HUE_CONFIG_FILE", "hue_config.json")
    return str(_resolve_config_path(raw))


def _load_ip_from_config_file() -> Optional[str]:
    try:
        path = _config_path()
        if not os.path.exists(path):
            return None
        with open(path, "r") as f:
            data = json.load(f)
        ip = data.get("hue_bridge_ip") if isinstance(data, dict) else None
        return ip if isinstance(ip, str) and ip else None
    except Exception:
        return None


class _DiscoveryRateLimited(Exception):
    def __init__(self, retry_after: Optional[float] = None) -> None:
        super().__init__("Rate limited by Hue discovery service")
        self.retry_after = retry_after


def _parse_retry_after(value: Optional[str]) -> Optional[float]:
    if not value:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _call_discovery_endpoint() -> Optional[str]:
    response = requests.get(DISCOVERY_URL, timeout=10)
    if response.status_code == 429:
        retry_after = _parse_retry_after(response.headers.get("Retry-After"))
        raise _DiscoveryRateLimited(retry_after)
    response.raise_for_status()
    data = response.json()
    if isinstance(data, list):
        for entry in data:
            if isinstance(entry, dict):
                ip = entry.get("internalipaddress")
                if isinstance(ip, str) and ip:
                    return ip
    return None


def _discover_bridge_with_retry(allow_wait: bool = True) -> Optional[str]:
    backoff = DISCOVERY_INITIAL_BACKOFF
    last_error: Optional[Exception] = None

    for attempt in range(1, DISCOVERY_MAX_RETRIES + 1):
        try:
            bridge_ip = _call_discovery_endpoint()
            if bridge_ip:
                print(f"✅ Pont Hue détecté : {bridge_ip}", flush=True)
                return bridge_ip
            last_error = None
        except _DiscoveryRateLimited as exc:
            last_error = exc
            if allow_wait and attempt < DISCOVERY_MAX_RETRIES:
                wait = exc.retry_after or backoff
                wait = max(wait, 1.0)
                wait = min(wait, DISCOVERY_MAX_WAIT)
                print(
                    f"⏳ Service Hue saturé (429). Nouvelle tentative dans {wait:.0f}s...",
                    flush=True,
                )
                time.sleep(wait)
                backoff = min(max(backoff * 2, wait * 1.5), DISCOVERY_MAX_WAIT)
                continue
            if not allow_wait:
                print(
                    "⏳ Service Hue saturé (429). Passage en saisie manuelle de l'IP.",
                    flush=True,
                )
            break
        except Exception as exc:
            last_error = exc
            if allow_wait and attempt < DISCOVERY_MAX_RETRIES:
                wait = max(backoff, 1.0)
                wait = min(wait, DISCOVERY_MAX_WAIT)
                print(
                    f"⚠️ Tentative {attempt}/{DISCOVERY_MAX_RETRIES} échouée ({exc}). Nouvelle tentative dans {wait:.0f}s...",
                    flush=True,
                )
                time.sleep(wait)
                backoff = min(backoff * 2, DISCOVERY_MAX_WAIT)
                continue
            if not allow_wait:
                print(
                    f"⚠️ Découverte Hue indisponible ({exc}). Passage en saisie manuelle de l'IP.",
                    flush=True,
                )
            break

    if last_error:
        print(f"⚠️ Échec de la découverte Hue : {last_error}", flush=True)
    return None


def _discover_bridge_locally(timeout: float = 3.0) -> Optional[str]:
    msg = (
        "M-SEARCH * HTTP/1.1\r\n"
        "HOST: 239.255.255.250:1900\r\n"
        'MAN: "ssdp:discover"\r\n'
        "MX: 2\r\n"
        "ST: upnp:rootdevice\r\n\r\n"
    )
    sock: Optional[socket.socket] = None
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        sock.settimeout(timeout)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.sendto(msg.encode("utf-8"), ("239.255.255.250", 1900))
        end_time = time.time() + timeout
        while time.time() < end_time:
            try:
                data, addr = sock.recvfrom(1024)
            except socket.timeout:
                break
            response = data.decode("utf-8", errors="ignore").lower()
            if "ipbridge" in response or "philips hue" in response:
                ip = addr[0]
                if ip:
                    print(f"✅ Pont Hue détecté localement : {ip}", flush=True)
                    return ip
    except Exception:
        return None
    finally:
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass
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

    interactive = _is_interactive() and ALLOW_PROMPT
    ip_hint = env_ip or _load_ip_from_config_file()
    if not ip_hint:
        print("🔎 Découverte locale du pont Hue...", flush=True)
        ip_hint = _discover_bridge_locally()
    bridge_ip = ip_hint
    if not bridge_ip:
        bridge_ip = _discover_bridge_with_retry(allow_wait=not interactive)
    if not bridge_ip and ip_hint:
        bridge_ip = ip_hint
        print(f"ℹ️ Utilisation de l'IP Hue renseignée ({bridge_ip}).", flush=True)
    if not bridge_ip:
        raise RuntimeError(
            "Impossible de déterminer automatiquement l'IP du pont Hue. "
            "Définissez HUE_BRIDGE_IP et HUE_USERNAME (ou montez hue_config.json) "
            "puis relancez le service. Pour autoriser une saisie manuelle, définissez "
            "HUE_ALLOW_PROMPT=1 et exécutez dans un terminal interactif."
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
