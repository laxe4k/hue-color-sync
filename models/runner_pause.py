#!/usr/bin/env python3
"""
Script Hue Color Sync - Mode PAUSE : applique couleur API sur TOUTES les lumières (hors prises)
"""

import requests
import sys
import json
import time
import os
from pathlib import Path

try:
    from models.auto_config import auto_configure as interactive_auto_config
except ImportError:  # pragma: no cover - exécution directe du script
    from auto_config import auto_configure as interactive_auto_config


class HueColorSyncAPI:
    def __init__(self):
        self.HUE_IP, self.HUE_USERNAME = self.load_or_create_config()
        self.API_URL = os.getenv("API_URL", "http://192.168.1.9:8765/infos")
        self.verify_bridge_connection()
        self.TARGET_LIGHT_IDS = self.get_all_light_ids_excluding_plugs()
        self.last_color = None  # Pour éviter les logs inutiles

    # --- Gestion robuste de la configuration Hue ---
    def _config_root(self) -> Path:
        env_root = os.getenv("HUE_CONFIG_ROOT")
        if env_root:
            return Path(env_root).expanduser().resolve()
        return Path(__file__).resolve().parent.parent

    def _resolve_config_path(self, raw_path: str) -> Path:
        path = Path(raw_path)
        root = self._config_root()

        if path.drive and not path.root in ("/", "\\"):
            return path.resolve()

        if path.is_absolute() and not path.drive:
            path = Path(*path.parts[1:])

        return (root / path).resolve()

    def _config_path(self):
        raw_path = os.getenv("HUE_CONFIG_FILE")
        if raw_path:
            return str(self._resolve_config_path(raw_path))
        return str(self._resolve_config_path("hue_config.json"))

    def _local_config_path(self):
        return str(self._resolve_config_path("hue_config.json"))

    def _env_config(self):
        ip = os.getenv("HUE_BRIDGE_IP")
        user = os.getenv("HUE_USERNAME")
        if ip and user:
            return ip, user
        return None

    def load_or_create_config(self):
        cfg_path = self._config_path()
        cfg_dir = os.path.dirname(cfg_path)
        if cfg_dir and not os.path.exists(cfg_dir):
            os.makedirs(cfg_dir, exist_ok=True)

        # 1) Lire chemin déclaré s'il existe
        try:
            if os.path.exists(cfg_path):
                with open(cfg_path, "r") as f:
                    data = json.load(f)
                ip = data.get("hue_bridge_ip")
                user = data.get("hue_username")
                if ip and user:
                    return ip, user
        except Exception:
            pass

        # 2) Env direct
        env_cfg = self._env_config()
        if env_cfg:
            return env_cfg

        # 3) Fichier local
        local_path = self._local_config_path()
        if os.path.exists(local_path):
            try:
                with open(local_path, "r") as f:
                    data = json.load(f)
                ip = data.get("hue_bridge_ip")
                user = data.get("hue_username")
                if ip and user:
                    return ip, user
            except Exception:
                pass

        # 4) Auto-config + sauvegarde sûre
        ip, user = self.auto_configure()
        self._save_config_to_path(cfg_path, ip, user)
        return ip, user

    def _save_config_to_path(self, path, ip, username):
        try:
            d = os.path.dirname(path)
            if d and not os.path.exists(d):
                os.makedirs(d, exist_ok=True)
            with open(path, "w") as f:
                json.dump({"hue_bridge_ip": ip, "hue_username": username}, f, indent=2)
        except Exception as e:
            print(f"⚠️ Impossible d'enregistrer la config dans {path}: {e}", flush=True)

    def save_config(self, ip, username):
        path = self._config_path()
        cfg_dir = os.path.dirname(path)
        if cfg_dir and not os.path.exists(cfg_dir):
            os.makedirs(cfg_dir, exist_ok=True)
        self._save_config_to_path(path, ip, username)

    def auto_configure(self):
        return interactive_auto_config("PAUSE")

    def verify_bridge_connection(self):
        try:
            url = f"http://{self.HUE_IP}/api/{self.HUE_USERNAME}/config"
            r = requests.get(url, timeout=5)
            if r.status_code != 200:
                raise Exception(f"Code HTTP: {r.status_code}")
        except Exception as e:
            sys.exit(f"❌ Connexion au pont Hue impossible: {e}")

    def get_all_light_ids_excluding_plugs(self):
        try:
            url = f"http://{self.HUE_IP}/api/{self.HUE_USERNAME}/lights"
            r = requests.get(url, timeout=5)
            r.raise_for_status()
            lights = r.json()
            return [
                light_id
                for light_id, info in lights.items()
                if "plug" not in info.get("type", "").lower()
                and "on/off" not in info.get("type", "").lower()
            ]
        except Exception as e:
            sys.exit(f"❌ Erreur récupération lumières: {e}")

    def get_spotify_color_from_api(self):
        try:
            r = requests.get(self.API_URL, timeout=10)
            if r.status_code == 200:
                d = r.json()
                if d.get("status") == "success":
                    return (d["color"]["r"], d["color"]["g"], d["color"]["b"])
        except:
            pass
        return None

    def rgb_to_hue_xy(self, r, g, b):
        r, g, b = [v / 255.0 for v in (r, g, b)]

        def gamma(c):
            return pow((c + 0.055) / 1.055, 2.4) if c > 0.04045 else c / 12.92

        r, g, b = gamma(r), gamma(g), gamma(b)
        X = r * 0.6645 + g * 0.1543 + b * 0.1620
        Y = r * 0.2839 + g * 0.6684 + b * 0.0477
        Z = r * 0.0001 + g * 0.0723 + b * 0.9860
        total = X + Y + Z
        return (
            (round(X / total, 4), round(Y / total, 4))
            if total > 0
            else (0.3127, 0.3290)
        )

    def apply_to_lights(self, rgb):
        x, y = self.rgb_to_hue_xy(*rgb)
        for light_id in self.TARGET_LIGHT_IDS:
            try:
                url = f"http://{self.HUE_IP}/api/{self.HUE_USERNAME}/lights/{light_id}/state"
                data = {"on": True, "xy": [x, y], "bri": 254, "transitiontime": 10}
                requests.put(url, json=data, timeout=5)
            except:
                pass

    def sync(self):
        color = self.get_spotify_color_from_api()
        if color:
            if color != self.last_color:
                print(f"🎨 Mode PAUSE → Couleur Spotify : {color}", flush=True)
            self.last_color = color
            self.apply_to_lights(color)

    def sync_static_pause_color(self):
        """Appel unique pour appliquer la couleur actuelle une seule fois (quand musique en pause)"""
        color = self.get_spotify_color_from_api()
        if color:
            print(f"🎨 Mode PAUSE → Couleur Spotify : {color} (pause)", flush=True)
            self.apply_to_lights(color)

    def _extract_rgb_from_infos(self, infos):
        try:
            c = (infos or {}).get("color") or (infos or {}).get("track", {}).get(
                "color"
            )
            if not isinstance(c, dict):
                return None
            r, g, b = c.get("r"), c.get("g"), c.get("b")
            if r is None or g is None or b is None:
                return None
            return int(r), int(g), int(b)
        except Exception:
            return None

    def sync_with_infos(self, infos):
        rgb = self._extract_rgb_from_infos(infos)
        if not rgb:
            return
        try:
            # Toujours appliquer pour rallumer si éteint; limiter le log.
            if getattr(self, "last_color", None) != rgb:
                print(f"🎨 Mode PAUSE → Couleur Spotify : {rgb}", flush=True)
            self.apply_to_lights(rgb)
            self.last_color = rgb
        except Exception:
            pass
