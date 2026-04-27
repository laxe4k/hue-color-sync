#!/usr/bin/env python3
"""
Script Hue Color Sync - Mode NORMAL : 2 lumières + scène pause
"""

import os
import sys
import json
import requests
import urllib3
import time

# Désactiver les warnings SSL pour le certificat auto-signé du Hue Bridge
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


class HueColorSyncAPI:
    def __init__(self):
        self.HUE_IP, self.HUE_USERNAME = self.load_config()
        self.is_bridge_pro = False
        self.bridge_model = "unknown"
        self.scheme = "http"  # Sera mis à jour par verify_bridge_connection
        env_names = os.getenv("HUE_LIGHT_NAMES", "")
        raw_scene = os.getenv("HUE_SCENE_NAME")
        if raw_scene is None:
            self.HUE_SCENE_NAME = "streaming"
        else:
            self.HUE_SCENE_NAME = raw_scene.strip() or None
        self.TARGET_LIGHT_NAMES = [n.strip() for n in env_names.split(",") if n.strip()]
        self.BRIGHTNESS = max(0.0, min(100.0, float(os.getenv("HUE_BRIGHTNESS", "100"))))
        if not self.TARGET_LIGHT_NAMES:
            sys.exit(
                "❌ Aucune lumière cible définie. Ajoutez HUE_LIGHT_NAMES dans l'environnement."
            )
        self.verify_bridge_connection()
        self.TARGET_LIGHT_IDS = self.get_light_ids_from_names(self.TARGET_LIGHT_NAMES)
        self.API_URL = os.getenv("API_URL", "http://192.168.1.9:8765/infos")
        self.last_color = None

    def load_config(self):
        """Charge la config depuis env ou fichier - PAS d'auto-config ici"""
        # 1) Variables d'environnement
        ip = os.getenv("HUE_BRIDGE_IP")
        user = os.getenv("HUE_USERNAME")
        if ip and user:
            return ip, user

        # 2) Fichier de config (chemin via HUE_CONFIG_FILE, ou fallback relatif)
        config_file = os.getenv("HUE_CONFIG_FILE", "config/hue_config.json")
        try:
            with open(config_file, "r") as f:
                data = json.load(f)
            ip = data.get("hue_bridge_ip")
            user = data.get("hue_username")
            if ip and user:
                return ip, user
        except Exception:
            pass

        # 3) Erreur si rien trouvé
        raise RuntimeError("Configuration Hue introuvable")

    def verify_bridge_connection(self):
        # Essayer HTTP puis HTTPS
        for scheme in ["http", "https"]:
            try:
                url = f"{scheme}://{self.HUE_IP}/api/{self.HUE_USERNAME}/config"
                r = requests.get(url, timeout=5, verify=False)
                if r.status_code == 200:
                    config = r.json()
                    self.bridge_model = config.get("modelid", "unknown")
                    self.scheme = scheme
                    # BSB002 = Bridge Pro, BSB003 = Bridge v3 (aussi pro)
                    self.is_bridge_pro = self.bridge_model in ["BSB002", "BSB003"]
                    # API v2 requiert HTTPS pour les PUT
                    if self.is_bridge_pro:
                        self.scheme = "https"
                        print(
                            f"✅ Hue Bridge Pro détecté (modèle: {self.bridge_model}, HTTPS pour API v2)",
                            flush=True,
                        )
                    else:
                        print(
                            f"✅ Hue Bridge Standard détecté (modèle: {self.bridge_model}, {scheme.upper()})",
                            flush=True,
                        )
                    return
            except Exception:
                continue
        raise Exception("Impossible de se connecter au pont Hue")

    def get_light_ids_from_names(self, names):
        try:
            # Essayer d'abord l'API v2 pour Bridge Pro
            if self.is_bridge_pro:
                url_v2 = f"{self.scheme}://{self.HUE_IP}/clip/v2/resource/light"
                headers = {"hue-application-key": self.HUE_USERNAME}
                try:
                    response = requests.get(
                        url_v2, headers=headers, timeout=5, verify=False
                    )
                    if response.status_code == 200:
                        lights_data = response.json()
                        if "data" in lights_data:
                            light_ids = []
                            for light in lights_data["data"]:
                                light_name = (
                                    light.get("metadata", {})
                                    .get("name", "")
                                    .strip()
                                    .lower()
                                )
                                if light_name in [n.strip().lower() for n in names]:
                                    # Pour API v2, on garde l'ID complet
                                    light_ids.append(light.get("id"))
                            if light_ids:
                                print(
                                    f"✅ Lumières trouvées via API v2: {len(light_ids)}",
                                    flush=True,
                                )
                                return light_ids
                except Exception as e_v2:
                    print(f"⚠️ API v2 échouée, tentative API v1: {e_v2}", flush=True)

            # Fallback sur API v1 (bridge standard ou si v2 échoue)
            url = f"{self.scheme}://{self.HUE_IP}/api/{self.HUE_USERNAME}/lights"
            response = requests.get(url, timeout=5, verify=False)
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
            # Essayer d'abord l'API v2 pour Bridge Pro
            if self.is_bridge_pro:
                url_v2 = f"{self.scheme}://{self.HUE_IP}/clip/v2/resource/scene"
                headers = {"hue-application-key": self.HUE_USERNAME}
                try:
                    res = requests.get(url_v2, headers=headers, timeout=5, verify=False)
                    if res.status_code == 200:
                        scenes_data = res.json()
                        if "data" in scenes_data:
                            for scene in scenes_data["data"]:
                                scene_name = (
                                    scene.get("metadata", {})
                                    .get("name", "")
                                    .strip()
                                    .lower()
                                )
                                if scene_name == name.strip().lower():
                                    scene_id = scene.get("id")
                                    group_id = scene.get("group", {}).get("rid", "0")
                                    return scene_id, group_id
                except Exception:
                    pass

            # Fallback API v1
            url = f"{self.scheme}://{self.HUE_IP}/api/{self.HUE_USERNAME}/scenes"
            res = requests.get(url, timeout=5, verify=False)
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
            # Essayer d'abord l'API v2 pour Bridge Pro
            if self.is_bridge_pro:
                url_v2 = (
                    f"{self.scheme}://{self.HUE_IP}/clip/v2/resource/scene/{scene_id}"
                )
                headers = {"hue-application-key": self.HUE_USERNAME}
                try:
                    res = requests.put(
                        url_v2,
                        headers=headers,
                        json={"recall": {"action": "active"}},
                        timeout=5,
                        verify=False,
                    )
                    if res.status_code in [200, 207]:
                        print(f"🌙 Scène activée (API v2): {scene_id}", flush=True)
                        return
                except Exception:
                    pass

            # Fallback API v1
            url = f"{self.scheme}://{self.HUE_IP}/api/{self.HUE_USERNAME}/groups/{group_id}/action"
            res = requests.put(url, json={"scene": scene_id}, timeout=5, verify=False)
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
                # Essayer d'abord l'API v2 pour Bridge Pro
                if self.is_bridge_pro:
                    url_v2 = f"{self.scheme}://{self.HUE_IP}/clip/v2/resource/light/{light_id}"
                    headers = {"hue-application-key": self.HUE_USERNAME}
                    data_v2 = {
                        "on": {"on": True},
                        "color": {"xy": {"x": x, "y": y}},
                        "dimming": {"brightness": self.BRIGHTNESS},
                        "dynamics": {"duration": 1000},  # 1 seconde en ms
                    }
                    try:
                        res = requests.put(
                            url_v2,
                            headers=headers,
                            json=data_v2,
                            timeout=5,
                            verify=False,
                        )
                        if res.status_code in [200, 207]:
                            continue
                    except Exception:
                        pass

                # Fallback API v1
                url = f"{self.scheme}://{self.HUE_IP}/api/{self.HUE_USERNAME}/lights/{light_id}/state"
                data = {"on": True, "xy": [x, y], "bri": max(1, round(self.BRIGHTNESS / 100 * 254)), "transitiontime": 10}
                requests.put(url, json=data, timeout=5, verify=False)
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
