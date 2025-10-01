#!/usr/bin/env python3
"""
Script Hue Color Sync - Mode NORMAL : 2 lumières + scène pause
"""

import os
import sys
import json
import requests
import time
from pathlib import Path

try:
    from models.auto_config import auto_configure as interactive_auto_config
except ImportError:  # pragma: no cover - exécution directe du script
    from auto_config import auto_configure as interactive_auto_config


class HueColorSyncAPI:
    def __init__(self):
        self.HUE_IP, self.HUE_USERNAME = self.load_or_create_config()
        env_names = os.getenv("HUE_LIGHT_NAMES", "")
        raw_scene = os.getenv("HUE_SCENE_NAME")
        if raw_scene is None:
            self.HUE_SCENE_NAME = "streaming"
        else:
            self.HUE_SCENE_NAME = raw_scene.strip() or None
        self.TARGET_LIGHT_NAMES = [n.strip() for n in env_names.split(",") if n.strip()]
        if not self.TARGET_LIGHT_NAMES:
            sys.exit(
                "❌ Aucune lumière cible définie. Ajoutez HUE_LIGHT_NAMES dans l'environnement."
            )
        self.TARGET_LIGHT_IDS = self.get_light_ids_from_names(self.TARGET_LIGHT_NAMES)
        self.API_URL = os.getenv("API_URL", "http://192.168.1.9:8765/infos")
        self.verify_bridge_connection()
        self.last_color = None

    # --- Gestion robuste de la configuration Hue ---
    def _config_root(self) -> Path:
        return Path(os.getenv("HUE_CONFIG_ROOT", "/config"))

    def _resolve_config_path(self, raw_path: str) -> Path:
        p = Path(raw_path)
        # Si chemin absolu, on le respecte tel quel
        if p.is_absolute():
            return p
        # Sinon, base par défaut : /config (surchageable via HUE_CONFIG_ROOT)
        root = Path(os.getenv("HUE_CONFIG_ROOT", "/config"))
        return (root / p).resolve()

    def _config_path(self):
        """Chemin cible depuis l'env ou défaut local (toujours dans le projet par défaut)."""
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
        cfg = None
        cfg_path = self._config_path()
        cfg_dir = os.path.dirname(cfg_path)
        if cfg_dir and not os.path.exists(cfg_dir):
            os.makedirs(cfg_dir, exist_ok=True)

        # 1) Si le fichier indiqué existe, le lire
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

        # 2) Variables d'environnement directes
        env_cfg = self._env_config()
        if env_cfg:
            return env_cfg

        # 3) Fichier local de secours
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

        # 4) Auto-config (interaction). À l'enregistrement, éviter d'écrire dans un dossier inexistant
        ip, user = self.auto_configure()

        # Toujours respecter le chemin cible (création du dossier si besoin)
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
        """Compat: utilise le chemin calculé mais bascule en local si dossier manquant."""
        path = self._config_path()
        cfg_dir = os.path.dirname(path)
        if cfg_dir and not os.path.exists(cfg_dir):
            os.makedirs(cfg_dir, exist_ok=True)
        self._save_config_to_path(path, ip, username)

    def auto_configure(self):
        return interactive_auto_config("NORMAL")

    def verify_bridge_connection(self):
        try:
            url = f"http://{self.HUE_IP}/api/{self.HUE_USERNAME}/config"
            r = requests.get(url, timeout=5)
            if r.status_code != 200:
                raise Exception(f"Code HTTP: {r.status_code}")
        except Exception as e:
            sys.exit(f"❌ Connexion au pont Hue impossible: {e}")

    def get_light_ids_from_names(self, names):
        try:
            url = f"http://{self.HUE_IP}/api/{self.HUE_USERNAME}/lights"
            response = requests.get(url, timeout=5)
            response.raise_for_status()
            lights = response.json()
            return [
                light_id
                for light_id, data in lights.items()
                if data.get("name", "").strip().lower()
                in [n.strip().lower() for n in names]
            ]
        except Exception as e:
            sys.exit(f"❌ Erreur récupération des IDs depuis les noms : {e}")

    def get_scene_id_by_name(self, name):
        try:
            url = f"http://{self.HUE_IP}/api/{self.HUE_USERNAME}/scenes"
            res = requests.get(url, timeout=5)
            if res.status_code == 200:
                scenes = res.json()
                for scene_id, scene_data in scenes.items():
                    if (
                        scene_data.get("name", "").strip().lower()
                        == name.strip().lower()
                    ):
                        return scene_id, scene_data.get("group", "0")
        except:
            pass
        return None, None

    def activate_scene(self, group_id, scene_id):
        try:
            url = (
                f"http://{self.HUE_IP}/api/{self.HUE_USERNAME}/groups/{group_id}/action"
            )
            res = requests.put(url, json={"scene": scene_id}, timeout=5)
            if res.status_code == 200:
                print(f"🌙 Scène activée : {scene_id} (groupe {group_id})", flush=True)
        except:
            pass

    def activate_streaming_scene(self):
        scene_name = getattr(self, "HUE_SCENE_NAME", None)
        if not scene_name:
            print(
                "ℹ️ Aucune scène par défaut configurée ; aucune activation.", flush=True
            )
            return
        print(f"💡 Activation de la scène '{scene_name}' (mode NORMAL)", flush=True)
        scene_id, group_id = self.get_scene_id_by_name(scene_name)
        if scene_id and group_id:
            self.activate_scene(group_id, scene_id)
        else:
            print(f"⚠️ Scène '{scene_name}' introuvable", flush=True)

    def get_spotify_data(self):
        try:
            r = requests.get(self.API_URL, timeout=10)
            if r.status_code == 200:
                d = r.json()
                if d.get("status") == "success":
                    return d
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
        data = self.get_spotify_data()
        if not data:
            return

        color = data.get("color")
        if color:
            rgb = (color["r"], color["g"], color["b"])
            if rgb != self.last_color:
                print(f"🎨 Mode NORMAL → Couleur Spotify : {rgb}", flush=True)
            self.last_color = rgb
            self.apply_to_lights(rgb)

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
        """Applique la couleur fournie par main sans requêter l’API couleur."""
        rgb = self._extract_rgb_from_infos(infos)
        if not rgb:
            return
        try:
            # Toujours appliquer pour garantir que les lumières se rallument (on=True),
            # même si la couleur n'a pas changé. On limite juste le log.
            if getattr(self, "last_color", None) != rgb:
                print(f"🎨 Mode NORMAL → Couleur Spotify : {rgb}", flush=True)
            self.apply_to_lights(rgb)
            self.last_color = rgb
        except Exception:
            pass


def main():
    print("=" * 55)
    print("🎵 HUE COLOR SYNC - MODE NORMAL")
    print("=" * 55)
    try:
        hue = HueColorSyncAPI()
        hue.sync()
    except Exception as e:
        print(f"❌ ERREUR GLOBALE: {e}", flush=True)


if __name__ == "__main__":
    main()
