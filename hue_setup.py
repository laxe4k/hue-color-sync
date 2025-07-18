#!/usr/bin/env python3
"""
Script de configuration pour Philips Hue
Aide à configurer l'accès à l'API Philips Hue
"""

import requests
import json
import time

def find_hue_bridge():
    """Recherche automatique du pont Hue sur le réseau"""
    print("🔍 Recherche du pont Philips Hue...")
    
    try:
        # Utiliser le service de découverte Philips
        response = requests.get("https://discovery.meethue.com/", timeout=10)
        response.raise_for_status()
        
        bridges = response.json()
        if bridges:
            print(f"✅ Pont(s) Hue trouvé(s):")
            for i, bridge in enumerate(bridges):
                print(f"  {i+1}. IP: {bridge['internalipaddress']}")
            return bridges[0]['internalipaddress']
        else:
            print("❌ Aucun pont Hue trouvé via le service de découverte")
            return None
            
    except Exception as e:
        print(f"❌ Erreur lors de la recherche: {e}")
        return None

def create_hue_user(bridge_ip):
    """
    Crée un nouvel utilisateur pour l'API Hue
    
    Args:
        bridge_ip (str): Adresse IP du pont Hue
        
    Returns:
        str: Nom d'utilisateur généré ou None en cas d'échec
    """
    print(f"\n🔗 Connexion au pont Hue: {bridge_ip}")
    print("⚠️  IMPORTANT: Appuyez sur le bouton du pont Hue MAINTENANT!")
    print("    Vous avez 30 secondes pour appuyer sur le bouton...")
    
    url = f"http://{bridge_ip}/api"
    data = {"devicetype": "spotify_color_sync#script"}
    
    # Essayer pendant 30 secondes
    for attempt in range(30):
        try:
            response = requests.post(url, json=data, timeout=5)
            response.raise_for_status()
            
            result = response.json()
            if result and isinstance(result, list):
                first_result = result[0]
                
                if "success" in first_result:
                    username = first_result["success"]["username"]
                    print(f"✅ Utilisateur créé avec succès!")
                    print(f"   Nom d'utilisateur: {username}")
                    return username
                    
                elif "error" in first_result:
                    error = first_result["error"]
                    if error["type"] == 101:  # Bouton non pressé
                        if attempt == 0:
                            print("⏳ En attente que vous appuyiez sur le bouton du pont...")
                        time.sleep(1)
                        continue
                    else:
                        print(f"❌ Erreur: {error['description']}")
                        return None
                        
        except Exception as e:
            print(f"❌ Erreur de connexion: {e}")
            return None
    
    print("⏰ Timeout - Bouton non pressé dans les temps")
    return None

def test_hue_connection(bridge_ip, username):
    """
    Teste la connexion avec les paramètres Hue
    
    Args:
        bridge_ip (str): Adresse IP du pont
        username (str): Nom d'utilisateur API
        
    Returns:
        bool: True si la connexion fonctionne
    """
    try:
        url = f"http://{bridge_ip}/api/{username}/lights"
        response = requests.get(url, timeout=5)
        response.raise_for_status()
        
        lights = response.json()
        if isinstance(lights, dict) and not any("error" in str(v) for v in lights.values()):
            print(f"✅ Connexion Hue réussie! {len(lights)} lumière(s) trouvée(s):")
            for light_id, light_info in lights.items():
                if isinstance(light_info, dict):
                    name = light_info.get('name', f'Lumière {light_id}')
                    state = "🟢 allumée" if light_info.get('state', {}).get('on') else "🔴 éteinte"
                    print(f"  - {name} (ID: {light_id}) - {state}")
            return True
        else:
            print(f"❌ Erreur de connexion: {lights}")
            return False
            
    except Exception as e:
        print(f"❌ Erreur lors du test: {e}")
        return False

def save_config(bridge_ip, username):
    """Sauvegarde la configuration dans un fichier"""
    config = {
        "hue_bridge_ip": bridge_ip,
        "hue_username": username
    }
    
    try:
        with open("hue_config.json", "w") as f:
            json.dump(config, f, indent=2)
        print(f"✅ Configuration sauvegardée dans hue_config.json")
        return True
    except Exception as e:
        print(f"❌ Erreur lors de la sauvegarde: {e}")
        return False

def load_config():
    """Charge la configuration depuis le fichier"""
    try:
        with open("hue_config.json", "r") as f:
            config = json.load(f)
        return config.get("hue_bridge_ip"), config.get("hue_username")
    except FileNotFoundError:
        return None, None
    except Exception as e:
        print(f"❌ Erreur lors du chargement de la config: {e}")
        return None, None

def main():
    """Fonction principale de configuration"""
    print("🏠 Configuration Philips Hue pour Spotify Color Sync")
    print("=" * 50)
    
    # Vérifier s'il y a déjà une configuration
    bridge_ip, username = load_config()
    
    if bridge_ip and username:
        print(f"📋 Configuration existante trouvée:")
        print(f"   IP du pont: {bridge_ip}")
        print(f"   Utilisateur: {username}")
        
        if test_hue_connection(bridge_ip, username):
            print("\n✅ Configuration existante valide!")
            choice = input("\nVoulez-vous reconfigurer? (y/N): ").lower().strip()
            if choice != 'y' and choice != 'yes':
                print("Configuration conservée.")
                return bridge_ip, username
    
    # Rechercher le pont Hue
    if not bridge_ip:
        bridge_ip = find_hue_bridge()
        
        if not bridge_ip:
            bridge_ip = input("\n🔧 Entrez manuellement l'adresse IP de votre pont Hue: ").strip()
            if not bridge_ip:
                print("❌ Adresse IP requise pour continuer")
                return None, None
    
    # Créer un utilisateur API
    username = create_hue_user(bridge_ip)
    
    if not username:
        print("❌ Impossible de créer un utilisateur API")
        return None, None
    
    # Tester la connexion
    if test_hue_connection(bridge_ip, username):
        # Sauvegarder la configuration
        save_config(bridge_ip, username)
        
        print(f"\n🎉 Configuration terminée!")
        print(f"   Utilisez ces valeurs dans spotify_color.py:")
        print(f"   HUE_BRIDGE_IP = \"{bridge_ip}\"")
        print(f"   HUE_USERNAME = \"{username}\"")
        
        return bridge_ip, username
    else:
        print("❌ Échec du test de connexion")
        return None, None

if __name__ == "__main__":
    main()
