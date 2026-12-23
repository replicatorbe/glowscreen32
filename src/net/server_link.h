// Adresse du serveur et liaison HTTPS (contrat v3.2).
//
// L'adresse enregistrée est une chaîne unique, dans le champ `host` de
// toujours : une carte mise à jour garde son réglage, sans migration.
//
//   192.168.1.10                                  Jeedom en HTTP (forme historique)
//   https://jeedom.exemple.be                     Jeedom en HTTPS
//   ha+http://192.168.1.20:8123                   Home Assistant en HTTP
//   ha+https://192.168.1.20:8123#maison.exemple.be
//
// Après « # » : le nom porté par le certificat, quand on joint le serveur par
// son adresse locale. C'est CE nom qui est vérifié. L'écran continue ainsi de
// fonctionner sans Internet, sans dépendre d'un DNS, et sans jamais renoncer à
// la vérification.
#pragma once

#include <Arduino.h>
#include <WiFiClientSecure.h>

struct ServerAddr {
  bool     homeAssistant = false;
  bool     https = false;
  char     host[64] = {0};
  uint16_t port = 80;
  char     certName[64] = {0};  // vide : celui de `host`

  // false si la chaîne n'est pas une adresse valable.
  bool parse(const char *text);

  // « http(s)://hôte:port », sans barre finale.
  String base() const;

  // Chemin du point d'entrée, figé par le contrat pour chaque serveur.
  const char *path() const;
};

// Client TLS qui vérifie TOUJOURS le certificat : autorités Let's Encrypt et
// nom attendu. Il n'existe volontairement aucun mode « sans vérification » :
// la clé API part dans chaque requête.
class TlsLink : public WiFiClientSecure {
 public:
  explicit TlsLink(const ServerAddr &addr);

  int connect(const char *host, uint16_t port, int32_t timeout) override;

  // La connexion ouverte date-t-elle d'avant une coupure Wi-Fi ? TCP ne s'en
  // apercevrait qu'au bout du délai de lecture : un appui serait perdu.
  bool stale() const { return _linkGen != currentLinkGen(); }

 private:
  static uint32_t currentLinkGen();
  char _certName[64];
  uint32_t _linkGen = 0;
};
