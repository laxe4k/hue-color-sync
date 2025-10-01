#!/usr/bin/env python3
import os
import sys
import time
import requests
from dotenv import load_dotenv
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

    normal_api = None
    pause_api = None

    while True:
        # 1) Lire les états HA d'abord
        pause_mode = get_boolean_state(ENTITY_PAUSE)
        normal_mode = get_boolean_state(ENTITY_SYNC)

        # 1 bis) Instanciation paresseuse des modes actifs uniquement
        if pause_mode and pause_api is None:
            try:
                pause_api = PauseSync()
            except Exception as exc:
                print(
                    f"❌ Initialisation du mode PAUSE impossible: {exc}",
                    flush=True,
                )
                pause_api = None
        if normal_mode and normal_api is None:
            try:
                normal_api = NormalSync()
            except Exception as exc:
                print(
                    f"❌ Initialisation du mode NORMAL impossible: {exc}",
                    flush=True,
                )
                normal_api = None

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
