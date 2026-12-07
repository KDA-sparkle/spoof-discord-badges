# spoofer — discord badges

**Fait progresser les badges d'activité Discord et affiche un profil complet, sans dépendance.**

[![python](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![platform](https://img.shields.io/badge/platform-windows-0078D4?logo=windows&logoColor=white)](#prérequis)
[![dependencies](https://img.shields.io/badge/dependencies-none-8B0000)](#prérequis)
[![license](https://img.shields.io/badge/license-MIT-C1121F)](LICENSE)

[Français](#-français) · [English](#-english)

</div>

---

## 🇫🇷 Français

> **Avertissement** — cet outil se connecte à ton compte avec ton token utilisateur. Ça sort du cadre des CGU de Discord. Tu utilises à tes risques.

Interface Tk locale, thème sombre, sans serveur intermédiaire. Toutes les requêtes partent directement vers `discord.com`.

### Fonctionnalités

| | |
|---|---|
| **Heures de jeu** | Sessions horodatées dans le passé, réparties sur plusieurs jours avec un espacement aléatoire |
| **Jeux joués** | Marque des applications comme lancées, avec durée et date plausibles |
| **Stream** | Chaîne `media_session_joined → video_stream_started → heartbeat → ended`, en mode backdaté ou live |
| **Empreinte d'exécutable** | Générée en PowerShell : parsing PE32+, hachage des en-têtes, GUID machine, signature Authenticode |
| **Profil en direct** | Bannière, avatar, bio, pronoms, badges, statut et activité via la passerelle |
| **Progression** | Trois orbes suivis avec palier atteint et reste à faire |
| **Effacement** | Un bouton retire token, cookie et empreinte du disque |

### Prérequis

- Windows 10 ou 11
- Python 3.10 ou supérieur
- Tkinter (fourni par l'installeur officiel Python)
- Discord installé et connecté au moins une fois, pour le grab de token

Aucune dépendance externe. Tout est en bibliothèque standard.

### Installation

Place `spoofer.py` dans un dossier dédié, puis :

```powershell
cd chemin\vers\spoof-discord-badges
copy science_state.example.json science_state.json
python spoofer.py --ui
```

`science_state.json` est ignoré par git (il contiendra ton token) : copie le modèle
`science_state.example.json` une fois avant le premier lancement. Le catalogue
`data/games.json` se télécharge au premier lancement.

### Utilisation

1. **récupérer** — lit le token dans le stockage local du client Discord (leveldb + DPAPI).
2. Colle le cookie `cf_clearance` récupéré sur discord.com dans un navigateur connecté.
3. **sauver l'auth** — enregistre les deux.
4. **fingerprint** — pointe un `.exe` de jeu ou un PID, puis valide. À faire avant **jeux joués**.
5. Renseigne le nombre de jeux et les heures, puis lance.

Le panneau de droite est un miroir du compte : il se remplit tout seul une fois le token enregistré.

### Fichiers

| Fichier | Contenu |
|---|---|
| `science_state.json` | token, cookie, empreinte, compteurs, journal d'événements |
| `data/games.json` | catalogue d'applications Discord |
| `custom_hours.json` | optionnel — `{"<game_id>": <heures>}` pour cibler des jeux précis |

### Fonctionnement

- `GET /users/@me?with_analytics_token=true` fournit le jeton exigé dans le corps des requêtes science.
- Une session = `running_game_heartbeat` initial → `launch_game` → `running_game_heartbeat` final.
- Le stream suit la chaîne média complète, avec heartbeats espacés d'une minute en mode live.
- La passerelle est un client WebSocket écrit à la main : `compress=zlib-stream` avec inflate, `RESUME` sur `resume_gateway_url`, watchdog d'ACK, table de codes de fermeture.
- Le profil vient de `/users/{id}/profile` avec `with_mutual_guilds` et `x-super-properties`. Les badges sont dédupliqués par identifiant, `public_flags` ne servant qu'aux badges sans icône.

### Limites connues

- **24 h maximum par jeu.** Pour 5 000 h il faut au moins 209 jeux. L'outil ne le vérifie pas encore.
- **Une seule empreinte pour tous les jeux** — le point faible si rien ne se crédite.
- Un `204` signifie « accepté », pas « crédité ». Les badges apparaissent en 1 à 2 jours.
- Le cookie `cf_clearance` expire : un `403` impose d'en récupérer un neuf.
- Le mode backdaté produit une forme correcte, mais l'agrégation côté Discord n'est pas prouvée.
- Aucune relecture des badges après un run pour confirmer ce qui a progressé.

### Vie privée et partage

`science_state.json` contient le token en clair. Avant de partager le dossier :

1. Clique **effacer**.
2. Vérifie que `science_state.json` ne contient plus ni token ni cookie.
3. Supprime `data/` si tu ne veux pas diffuser ton historique de sélection.

### Dépannage

| Symptôme | Cause | Solution |
|---|---|---|
| `token refusé` dans le panneau | Token révoqué (mot de passe changé, déconnexion globale) | Relance **récupérer** |
| `403` sur les envois | `cf_clearance` expiré | Récupère un cookie neuf |
| `Impossible de charger la liste` | Pas de réseau ou CDN bloqué | Vérifie `data/games.json` |
| `tkinter is unavailable` | Python sans Tk | Réinstalle Python avec Tk coché |
| Rien ne se crédite | Empreinte absente ou partagée sur trop de jeux | Régénère l'empreinte, réduis le nombre de jeux |

### Licence

MIT — voir [LICENSE](LICENSE).

### Crédits

Basé sur le travail de [ChickenWingAndMacoroni/spoof-discord-badges](https://github.com/ChickenWingAndMacoroni/spoof-discord-badges)
(« vanta rebuild »), lui-même dérivé de l'outil original de Revere Group. Le générateur
d'empreinte reprend le code de dolfies. Merci à eux.

---

## 🇬🇧 English

> **Disclaimer** — this tool signs requests with your user token. That is outside Discord's Terms of Service. Use at your own risk.

Local Tk interface, dark theme, no middleman. Every request goes straight to `discord.com`.

### Features

| | |
|---|---|
| **Playtime** | Backdated sessions spread over several days with randomised spacing |
| **Games played** | Marks applications as launched with plausible duration and date |
| **Streaming** | `media_session_joined → video_stream_started → heartbeat → ended`, backdated or live |
| **Executable fingerprint** | Built in PowerShell: PE32+ parsing, header hashing, machine GUID, Authenticode signature |
| **Live profile** | Banner, avatar, bio, pronouns, badges, status and activity over the gateway |
| **Progress** | Three orbs tracked with current tier and remaining amount |
| **Wipe** | One button removes token, cookie and fingerprint from disk |

### Requirements

- Windows 10 or 11
- Python 3.10 or newer
- Tkinter (shipped with the official Python installer)
- Discord installed and logged in at least once, for the token grab

No external dependency. Standard library only.

### Install

Drop `spoofer.py` into a dedicated folder, then:

```powershell
cd path\to\spoof-discord-badges
copy science_state.example.json science_state.json
python spoofer.py --ui
```

`science_state.json` is git-ignored (it will hold your token): copy the
`science_state.example.json` template once before the first launch. The
`data/games.json` catalogue downloads itself on first launch.

### Usage

1. **récupérer** — reads the token from the Discord client's local storage (leveldb + DPAPI).
2. Paste a `cf_clearance` cookie taken from discord.com in a logged-in browser.
3. **sauver l'auth** — saves both.
4. **fingerprint** — point at a game `.exe` or a PID, then confirm. Do this before **jeux joués**.
5. Fill in the game count and hours, then run.

The right-hand panel mirrors the account and fills itself once a token is saved.

### Files

| File | Content |
|---|---|
| `science_state.json` | token, cookie, fingerprint, counters, event log |
| `data/games.json` | Discord application catalogue |
| `custom_hours.json` | optional — `{"<game_id>": <hours>}` to target specific games |

### How it works

- `GET /users/@me?with_analytics_token=true` returns the token required in the science request body.
- One session is `running_game_heartbeat` initial → `launch_game` → `running_game_heartbeat` final.
- Streaming follows the full media chain, with one-minute heartbeat spacing in live mode.
- The gateway is a hand-written WebSocket client: `compress=zlib-stream` with inflate, `RESUME` on `resume_gateway_url`, ACK watchdog, close-code table.
- The profile comes from `/users/{id}/profile` with `with_mutual_guilds` and `x-super-properties`. Badges are deduplicated by id, and `public_flags` only serves badges that have no icon.

### Known limitations

- **24 hours per game maximum.** 5,000 h needs at least 209 games. The tool does not enforce it yet.
- **A single fingerprint for every game** — the weak spot if nothing credits.
- A `204` means "accepted", not "credited". Badges show up in 1 to 2 days.
- The `cf_clearance` cookie expires: a `403` means you must fetch a fresh one.
- Backdated streaming produces the right shape, but Discord-side aggregation is unproven.
- No badge read-back after a run to confirm what actually progressed.

### Privacy and sharing

`science_state.json` stores the token in clear text. Before sharing the folder:

1. Press **effacer**.
2. Confirm `science_state.json` holds no token or cookie.
3. Delete `data/` if you do not want to publish your game selection history.

### Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `token refusé` in the panel | Token revoked (password change, global logout) | Run **récupérer** again |
| `403` on submissions | Expired `cf_clearance` | Grab a fresh cookie |
| `Impossible de charger la liste` | No network or blocked CDN | Check `data/games.json` |
| `tkinter is unavailable` | Python built without Tk | Reinstall Python with Tk enabled |
| Nothing credits | Missing or over-shared fingerprint | Regenerate it, lower the game count |

### License

MIT — see [LICENSE](LICENSE).

### Credits

Based on the work of [ChickenWingAndMacoroni/spoof-discord-badges](https://github.com/ChickenWingAndMacoroni/spoof-discord-badges)
("vanta rebuild"), itself derived from the original Revere Group tool. The fingerprint
generator reuses dolfies' code. Thanks to them.