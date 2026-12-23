#include "server_link.h"

#include <WiFi.h>

#include "ca_roots.h"

static const char *PATH_JEEDOM = "/plugins/glowscreen32/core/php/api.php";
static const char *PATH_HOME_ASSISTANT = "/api/glowscreen32";
static const uint16_t PORT_HOME_ASSISTANT = 8123;
// La bibliothèque attend 120 s par défaut : la tâche réseau serait muette deux
// minutes face à un serveur qui accepte la connexion sans répondre.
static const uint32_t TLS_HANDSHAKE_S = 8;

static bool eat(const char *&s, const char *prefix) {
  const size_t n = strlen(prefix);
  if (strncasecmp(s, prefix, n) != 0) return false;
  s += n;
  return true;
}

// Nom d'hôte ou adresse IPv4 : rien qui puisse changer le sens d'une URL.
static bool copyName(char *dst, size_t len, const char *src, size_t n) {
  if (n == 0 || n >= len) return false;
  for (size_t i = 0; i < n; i++) {
    if (!isalnum((unsigned char)src[i]) && src[i] != '.' && src[i] != '-') return false;
    dst[i] = src[i];
  }
  dst[n] = '\0';
  return true;
}

bool ServerAddr::parse(const char *text) {
  *this = ServerAddr();
  if (!text) return false;
  const char *s = text;
  homeAssistant = eat(s, "ha+");
  https = eat(s, "https://");
  if (!https) eat(s, "http://");
  port = homeAssistant ? PORT_HOME_ASSISTANT : (https ? 443 : 80);

  const char *hash = strchr(s, '#');
  if (hash && (!https || !copyName(certName, sizeof(certName), hash + 1, strlen(hash + 1)))) {
    return false;
  }
  const char *end = hash ? hash : s + strlen(s);
  const char *colon = (const char *)memchr(s, ':', end - s);
  if (colon) {
    char *stop = nullptr;
    const long p = isdigit((unsigned char)colon[1]) ? strtol(colon + 1, &stop, 10) : 0;
    if (p < 1 || p > 65535 || stop != end) return false;
    port = (uint16_t)p;
  }
  return copyName(host, sizeof(host), s, (colon ? colon : end) - s);
}

String ServerAddr::base() const {
  String u;
  u.reserve(96);
  u += https ? "https://" : "http://";
  u += host;
  if (port != (https ? 443 : 80)) {
    u += ':';
    u += port;
  }
  return u;
}

const char *ServerAddr::path() const {
  return homeAssistant ? PATH_HOME_ASSISTANT : PATH_JEEDOM;
}

// --- Liaison TLS --------------------------------------------------------------

static volatile uint32_t s_linkGen = 1;

uint32_t TlsLink::currentLinkGen() { return s_linkGen; }

TlsLink::TlsLink(const ServerAddr &addr) {
  strlcpy(_certName, addr.certName[0] ? addr.certName : addr.host, sizeof(_certName));
  setHandshakeTimeout(TLS_HANDSHAKE_S);
  static bool watching = false;
  if (!watching) {
    watching = true;
    WiFi.onEvent([](arduino_event_id_t, arduino_event_info_t) { s_linkGen = s_linkGen + 1; },
                 ARDUINO_EVENT_WIFI_STA_DISCONNECTED);
  }
}

int TlsLink::connect(const char *host, uint16_t port, int32_t timeout) {
  IPAddress ip;
  if (!WiFi.hostByName(host, ip)) {
    Serial.printf("[tls] nom introuvable : %s\n", host);
    return 0;
  }
  _timeout = timeout;
  _linkGen = s_linkGen;
  const uint32_t t0 = millis();
  const int ok = WiFiClientSecure::connect(ip, port, _certName, CA_ROOTS, nullptr, nullptr);
  if (ok) {
    Serial.printf("[tls] connecté à %s:%u (%s) en %lu ms, RAM libre %u o\n", host, port,
                  _certName, (unsigned long)(millis() - t0), (unsigned)ESP.getFreeHeap());
  } else {
    char why[80] = {0};
    lastError(why, sizeof(why));
    Serial.printf("[tls] refusé : %s:%u pour « %s » : %s\n", host, port, _certName, why);
  }
  return ok;
}
