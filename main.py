#!/usr/bin/env python3
import os
import sys
import time
import json
import requests
import urllib3
from dotenv import load_dotenv

# Désactiver les warnings SSL pour le certificat auto-signé du Hue Bridge
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
from models.runner_normal import HueColorSyncAPI as NormalSync
from models.runner_pause import HueColorSyncAPI as PauseSync

load_dotenv()

HA_URL = os.getenv("HA_URL")
HA_TOKEN = os.getenv("HA_TOKEN")
API_URL = os.getenv("API_URL", "http://192.168.1.9:8765/infos")

HEADERS = {
    "Authorization": f"Bearer {HA_TOKEN}",
    "Content-Type": "application/json",
}

ENTITY_SYNC = "input_boolean.spotify_color_sync"
ENTITY_PAUSE = "input_boolean.spotify_color_sync_pause"

last_track_id = None
warned_no_mode = False  # ⚠️ Ne pas spammer "aucun mode actif"

# Session HTTP partagée et cache d'infos pour 1s
SESSION = requests.Session()
_INFOS_CACHE_DATA = {}
_INFOS_CACHE_TS = 0.0
_INFOS_TTL = 1.0  # secondes


# === FONCTIONS AUTO-CONFIGURATION ===
def find_hue_bridge():
    """Recherche automatique du pont Hue"""
    try:
        response = requests.get("https://discovery.meethue.com/", timeout=10)
        if response.status_code == 200:
            bridges = response.json()
            if bridges:
                return bridges[0]["internalipaddress"]
    except Exception:
        pass
    return None


def detect_bridge_type(bridge_ip):
    """Détecte si c'est un Bridge Pro ou Standard"""
    # Essayer d'abord HTTP, puis HTTPS (Bridge Pro utilise HTTPS avec cert auto-signé)
    for scheme in ["http", "https"]:
        try:
            response = requests.get(
                f"{scheme}://{bridge_ip}/api/config", timeout=5, verify=False
            )
            if response.status_code == 200:
                config = response.json()
                model_id = config.get("modelid", "")
                print(
                    f"🔍 Model ID détecté: {model_id} (via {scheme.upper()})",
                    flush=True,
                )
                # BSB002 = Bridge Pro, BSB003 = Bridge v3 (aussi pro)
                if model_id in ["BSB002", "BSB003"]:
                    return True, scheme
                return False, scheme
        except Exception as e:
            if scheme == "https":
                print(f"⚠️ Erreur détection type: {e}", flush=True)
            continue

    # Essayer API v2 pour détecter Bridge Pro
    for scheme in ["http", "https"]:
        try:
            response = requests.get(
                f"{scheme}://{bridge_ip}/clip/v2/resource", timeout=5, verify=False
            )
            if response.status_code == 401:
                print(
                    f"🔍 API v2 détectée -> Bridge Pro (via {scheme.upper()})",
                    flush=True,
                )
                return True, scheme
        except Exception:
            continue

    return False, "http"


