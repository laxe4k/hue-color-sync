
# 🎵 Hue Color Sync – Synchronisation Philips Hue & API Couleur

> Synchronisez vos lumières Philips Hue avec une couleur dynamique issue d'une API personnalisée (Spotify, StreamDeck, etc).

---

## 🚀 Modes disponibles

### 🎯 Mode "Nom de lumières" (`hue_color_sync_api.py`)
Synchronise uniquement les lumières Hue listées dans le script (`"Lumière Chevet"`, `"Lumière Décoratrice"`, etc).

### 🧠 Mode "Toutes lumières réelles" (`hue_color_sync_api_pause.py`)
Détecte automatiquement toutes les **lumières physiques** (hors prises Hue) et applique la couleur à chacune.

---

## ⚙️ Fonctionnement

1. **Récupération de la couleur** via une API personnalisée :
   ```json
   {
     "status": "success",
     "color": { "r": 255, "g": 128, "b": 64 }
   }
   ```
2. **Conversion** RGB → format `xy` Philips Hue
3. **Application** de la couleur sur chaque lumière cible
4. **Logs** détaillés en console

---

## 📦 Installation

```bash
git clone https://github.com/laxe4k/hue-color-sync.git
cd hue-color-sync
pip install -r requirements.txt
```

---

## ▶️ Utilisation rapide

### 1. Configuration Hue

Lancez le script de configuration pour détecter le pont Hue et générer le fichier `hue_config.json` :

```bash
python hue_setup.py
```

### 2. Synchronisation

**Mode par nom :**
```bash
python hue_color_sync_api.py
```

**Mode toutes lumières :**
```bash
python hue_color_sync_api_pause.py
```

### 3. Diagnostic

Testez la connexion Hue et la détection des lumières :
```bash
python test_hue.py
```

---

## 🐳 Exécution via Docker

```bash
docker build -t hue-color-sync .
docker run --env-file .env -v $(pwd)/hue_config.json:/app/hue_config.json hue-color-sync
```

---

## 🔐 Fichier de configuration généré

Un fichier `hue_config.json` est créé automatiquement :
```json
{
  "hue_bridge_ip": "192.168.1.X",
  "hue_username": "gJxkz...FgI"
}
```

---

## 📁 Arborescence type

```
.
├── hue_color_sync_api.py
├── hue_color_sync_api_pause.py
├── hue_setup.py
├── test_hue.py
├── hue_config.json
├── requirements.txt
├── Dockerfile
├── docker-compose.yml
└── .gitignore
```

---

## ✨ TODO

- [ ] Détection automatique du type de lumière dans le mode "par nom"
- [ ] Ajout d'un mode boucle (rafraîchissement continu)
- [ ] Support de plusieurs API / profils

---

## 📄 Licence

Projet personnel, libre d’utilisation et de modification.  
💙 Si tu apprécies : une étoile sur GitHub fait toujours plaisir !

## 📦 Installation

```bash
pip install -r requirements.txt
```

---

## ▶️ Utilisation

### 🎯 Mode "Nom de lumières"

```bash
python hue_color_sync_api.py
```

### 🧠 Mode "Auto toutes les lumières"

```bash
python hue_color_sync_api_pause.py
```

---

## 🧪 Tests / Diagnostic

```bash
python test_hue.py
```

---

## 🔐 Fichier de configuration

Un fichier `hue_config.json` est automatiquement généré :
```json
{
  "hue_bridge_ip": "192.168.1.X",
  "hue_username": "gJxkz...FgI"
}
```

---

## 📁 Arborescence typique

```
.
├── hue_color_sync_api.py
├── hue_color_sync_api_pause.py
├── hue_setup.py
├── test_hue.py
├── hue_config.json
├── requirements.txt
└── .gitignore
```

---

## 📄 Licence

Projet personnel, libre d’utilisation/modification.  
💙 Si tu l’aimes : une étoile sur GitHub fait toujours plaisir.