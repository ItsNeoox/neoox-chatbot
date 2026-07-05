# Neoox Chatbot 🤖

Assistant IA de discussion pour Windows — pose n'importe quelle question, les réponses s'affichent en direct, mot par mot.

## 📥 Téléchargement

**[⬇️ Télécharger la dernière version](https://github.com/ItsNeoox/neoox-chatbot/releases/latest)** — clique sur `Neoox.Chatbot.exe`

Aucune installation : télécharge le fichier et double-clique dessus.

> ⚠️ Au premier lancement, Windows SmartScreen peut afficher un avertissement (application non signée).
> Clique sur **« Informations complémentaires »** puis **« Exécuter quand même »**.

## ✨ Fonctionnalités

- 💬 IA intelligente et gratuite, en français (aucun compte ni clé API)
- ⌨️ Réponses en streaming, mot par mot
- 💾 Conversations sauvegardées automatiquement — renomme et supprime comme tu veux
- 🎨 Interface moderne, rendu Markdown (code, listes, gras…)
- 🔄 **Mises à jour automatiques** : l'application se met à jour toute seule au démarrage

## 🛠️ Développement

- Code : `neoox_chatbot.py` (Python + pywebview)
- Logo/icône : `make_icon.py` (Pillow)
- Compilation : PyInstaller (`--onefile --windowed --collect-all webview`)
