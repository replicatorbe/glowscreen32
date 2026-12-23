# GlowScreen32 pour Home Assistant

<img src="../docs/images/ecran-face.jpg" alt="Écran allumé : neuf boutons de lampes" width="420">

Vos écrans muraux ESP32 affichent et commandent Home Assistant : boutons, volets, températures,
messages. Tout se règle dans l'interface, et l'écran se redessine dans la seconde.

- **Local** : l'écran parle directement à Home Assistant, sans cloud ni MQTT.
- **HTTPS** : l'écran vérifie le certificat (Let's Encrypt). HTTP fonctionne aussi.
- **Immédiat** : une lampe allumée ailleurs change sur l'écran en une seconde environ.

Il faut Home Assistant 2026.12 ou plus récent, et le firmware **2.4.0** ou plus récent sur l'écran.

## Installation

1. Copier `custom_components/glowscreen32` dans le dossier `custom_components` de Home Assistant.
2. Redémarrer Home Assistant.
3. **Paramètres → Appareils et services → Ajouter → GlowScreen32**. Une clé est proposée : la garder
   et la copier.

## Relier un écran

1. Sur l'écran : appui de **5 secondes sur le bandeau du haut**, puis **Wi-Fi**. L'écran affiche le nom
   et le mot de passe d'un réseau temporaire.
2. S'y connecter avec un téléphone ; la page s'ouvre seule (sinon : `http://192.168.4.1`).
3. Remplir :

   | Champ | Valeur |
   |---|---|
   | Serveur | Home Assistant |
   | Adresse | `https://192.168.1.20:8123` (ou `http://…`) |
   | Nom du certificat | en HTTPS avec une adresse locale : le nom du certificat, `maison.exemple.be` |
   | Clé API | la clé de l'intégration |

   Le Wi-Fi reste inchangé si l'on n'y touche pas.
4. L'écran essaie. **Il n'enregistre que si Home Assistant répond** ; sinon il garde ses anciens réglages.
5. Dans Home Assistant, sur l'intégration : **Ajouter un écran**. Il est déjà dans la liste.

## Composer l'écran

Sur l'écran ajouté, **Reconfigurer** ouvre un sommaire : boutons, pages, réglages, ou tout l'écran en
YAML pour le copier d'un écran à l'autre. Rien n'est appliqué avant **Enregistrer**.

Quatre pages au plus, 12 boutons par page, 32 par écran. Quatre rôles :

| Rôle | Effet |
|---|---|
| Interrupteur | allume ou éteint, ouvre ou ferme, selon l'état réel de l'entité |
| Lancer des actions | n'importe quelle action de Home Assistant |
| Afficher une valeur | un état, sans rien commander |
| Ouvrir une page | change de page, même sans réseau |

⚠️ **Un appui agit tout de suite, sans confirmation.** Les serrures et les alarmes ne sont pas proposées
comme interrupteurs, exprès. Un écran accessible à tous peut être mis en **lecture seule** : Home
Assistant refuse alors ses appuis.

### Textes et couleurs d'une valeur

Le texte est celui de Home Assistant, dans sa langue. Porte ouverte, fumée ou serrure ont déjà la
bonne couleur. Pour décider soi-même, une règle par ligne :

```
on = Ouverte = attention
off = Fermée = ok
```

et pour un nombre, la couleur à partir d'un seuil :

```
25 = attention
30 = alerte
```

## Dans les automatisations

- **Entités** : en ligne, signal Wi-Fi, dernier démarrage et sa cause, mémoire ; « Appui » (avec le
  libellé, la page et l'entité) ; un interrupteur par page ; identifier, redémarrer, calibrer ; mise à jour.
- **Actions** : `glowscreen32.send_message`, `open_page`, `show_only_page`, `show_all_pages`.

```yaml
actions:
  - action: glowscreen32.send_message
    data:
      device_id: <votre écran>
      message: On sonne à la porte
      duration: 30
```

## Mettre à jour les écrans

**Configurer** sur l'intégration permet de déposer le fichier `.bin` compilé. Chaque écran propose
alors sa mise à jour, à installer un par un. Un firmware qui ne marche pas se retire tout seul.

⚠️ Ne pas partager ce fichier : il contient les valeurs de votre `src/secrets.h`.

## Sécurité

La clé est demandée à chaque appel, et l'accès est refusé hors du réseau local. L'écran n'envoie que
le numéro du bouton touché : c'est Home Assistant qui décide de ce qu'il fait.
