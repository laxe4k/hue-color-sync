#!/usr/bin/env python3
"""Test simple de connexion Hue avec détection de type"""

import requests
import sys
import json
import os


def load_config():
    """Charge l'IP et le token depuis hue_config.json"""
    try:
        with open("hue_config.json", "r") as f:
            config = json.load(f)
        return config["hue_bridge_ip"], config["hue_username"]
    except Exception as e:
        print(f"❌ Erreur chargement de hue_config.json : {e}", flush=True)
        sys.exit(1)


def test_hue_connection():
    print("🔧 Test de connexion Philips Hue", flush=True)

    hue_bridge_ip, hue_username = load_config()

    try:
        url = f"http://{hue_bridge_ip}/api/{hue_username}/lights"
        print(f"📡 Connexion à : {url}", flush=True)

        response = requests.get(url, timeout=5)
        print(f"📊 Status code : {response.status_code}", flush=True)

        if response.status_code == 200:
            lights = response.json()
            print(f"✅ {len(lights)} appareil(s) trouvés :", flush=True)

            for light_id, light_info in lights.items():
                if not isinstance(light_info, dict):
                    continue

                name = light_info.get("name", f"Lumière {light_id}")
                state = light_info.get("state", {})
                type_ = light_info.get("type", "Inconnu")
                is_on = state.get("on", False)

                if "plug" in type_.lower() or "on/off" in type_.lower():
                    tag = "#prise"
                else:
                    tag = "#lumière"

                status = "🟢 ON" if is_on else "🔴 OFF"
                print(
                    f"  - {name} (ID: {light_id}) {status} [{type_}] {tag}", flush=True
                )

            # Sélection automatique d’une lumière à tester
            test_light_id = None
            for light_id, light_info in lights.items():
                name = light_info.get("name", "").lower()
                type_ = light_info.get("type", "").lower()
                if ("chevet" in name or "décoratrice" in name) and "plug" not in type_:
                    test_light_id = light_id
                    break

            if test_light_id:
                print(
                    f"\n🎨 Test de couleur sur lumière ID {test_light_id}...",
                    flush=True,
                )
                color_url = f"http://{hue_bridge_ip}/api/{hue_username}/lights/{test_light_id}/state"
                color_data = {
                    "on": True,
                    "xy": [0.5, 0.4],  # Orange
                    "bri": 254,
                    "transitiontime": 5,
                }
                color_response = requests.put(color_url, json=color_data, timeout=5)
                if color_response.status_code == 200:
                    print("✅ Test de couleur réussi !", flush=True)
                else:
                    print(
                        f"❌ Échec test couleur : {color_response.status_code}",
                        flush=True,
                    )

        else:
            print(f"❌ Erreur : {response.status_code} - {response.text}", flush=True)

    except Exception as e:
        print(f"❌ Erreur de connexion : {e}", flush=True)


if __name__ == "__main__":
    test_hue_connection()
