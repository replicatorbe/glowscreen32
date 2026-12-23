"""Constantes de l'intégration — les bornes viennent de docs/api-contract.md."""

DOMAIN = "glowscreen32"
API_PATH = "/api/glowscreen32"  # figé dans le firmware (server_link.cpp)
SUBENTRY_SCREEN = "screen"
CONF_KEY = "api_key"

MAX_PAGES = 4
MAX_BUTTONS = 32
MAX_LEGACY_BUTTONS = 6
MAX_LABEL = 24
MAX_VALUE = 16
MAX_PAYLOAD = 8192
SCHEMA_CURRENT = 3

DEFAULT_POLL = 30
MIN_POLL = 5
MAX_POLL = 3600
LONGPOLL_MAX = 25
LONGPOLL_RECHECK = 15  # la péremption n'a pas d'événement : on relit
QUEUE_MAX = 8
QUEUE_TTL = 600
OTA_WINDOW = 900
FIRMWARE_MAX = 4 * 1024 * 1024
FIRMWARE_MARKER = b"GLOWSCREEN32-FW:"

DEFAULT_COLOR = "#2D7FF9"
MODES = ("toggle", "action", "view", "nav")
TONES = ("neutral", "ok", "warn", "alert")
TONE_ALIASES = {"neutre": "neutral", "attention": "warn", "alerte": "alert"}
RESET_REASONS = ["poweron", "sw", "panic", "wdt", "brownout", "ext", "other"]

ICONS = [
    "none", "bulb", "lamp", "ceiling", "strip", "plug", "power", "gate", "garage", "door",
    "window", "shutter", "blind", "lock", "heat", "cool", "fan", "thermo", "water", "valve",
    "tv", "music", "speaker", "camera", "alarm", "shield", "scene", "movie", "night", "sun",
    "moon", "coffee", "folder", "home", "grid", "car", "mower", "vacuum", "bell", "clock",
]  # fmt: skip
ICON_ALIASES = {
    "fire": "heat",
    "flame": "heat",
    "chauffage": "heat",
    "light": "bulb",
    "lumiere": "bulb",
    "temp": "thermo",
    "temperature": "thermo",
    "volet": "shutter",
    "store": "blind",
    "porte": "door",
    "portail": "gate",
    "prise": "plug",
    "clim": "cool",
    "ventilateur": "fan",
    "musique": "music",
    "alarme": "alarm",
    "serrure": "lock",
}

# Volontairement sans « lock » ni « alarm_control_panel » : un appui part sans
# confirmation. Qui veut vraiment ouvrir une serrure passe par le mode « action ».
TOGGLE_DOMAINS = [
    "light", "switch", "input_boolean", "fan", "cover", "valve", "climate",
    "media_player", "humidifier", "siren", "group", "script", "automation",
]  # fmt: skip
