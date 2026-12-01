# clickshot — capture d'écran à chaque clic (acquisition à chaud)

Outil **portable** qui, lancé dans une **session vivante**, prend une capture
d'écran horodatée à **chaque clic** (souris ou trackpad) et l'écrit dans un
dossier choisi (de préférence **sur la clé USB**), avec journal et empreintes.

> **Ce n'est pas un système bootable.** On ne démarre PAS la machine dessus :
> cela fermerait la session de l'utilisateur et on perdrait l'accès au
> trousseau / Secure Enclave (tout l'intérêt sur le Mac M5). L'outil se
> **lance** depuis la clé, dans la session déjà ouverte.

Fonctionnement **ouvert** (console visible), pour une acquisition **autorisée
et tracée**.

## Ce qu'il produit (dans le dossier de sortie)

- `captures/clic_<horodatage>_<n>.png` — une image par clic, avec un **marqueur**
  (croix + cercle rouge) à l'endroit cliqué ;
- `events.csv` — journal : horodatage ms, bouton, coordonnées, écran, nom de
  fichier, **SHA-256 de chaque image** ;
- `manifest.json` — opérateur, poste, OS, début/fin, nombre de captures et
  **SHA-256 du journal**.

## Prérequis

Python 3.8+ et : `pip install pynput mss Pillow`

## Lancement

Vérifier d'abord les permissions avec une capture de test :
```
python clickshot.py --selftest -o <dossier_sur_la_cle>
```
Puis la session de capture :
```
python clickshot.py -o <dossier_sur_la_cle> --operator "OPJ Donatien"
```
**Arrêt :** `Ctrl+C` dans la console, ou `Ctrl+Alt+Q`.

Options utiles : `--mode all` (tous les écrans au lieu de l'écran sous le
curseur), `--on both` (appui + relâchement), `--delay 250` (attendre 250 ms
après le clic pour laisser l'UI réagir — utile pour voir le résultat du clic),
`--no-marker`, `--format jpeg`.

## Version vraiment portable (sans installer Python sur la machine cible)

Il faut **construire un exécutable autonome par OS, SUR cet OS** (un binaire
Windows ne se fabrique pas depuis macOS, etc.). Sur chaque système, une fois
Python installé :
```
pip install pyinstaller pynput mss Pillow
pyinstaller --onefile --name clickshot clickshot.py
```
Le binaire apparaît dans `dist/`. Copiez sur la clé : `clickshot.exe`
(Windows), `clickshot` (Linux), `clickshot` (macOS). Sur la machine cible, on
lance directement ce binaire — aucune installation requise.

Astuce : formatez la clé USB en **exFAT** pour qu'elle soit lisible et
inscriptible sous Windows, macOS et Linux.

## Spécificités par système

### macOS (dont Apple Silicon / M5)
- Au premier lancement, macOS demande deux autorisations, à accorder dans
  **Réglages → Confidentialité et sécurité** :
  - **Enregistrement de l'écran** (sinon captures noires) ;
  - **Surveillance de la saisie** (ou **Accessibilité**) pour détecter les clics.
  Ces autorisations se donnent à l'app qui lance le script (Terminal, ou le
  binaire clickshot). **Les accorder modifie la machine** : à **consigner** au
  PV comme altération maîtrisée.
- Binaire non signé → Gatekeeper : clic droit → **Ouvrir**, ou en Terminal
  `xattr -dr com.apple.quarantine ./clickshot`.
- **M5 = arm64** : construisez le binaire sur un Mac Apple Silicon (natif), ou
  exécutez un binaire x86_64 via **Rosetta 2**.
- Rappel : l'ouverture des notes verrouillées demande **en plus** le mot de
  passe de note (distinct du mot de passe de session).

### Windows
- Fonctionne tel quel. Si un UAC/antivirus bloque le binaire, lancez-le en
  tant qu'administrateur / autorisez-le. Préférez l'exécution depuis la clé.

### Linux
- Fonctionne sous **X11**. Sous **Wayland** (GNOME récent, etc.), les hooks de
  clic globaux et la capture plein écran sont bridés par le compositeur :
  basculez la session en X11, ou utilisez l'enregistreur d'écran intégré.

### ChromeOS — non pris en charge
ChromeOS est verrouillé : pas de hook de clic global ni de capture hors du
conteneur Linux sandboxé. **Alternative** : l'**enregistreur d'écran intégré**
(`Ctrl + Maj + Afficher les fenêtres` → Enregistrer l'écran) produit une vidéo
de la session — suffisant pour documenter l'ouverture des notes.

## Recommandations forensiques

- Écrivez les captures **sur la clé USB**, pas sur le disque de la machine
  examinée (`-o` vers un dossier de la clé).
- Le `manifest.json` et les SHA-256 d'`events.csv` scellent l'intégrité :
  relevez le SHA-256 final affiché à l'arrêt dans votre PV.
- Documentez : pourquoi l'acquisition à chaud (Apple Silicon/SEP), les
  autorisations accordées, début/fin, opérateur.
- L'outil est **ouvert** (fenêtre visible) : il documente une opération que
  vous menez, il n'espionne rien à l'insu de l'utilisateur.
