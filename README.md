# 🎵 Hue Color Sync - Philips Hue + API

Deux scripts Python pour synchroniser vos lumières **Philips Hue** avec une couleur dynamique récupérée via une **API personnalisée** (par exemple : analyse de couleur via Spotify, StreamDeck, etc).

---

## 🚀 Scripts disponibles

### `hue_color_sync_api.py` – 🎯 Ciblage par **nom**
Synchronise uniquement certaines lumières Hue définies dans la liste (`"Lumière Chevet"`, `"Lumière Décoratrice"`, etc.).

### `hue_color_sync_api_pause.py` – 🧠 Ciblage **intelligent**
Détecte automatiquement toutes les **lumières réelles**, exclut les **prises intelligentes Hue** (`type == plug` ou `on/off`), puis applique la couleur à toutes.

---

## ⚙️ Fonctionnement

1. Récupère la couleur via une API :
   ```json
   {
     "status": "success",
     "color": { "r": 255, "g": 128, "b": 64 }
   }
   ```

2. Convertit la couleur RGB → format `xy` de Philips Hue
3. Applique la couleur à chaque lumière cible
4. Affiche un journal lisible en console

---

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

## ✨ TODO

- [ ] Détection automatique du type de lumière dans le script par nom
- [ ] Ajout d'un mode boucle (auto-refresh en continu)
- [ ] Support de plusieurs API / profils

---

## 📄 Licence

Projet personnel, libre d’utilisation/modification.  
💙 Si tu l’aimes : une étoile sur GitHub fait toujours plaisir.