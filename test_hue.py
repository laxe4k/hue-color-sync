#!/usr/bin/env python3
"""Test simple de connexion Hue"""

import requests
import sys

def test_hue_connection():
    print("🔧 Test de connexion Philips Hue", flush=True)
    
    hue_bridge_ip = "192.168.1.6"
    hue_username = "NokYvRWcoV8XBSpc9kAtHmNl6FzFNW99G8Yyypcm"
    
    try:
        # Test de récupération des lumières
        url = f"http://{hue_bridge_ip}/api/{hue_username}/lights"
        print(f"📡 Connexion à: {url}", flush=True)
        
        response = requests.get(url, timeout=5)
        print(f"📊 Status code: {response.status_code}", flush=True)
        
        if response.status_code == 200:
            lights = response.json()
            print(f"✅ {len(lights)} lumières trouvées:", flush=True)
            
            for light_id, light_info in lights.items():
                if isinstance(light_info, dict):
                    name = light_info.get('name', f'Lumière {light_id}')
                    state = light_info.get('state', {})
                    is_on = state.get('on', False)
                    status = "🟢 ON" if is_on else "🔴 OFF"
                    print(f"  - {name} (ID: {light_id}) {status}", flush=True)
            
            # Test de changement de couleur sur une lumière spécifique
            test_light_id = None
            for light_id, light_info in lights.items():
                if isinstance(light_info, dict):
                    name = light_info.get('name', '')
                    if 'chevet' in name.lower() or 'décoratrice' in name.lower():
                        test_light_id = light_id
                        break
            
            if test_light_id:
                print(f"🎨 Test de couleur sur lumière ID {test_light_id}...", flush=True)
                
                # Appliquer une couleur orange
                color_url = f"http://{hue_bridge_ip}/api/{hue_username}/lights/{test_light_id}/state"
                color_data = {
                    "on": True,
                    "xy": [0.5, 0.4],  # Orange
                    "bri": 254,
                    "transitiontime": 5
                }
                
                color_response = requests.put(color_url, json=color_data, timeout=5)
                if color_response.status_code == 200:
                    print("✅ Test de couleur réussi!", flush=True)
                else:
                    print(f"❌ Échec test couleur: {color_response.status_code}", flush=True)
            
        else:
            print(f"❌ Erreur: {response.status_code} - {response.text}", flush=True)
            
    except Exception as e:
        print(f"❌ Erreur de connexion: {e}", flush=True)

if __name__ == "__main__":
    test_hue_connection()