def create_hue_user(bridge_ip, is_bridge_pro, scheme="http"):
    """Crée un utilisateur sur le pont Hue"""
    print(f"\n🔗 Connexion au pont Hue: {bridge_ip}", flush=True)
    print("⚠️  Appuyez sur le bouton du pont Hue MAINTENANT (30 sec)...", flush=True)

    data: dict = {"devicetype": "spotify_color_sync#main"}
    if is_bridge_pro:
        data["generateclientkey"] = True
        print("🔧 Mode Bridge Pro activé", flush=True)

    # Essayer les deux schémas si l'un échoue
    schemes_to_try = [scheme, "https" if scheme == "http" else "http"]

    for attempt in range(30):
        for current_scheme in schemes_to_try:
            try:
                url = f"{current_scheme}://{bridge_ip}/api"
                response = requests.post(url, json=data, timeout=5, verify=False)
                result = response.json()

                if attempt == 0 or attempt % 10 == 0:
                    print(
                        f"🔍 Réponse API ({current_scheme.upper()}, tentative {attempt+1}): {result}",
                        flush=True,
                    )

                if isinstance(result, list) and len(result) > 0:
                    if "success" in result[0]:
                        username = result[0]["success"]["username"]
                        print(f"✅ Utilisateur créé: {username}", flush=True)
                        return username
                    elif result[0].get("error", {}).get("type") == 101:
                        # Bouton non pressé - c'est normal, on attend
                        if attempt % 5 == 0:
                            print(
                                f"⏳ En attente du bouton... ({attempt+1}/30)",
                                flush=True,
                            )
                        break  # Sortir de la boucle schemes_to_try
                    else:
                        error_type = result[0].get("error", {}).get("type")
                        error_desc = result[0].get("error", {}).get("description")
                        if error_type == 4 and "method" in str(error_desc):
                            # Mauvaise méthode HTTP - essayer l'autre schéma
                            continue
                        if attempt % 10 == 0:
                            print(f"⚠️ Erreur {error_type}: {error_desc}", flush=True)
                        break
            except Exception as e:
                if attempt % 10 == 0:
                    print(f"⚠️ Exception ({current_scheme}): {e}", flush=True)
                continue
        time.sleep(1)

    print("⏰ Timeout : Bouton non pressé", flush=True)
    return None


def auto_configure_hue():
    """Auto-configuration complète du Hue Bridge"""
    print(
        "🔧 Aucune configuration trouvée, lancement de l'auto-configuration...",
        flush=True,
    )

    # Trouver le bridge
    bridge_ip = os.getenv("HUE_BRIDGE_IP")
    if not bridge_ip:
        print("🔍 Recherche du pont Hue...", flush=True)
        bridge_ip = find_hue_bridge()
        if not bridge_ip:
            print(
                "❌ Pont Hue introuvable. Définissez HUE_BRIDGE_IP manuellement.",
                flush=True,
            )
            return None, None
        print(f"✅ Pont trouvé : {bridge_ip}", flush=True)

    # Détecter le type
    is_bridge_pro, scheme = detect_bridge_type(bridge_ip)
    if is_bridge_pro:
        print("🔍 Bridge Pro détecté", flush=True)
    else:
        print("🔍 Bridge Standard détecté", flush=True)

    # Créer l'utilisateur
    username = create_hue_user(bridge_ip, is_bridge_pro, scheme)
    if not username:
        print("❌ Impossible de créer l'utilisateur Hue", flush=True)
        return None, None

    # Sauvegarder la config
    try:
        config = {"hue_bridge_ip": bridge_ip, "hue_username": username}
        config_file = os.getenv("HUE_CONFIG_FILE", "config/hue_config.json")
        os.makedirs(os.path.dirname(os.path.abspath(config_file)), exist_ok=True)
        with open(config_file, "w") as f:
            json.dump(config, f, indent=2)
        print(f"💾 Configuration sauvegardée dans {config_file}", flush=True)
    except Exception as e:
        print(f"⚠️ Erreur sauvegarde : {e}", flush=True)

    return bridge_ip, username


def get_boolean_state(entity_id):
    try:
        res = SESSION.get(
            f"{HA_URL}/api/states/{entity_id}", headers=HEADERS, timeout=5
        )
        if res.status_code == 200:
            return res.json().get("state") == "on"
    except Exception:
        pass
    return False


def get_infos():
    """Retourne toujours un dict (peut être vide en cas d'erreur)."""
    global _INFOS_CACHE_DATA, _INFOS_CACHE_TS
    now = time.monotonic()
    if now - _INFOS_CACHE_TS < _INFOS_TTL:
        return _INFOS_CACHE_DATA if isinstance(_INFOS_CACHE_DATA, dict) else {}
    try:
        res = SESSION.get(API_URL, timeout=5)
        if res.status_code == 200:
            try:
                data = res.json()
                if isinstance(data, dict):
                    _INFOS_CACHE_DATA = data
                    _INFOS_CACHE_TS = now
                    return _INFOS_CACHE_DATA
            except Exception:
                pass
    except Exception:
        pass
    return {}


def main():
    global last_track_id, warned_no_mode

    print("▶️ Boucle principale Hue Color Sync", flush=True)

    # Initialisation des APIs au démarrage
    print("🔧 Initialisation Hue Bridge...", flush=True)
    try:
        normal_api = NormalSync()
        pause_api = PauseSync()
        print("✅ Configuration Hue chargée", flush=True)
    except RuntimeError:
        # Configuration introuvable -> auto-config
        bridge_ip, username = auto_configure_hue()
        if not bridge_ip or not username:
            print("❌ Configuration Hue impossible", flush=True)
            sys.exit(1)

        # Définir les variables d'environnement pour cette session
        os.environ["HUE_BRIDGE_IP"] = bridge_ip
        os.environ["HUE_USERNAME"] = username

        # Réessayer l'initialisation
        try:
            normal_api = NormalSync()
            pause_api = PauseSync()
            print("✅ Configuration Hue chargée", flush=True)
        except Exception as e:
            print(f"❌ Erreur initialisation après config: {e}", flush=True)
            sys.exit(1)
    except Exception as e:
        print(f"❌ Erreur initialisation: {e}", flush=True)
        sys.exit(1)

    while True:
        # 1) Lire les états HA d'abord
        pause_mode = get_boolean_state(ENTITY_PAUSE)
        normal_mode = get_boolean_state(ENTITY_SYNC)

        # 2) Si aucun mode actif, ne pas appeler l'API couleur
        if not pause_mode and not normal_mode:
            if not warned_no_mode:
                print("⚠️ Aucun mode actif", flush=True)
                warned_no_mode = True
            time.sleep(1)
            continue

        # Au moins un mode est actif → on peut lire l'API (max 1 fois par seconde via cache)
        warned_no_mode = False
        infos = get_infos()
        if not isinstance(infos, dict):
            infos = {}

        try:
            track_payload = infos.get("track", {})
        except AttributeError:
            track_payload = {}

        if not isinstance(track_payload, dict):
            track_payload = {}

        is_playing = track_payload.get("is_playing", False)
        track_id = track_payload.get("id")

        if is_playing:
            if pause_mode and pause_api:
                try:
                    pause_api.sync_with_infos(infos)
                except Exception:
                    pass
            elif normal_mode and normal_api:
                try:
                    normal_api.sync_with_infos(infos)
                except Exception:
                    pass
            last_track_id = track_id
        else:
            # Musique en pause
            if pause_mode and pause_api:
                # Rafraîchissement continu de la couleur en mode PAUSE
                if last_track_id != "__PAUSED__":
                    print(
                        "⏸ Musique en pause – mode PAUSE (rafraîchissement continu)",
                        flush=True,
                    )
                    last_track_id = "__PAUSED__"
                try:
                    pause_api.sync_with_infos(infos)
                except Exception:
                    pass
            elif normal_mode and normal_api:
                # Mode NORMAL: activer la scène une seule fois à l'entrée en pause
                if last_track_id != "__PAUSED__":
                    scene_name = normal_api.HUE_SCENE_NAME
                    if scene_name:
                        print(
                            f"⏸ Musique en pause – activation de la scène '{scene_name}'",
                            flush=True,
                        )
                    else:
                        print(
                            "⏸ Musique en pause – aucune scène par défaut configurée",
                            flush=True,
                        )
                    try:
                        normal_api.activate_streaming_scene()
                    except Exception:
                        pass
                    last_track_id = "__PAUSED__"
            # Sinon: couvert par le gating en amont

        time.sleep(1)


if __name__ == "__main__":
    main()
