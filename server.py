import os
import re
import json
import time
import html
import shutil
import uuid
import threading
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional
from xml.sax.saxutils import escape as xml_escape

import requests
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

app = FastAPI(title="Mediathek-STRM")

DATA_DIR = Path("/data")
DATA_DIR.mkdir(parents=True, exist_ok=True)
CONFIG_FILE = DATA_DIR / "config.json"
STATE_FILE = DATA_DIR / "state.json"

MVW_API_URL = "https://mediathekviewweb.de/api/query"
USER_AGENT = "Mediathek-STRM/1.0 (Jellyfin Companion)"

state_lock = threading.Lock()
stream_cache: Dict[str, dict] = {}
cancel_requested = threading.Event()

active_procs = []
procs_lock = threading.Lock()

progress_state = {
    "active": False,
    "percent": 0,
    "current": "",
    "done": 0,
    "total": 0,
    "last_msg": ""
}

# Vollständige Sprachübersetzungen (Deutsch / English)
TRANSLATIONS = {
    "de": {
        "nav_catalog": "ÖRR Mediathek",
        "nav_youtube": "YouTube / URL-Import",
        "nav_search": "Mediathek-Suche",
        "nav_library": "Bibliothek",
        "nav_settings": "Einstellungen",
        "progress_working": "Verarbeite...",
        "btn_cancel": "Abbrechen",
        "msg_cancelled": "Vorgang abgebrochen.",
        "msg_catalog_cancelled": "Katalog-Sync abgebrochen.",
        "msg_download_cancelled": "Download abgebrochen.",
        "msg_ready": "Bereit",
        "catalog_heading": "Öffentlich-Rechtlicher Programmkatalog (DACH)",
        "catalog_desc": "Automatischer Abgleich von ARD, ZDF, Arte, 3sat, KiKa, ORF & SRF direkt in deine Jellyfin-Bibliothek.",
        "btn_sync_now": "Katalog jetzt abgleichen",
        "chk_active": "Aktiviert",
        "chk_auto_sync": "Periodischer Hintergrund-Sync",
        "label_import_type": "Import-Modus:",
        "opt_strm": "STRM (0 MB Stream)",
        "opt_mp4": "MP4-Download (Offline)",
        "label_max_episodes": "Max. Folgen je Sendung:",
        "btn_save": "Speichern",
        "btn_save_selection": "Auswahl speichern",
        "custom_shows_heading": "Eigene Sendungen zum Katalog hinzufügen",
        "placeholder_show_title": "Sendungstitel (z.B. Tatort, heute-show)...",
        "chk_is_movie": "Spielfilm",
        "btn_add": "Hinzufügen",
        "no_custom_shows": "Keine benutzerdefinierten Sendungen eingetragen.",
        "th_title": "Titel",
        "th_folder": "Zielordner",
        "th_action": "Aktion",
        "th_mode": "Modus",
        "th_date": "Datum",
        "th_type": "Typ",
        "btn_delete": "Löschen",
        "confirm_delete_show": "Möchtest du diese Sendung und alle Dateien wirklich von der Festplatte löschen?",
        "confirm_delete_entry": "Diesen Eintrag wirklich löschen?",
        "search_heading": "MediathekViewWeb Durchsuchen",
        "search_desc": "Durchsuche alle deutschen und internationalen öffentlich-rechtlichen Sender nach Sendungen, Filmen und Dokus.",
        "search_placeholder": "Titel, Thema oder Stichwort...",
        "channel_placeholder": "Sender (optional)",
        "btn_search": "Suchen",
        "no_results": "Keine Treffer gefunden.",
        "search_error": "Suchfehler:",
        "label_entries_count": "Beiträge",
        "label_movie": "Film",
        "label_sub": "Als Serie abonnieren",
        "btn_import": "Importieren",
        "url_heading": "YouTube & Web-Video Import (yt-dlp)",
        "url_desc": "Füge beliebige YouTube-Playlists, Kanäle oder Einzelvideos als Serie oder Film direkt zu Jellyfin hinzu.",
        "label_url": "Video- oder Playlist-URL:",
        "label_custom_title": "Eigener Serientitel (optional):",
        "placeholder_auto": "Leer lassen = Automatisch aus Titel",
        "label_category": "Kategorie / Zielordner:",
        "btn_import_url": "URL importieren",
        "subs_heading": "Aktive Abonnements (Auto-Download neuer Folgen)",
        "no_subs": "Keine aktiven Abonnements.",
        "btn_sub_cancel": "Abo kündigen",
        "btn_download_season": "Alle Folgen als MP4 laden",
        "btn_fetch_all": "Alle Folgen laden",
        "btn_fetch_all_title": "Alle in der Mediathek verfügbaren Folgen dieser Sendung suchen und importieren",
        "msg_complete_success": "Vervollständigung abgeschlossen",
        "btn_download_single": "Als MP4 laden",
        "show_entries_toggle": "Folgen anzeigen",
        "settings_heading": "System-Einstellungen & Jellyfin-Anbindung",
        "label_media_root": "Medien-Wurzelverzeichnis (Jellyfin Mount):",
        "label_base_url": "Eigene Basis-URL (für Proxy/Streaming):",
        "label_jellyfin_url": "Jellyfin Server-URL:",
        "label_jellyfin_api_key": "Jellyfin API-Schlüssel:",
        "label_default_mode": "Standard-Modus für neue Importe:",
        "label_sync_interval": "Sync-Intervall (Stunden):",
        "chk_use_proxy": "STRM-Streams über lokalen Server leiten (Proxy)",
        "chk_cleanup_expired": "Abgelaufene Beiträge automatisch bereinigen",
        "btn_save_settings": "Einstellungen speichern",
        "btn_test_jellyfin": "Jellyfin Verbindung testen",
        "folder_prefix": "📁",
        "cat_krimi": "Krimi & Spannung",
        "cat_filme": "Spielfilme",
        "cat_kochen": "Kochen & Ernährung",
        "cat_verbraucher": "Verbraucher & Ratgeber",
        "cat_doku": "Dokus & Natur",
        "cat_wissen": "Wissenschaft & Technik",
        "cat_reise": "Reise & Heimat",
        "cat_gesundheit": "Gesundheit & Medizin",
        "cat_satire": "Satire & Comedy",
        "cat_reportage": "Reportagen & Investigativ",
        "cat_kultur": "Kultur, Musik & Theater",
        "cat_kinder": "Kinder & Familie",
        "cat_sport": "Sport & Highlights"
    },
    "en": {
        "nav_catalog": "Public TV (ÖRR)",
        "nav_youtube": "YouTube / URL Import",
        "nav_search": "Mediathek Search",
        "nav_library": "Library",
        "nav_settings": "Settings",
        "progress_working": "Processing...",
        "btn_cancel": "Cancel",
        "msg_cancelled": "Operation cancelled.",
        "msg_catalog_cancelled": "Catalog sync cancelled.",
        "msg_download_cancelled": "Download cancelled.",
        "msg_ready": "Ready",
        "catalog_heading": "Public Broadcasting Catalog (DACH)",
        "catalog_desc": "Automatic sync of ARD, ZDF, Arte, 3sat, KiKa, ORF & SRF directly into your Jellyfin library.",
        "btn_sync_now": "Sync catalog now",
        "chk_active": "Active",
        "chk_auto_sync": "Periodic background synchronization",
        "label_import_type": "Import Mode:",
        "opt_strm": "STRM (0 MB Stream)",
        "opt_mp4": "MP4 Download (Offline)",
        "label_max_episodes": "Max. episodes per show:",
        "btn_save": "Save",
        "btn_save_selection": "Save selection",
        "custom_shows_heading": "Add custom shows to catalog",
        "placeholder_show_title": "Title (e.g. Tatort, heute-show)...",
        "chk_is_movie": "Single movie",
        "btn_add": "Add",
        "no_custom_shows": "No custom shows added.",
        "th_title": "Title",
        "th_folder": "Destination folder",
        "th_action": "Action",
        "th_mode": "Mode",
        "th_date": "Date",
        "th_type": "Type",
        "btn_delete": "Delete",
        "confirm_delete_show": "Do you really want to delete this show and all files from disk?",
        "confirm_delete_entry": "Delete this episode?",
        "search_heading": "Search MediathekViewWeb",
        "search_desc": "Search public broadcasting networks for shows, movies and documentaries.",
        "search_placeholder": "Title, topic or keyword...",
        "channel_placeholder": "Channel (optional)",
        "btn_search": "Search",
        "no_results": "No results found.",
        "search_error": "Search error:",
        "label_entries_count": "items",
        "label_movie": "Movie",
        "label_sub": "Subscribe as series",
        "btn_import": "Import",
        "url_heading": "YouTube & Web Video Import (yt-dlp)",
        "url_desc": "Add any YouTube playlist, channel or single video as a TV series or movie directly to Jellyfin.",
        "label_url": "Video or Playlist URL:",
        "label_custom_title": "Custom Series Title (optional):",
        "placeholder_auto": "Leave empty = Automatic from video",
        "label_category": "Category / Folder:",
        "btn_import_url": "Import URL",
        "subs_heading": "Active Subscriptions (Auto-download new episodes)",
        "no_subs": "No active subscriptions.",
        "btn_sub_cancel": "Cancel subscription",
        "btn_download_season": "Download all episodes as MP4",
        "btn_fetch_all": "Fetch all episodes",
        "btn_fetch_all_title": "Search and import all available episodes of this show",
        "msg_complete_success": "Completion finished",
        "btn_download_single": "Download as MP4",
        "show_entries_toggle": "Show episodes",
        "settings_heading": "System Settings & Jellyfin Integration",
        "label_media_root": "Media root directory (Jellyfin Mount):",
        "label_base_url": "Server Base URL (for streaming/proxy):",
        "label_jellyfin_url": "Jellyfin Server URL:",
        "label_jellyfin_api_key": "Jellyfin API Key:",
        "label_default_mode": "Default mode for new imports:",
        "label_sync_interval": "Sync interval (hours):",
        "chk_use_proxy": "Route STRM streams through local server (Proxy)",
        "chk_cleanup_expired": "Automatically clean up expired entries",
        "btn_save_settings": "Save settings",
        "btn_test_jellyfin": "Test Jellyfin connection",
        "folder_prefix": "📁",
        "cat_krimi": "Crime & Mystery",
        "cat_filme": "Movies & Cinema",
        "cat_kochen": "Cooking & Food",
        "cat_verbraucher": "Consumer & Advice",
        "cat_doku": "Documentaries & Nature",
        "cat_wissen": "Science & Tech",
        "cat_reise": "Travel & Heritage",
        "cat_gesundheit": "Health & Medicine",
        "cat_satire": "Satire & Comedy",
        "cat_reportage": "Investigative Reports",
        "cat_kultur": "Culture, Music & Arts",
        "cat_kinder": "Kids & Family",
        "cat_sport": "Sports Highlights"
    }
}

CATALOG_PRESETS = {
    "krimi": {
        "title_key": "cat_krimi",
        "category": "Serien",
        "is_movie": False,
        "shows": [
            {"title": "Tatort", "channel": "ARD"},
            {"title": "Polizeiruf 110", "channel": "ARD"},
            {"title": "Nord bei Nordwest", "channel": "ARD"},
            {"title": "Der Staatsanwalt", "channel": "ZDF"},
            {"title": "Ein Fall für zwei", "channel": "ZDF"},
            {"title": "Der Tatortreiniger", "channel": "NDR"}
        ]
    },
    "filme": {
        "title_key": "cat_filme",
        "category": "Filme",
        "is_movie": True,
        "shows": [
            {"title": "Filme im Ersten", "channel": "ARD"},
            {"title": "Der Fernsehfilm der Woche", "channel": "ZDF"},
            {"title": "Arte Kino", "channel": "ARTE.DE"},
            {"title": "Spielfilm", "channel": "3sat"}
        ]
    },
    "kochen": {
        "title_key": "cat_kochen",
        "category": "Kochen-Ernaehrung",
        "is_movie": False,
        "shows": [
            {"title": "Die Küchenschlacht", "channel": "ZDF"},
            {"title": "Besseresser", "channel": "ZDF"},
            {"title": "Polettos Kochschule", "channel": "NDR"},
            {"title": "Schmeckt. Perfekt.", "channel": "ZDF"},
            {"title": "Lecker aufs Land", "channel": "SWR"}
        ]
    },
    "verbraucher": {
        "title_key": "cat_verbraucher",
        "category": "Verbraucher",
        "is_movie": False,
        "shows": [
            {"title": "Marktcheck", "channel": "SWR"},
            {"title": "Servicezeit", "channel": "WDR"},
            {"title": "WISO", "channel": "ZDF"},
            {"title": "Markt", "channel": "NDR"},
            {"title": "Super.Markt", "channel": "rbb"}
        ]
    },
    "doku": {
        "title_key": "cat_doku",
        "category": "Dokus",
        "is_movie": False,
        "shows": [
            {"title": "Terra X", "channel": "ZDF"},
            {"title": "Feuer & Flamme", "channel": "WDR"},
            {"title": "Leschs Kosmos", "channel": "ZDF"},
            {"title": "Planet Erde", "channel": ""},
            {"title": "Erlebnis Erde", "channel": "ARD"}
        ]
    },
    "wissen": {
        "title_key": "cat_wissen",
        "category": "Wissen",
        "is_movie": False,
        "shows": [
            {"title": "Quarks", "channel": "WDR"},
            {"title": "42 - Die Antwort auf fast alles", "channel": "ARTE.DE"},
            {"title": "Xenius", "channel": "ARTE.DE"},
            {"title": "Scobel", "channel": "3sat"}
        ]
    },
    "reise": {
        "title_key": "cat_reise",
        "category": "Reise-Heimat",
        "is_movie": False,
        "shows": [
            {"title": "Wunderschön!", "channel": "WDR"},
            {"title": "Eisenbahn-Romantik", "channel": "SWR"},
            {"title": "Landfrauenküche", "channel": "BR"},
            {"title": "Grenzenlos", "channel": ""}
        ]
    },
    "gesundheit": {
        "title_key": "cat_gesundheit",
        "category": "Gesundheit",
        "is_movie": False,
        "shows": [
            {"title": "Die Ernährungs-Docs", "channel": "NDR"},
            {"title": "Hauptsache gesund", "channel": "MDR"},
            {"title": "Visite", "channel": "NDR"},
            {"title": "Praxis Dr. Weiss", "channel": "SWR"}
        ]
    },
    "satire": {
        "title_key": "cat_satire",
        "category": "Satire-Talk",
        "is_movie": False,
        "shows": [
            {"title": "heute-show", "channel": "ZDF"},
            {"title": "ZDF Magazin Royale", "channel": "ZDF"},
            {"title": "Die Anstalt", "channel": "ZDF"},
            {"title": "extra 3", "channel": "NDR"},
            {"title": "Nuhr im Ersten", "channel": "ARD"}
        ]
    },
    "reportage": {
        "title_key": "cat_reportage",
        "category": "Reportagen",
        "is_movie": False,
        "shows": [
            {"title": "STRG_F", "channel": "NDR"},
            {"title": "Y-Kollektiv", "channel": "Radio Bremen"},
            {"title": "Panorama", "channel": "NDR"},
            {"title": "Monitor", "channel": "WDR"},
            {"title": "Die Story im Ersten", "channel": "ARD"}
        ]
    },
    "kultur": {
        "title_key": "cat_kultur",
        "category": "Kultur",
        "is_movie": False,
        "shows": [
            {"title": "Arte Concert", "channel": "ARTE.DE"},
            {"title": "Rockpalast", "channel": "WDR"},
            {"title": "Tracks", "channel": "ARTE.DE"},
            {"title": "Druckfrisch", "channel": "ARD"}
        ]
    },
    "kinder": {
        "title_key": "cat_kinder",
        "category": "Kinder",
        "is_movie": False,
        "shows": [
            {"title": "Die Sendung mit der Maus", "channel": "WDR"},
            {"title": "Löwenzahn", "channel": "ZDF"},
            {"title": "Die Pfefferkörner", "channel": "NDR"},
            {"title": "Checker Tobi", "channel": "BR"},
            {"title": "Wissen macht Ah!", "channel": "WDR"}
        ]
    },
    "sport": {
        "title_key": "cat_sport",
        "category": "Sport",
        "is_movie": False,
        "shows": [
            {"title": "Sportschau", "channel": "ARD"},
            {"title": "das aktuelle sportstudio", "channel": "ZDF"},
            {"title": "Sport Inside", "channel": "WDR"},
            {"title": "Blickpunkt Sport", "channel": "BR"}
        ]
    }
}

DEFAULT_CONFIG = {
    "language": "de",
    "media_root": os.environ.get("MEDIA_ROOT", "/media"),
    "base_url": os.environ.get("BASE_URL", "http://localhost:8082"),
    "jellyfin_url": os.environ.get("JELLYFIN_URL", "http://localhost:8096"),
    "jellyfin_api_key": os.environ.get("JELLYFIN_API_KEY", ""),
    "default_mode": "strm",
    "catalog_mode": "strm",
    "use_proxy_in_strm": False,
    "auto_cleanup_expired": True,
    "sync_interval_hours": 12,
    "catalog_enabled": True,
    "catalog_active_presets": ["filme", "krimi", "doku", "satire", "kochen", "kinder"],
    "catalog_custom_shows": [],
    "catalog_max_episodes_per_show": 10,
    "catalog_auto_sync": True
}


def t(key: str, lang: str = "de") -> str:
    lang_dict = TRANSLATIONS.get(lang, TRANSLATIONS["de"])
    return lang_dict.get(key, TRANSLATIONS["de"].get(key, key))


@app.middleware("http")
async def allow_iframe_middleware(request: Request, call_next):
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = "frame-ancestors *"
    if "X-Frame-Options" in response.headers:
        del response.headers["X-Frame-Options"]
    return response


def run_tracked_cmd(cmd: List[str], timeout: int = 600) -> subprocess.CompletedProcess:
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    with procs_lock:
        active_procs.append(p)
    try:
        stdout, stderr = p.communicate(timeout=timeout)
        return subprocess.CompletedProcess(cmd, p.returncode, stdout, stderr)
    except subprocess.TimeoutExpired:
        p.kill()
        raise
    finally:
        with procs_lock:
            if p in active_procs:
                active_procs.remove(p)


def normalize_title(show_title: str, ep_title: str) -> str:
    t_val = ep_title or ''
    t_val = re.sub(r'[\(\[\{]\s*(?:hörfassung|audiodeskription|ad|dgs|gebärdensprache|barrierefrei|untertitel|ov|omdu|originalversion)\s*[\)\]\}]', '', t_val, flags=re.IGNORECASE)
    s_esc = re.escape(show_title.strip())
    t_val = re.sub(r'^' + s_esc + r'(?:\s*[\(\[]?\d+[\)\]]?)?\s*[:\-\|]\s*', '', t_val, flags=re.IGNORECASE)
    t_val = re.sub(r'^(?:zdf|ard|ndr|wdr|mdr|swr|br|hr|rbb|arte|3sat)\s*besseresser\s*[:\-\|]\s*', '', t_val, flags=re.IGNORECASE)
    t_val = re.sub(r'^besseresser\s*[:\-\|]\s*', '', t_val, flags=re.IGNORECASE)
    t_val = re.sub(r'^(?:folge|episode|s\d+\s*e\d+)\s*[:\-\|\s]?\s*\d*\s*[:\-\|]?\s*', '', t_val, flags=re.IGNORECASE)
    t_val = re.sub(r'^\(\d+\)\s*[:\-\|]?\s*', '', t_val, flags=re.IGNORECASE)
    t_val = re.sub(r'[\s\(]+(?:vom\s+)?\d{1,2}\.\d{1,2}\.\d{2,4}[\)]?', '', t_val, flags=re.IGNORECASE)
    t_val = re.sub(r'\s+', ' ', t_val).strip(' -:.,')
    return t_val.lower() or (ep_title or '').lower().strip()


def clean_display_title(show_title: str, ep_title: str) -> str:
    t_val = (ep_title or '').strip()
    t_val = re.sub(r'[\(\[\{]\s*(?:hörfassung|audiodeskription|ad|dgs|gebärdensprache|barrierefrei|untertitel|ov|omdu|originalversion)\s*[\)\]\}]', '', t_val, flags=re.IGNORECASE)
    s_esc = re.escape(show_title.strip())
    t_val = re.sub(r'^' + s_esc + r'(?:\s*[\(\[]?\d+[\)\]]?)?\s*[:\-\|]\s*', '', t_val, flags=re.IGNORECASE)
    t_val = re.sub(r'^(?:zdf|ard|ndr|wdr|mdr|swr|br|hr|rbb|arte|3sat)\s*besseresser\s*[:\-\|]\s*', '', t_val, flags=re.IGNORECASE)
    t_val = re.sub(r'^besseresser\s*[:\-\|]\s*', '', t_val, flags=re.IGNORECASE)
    t_val = re.sub(r'^(?:folge|episode|s\d+\s*e\d+)\s*[:\-\|\s]?\s*\d*\s*[:\-\|]?\s*', '', t_val, flags=re.IGNORECASE)
    t_val = re.sub(r'^\(\d+\)\s*[:\-\|]?\s*', '', t_val, flags=re.IGNORECASE)
    t_val = re.sub(r'[\s\(]+(?:vom\s+)?\d{1,2}\.\d{1,2}\.\d{2,4}[\)]?', '', t_val, flags=re.IGNORECASE)
    t_val = re.sub(r'\s+', ' ', t_val).strip(' -:.,')
    return t_val or (ep_title or 'Unbenannt').strip()


def is_accessibility_version(item: dict) -> bool:
    t_text = (item.get("title") or "") + " " + (item.get("description") or "")
    return bool(re.search(r'hörfassung|audiodeskription|gebärdensprache|\bdgs\b', t_text, re.IGNORECASE))


def load_config() -> dict:
    cfg = DEFAULT_CONFIG.copy()
    if CONFIG_FILE.exists():
        try:
            cfg.update(json.loads(CONFIG_FILE.read_text(encoding="utf-8")))
        except Exception:
            pass
    if not cfg.get("language") or cfg.get("language") not in ("en", "de"):
        cfg["language"] = "de"
    if os.environ.get("BASE_URL"):
        cfg["base_url"] = os.environ.get("BASE_URL")
    if os.environ.get("JELLYFIN_URL"):
        cfg["jellyfin_url"] = os.environ.get("JELLYFIN_URL")
    if os.environ.get("JELLYFIN_API_KEY"):
        cfg["jellyfin_api_key"] = os.environ.get("JELLYFIN_API_KEY")
    return cfg


def save_config(cfg: dict):
    with state_lock:
        CONFIG_FILE.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")


def load_state() -> dict:
    state = {"entries": {}, "subscriptions": {}}
    if STATE_FILE.exists():
        try:
            state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            state = {"entries": {}, "subscriptions": {}}

    entries = state.get("entries", {})
    cleaned_entries = {}
    changed = False

    for eid, ent in entries.items():
        f_path = Path(ent.get("file_path", ""))
        b_path = Path(ent.get("base_path", ""))
        file_exists = (f_path.exists() and f_path.is_file()) or b_path.with_suffix(".strm").exists() or b_path.with_suffix(".mp4").exists()
        if not file_exists:
            changed = True
            continue

        prov = ent.get("provider") or "Mediathek"
        s_title = ent.get("show") or "Unbekannt"
        raw_t = ent.get("title") or ""
        norm_s = s_title.strip().lower()
        norm_e = normalize_title(s_title, raw_t)
        key = (prov.lower(), norm_s, norm_e)

        clean_t = clean_display_title(s_title, raw_t)
        if clean_t != raw_t:
            ent["title"] = clean_t
            changed = True

        if key not in cleaned_entries:
            cleaned_entries[key] = (eid, ent)
        else:
            prev_eid, prev_ent = cleaned_entries[key]
            # Behalte die MP4-Version vor STRM
            if ent.get("mode") == "mp4" and prev_ent.get("mode") != "mp4":
                try:
                    Path(prev_ent.get("file_path", "")).unlink(missing_ok=True)
                except Exception:
                    pass
                cleaned_entries[key] = (eid, ent)
                changed = True
            else:
                try:
                    Path(ent.get("file_path", "")).unlink(missing_ok=True)
                except Exception:
                    pass
                changed = True

    if changed:
        state["entries"] = {eid: ent for eid, ent in cleaned_entries.values()}
        save_state(state)

    return state


def save_state(state: dict):
    with state_lock:
        STATE_FILE.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")


def sanitize_filename(name: str, max_len: int = 100) -> str:
    cleaned = re.sub(r'[\\/*?:"<>|]', "", name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(". ")
    return cleaned[:max_len].strip() or "Unbenannt"


def make_entry_id(seed: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]", "_", seed)
    return cleaned[:80]


def jellyfin_request(method: str, path: str, cfg: dict, json_data: dict = None) -> requests.Response:
    url = f"{cfg['jellyfin_url'].rstrip('/')}{path}"
    headers = {"X-Emby-Token": cfg.get("jellyfin_api_key", "")}
    return requests.request(method, url, headers=headers, json=json_data, timeout=8)


def trigger_jellyfin_refresh(cfg: dict):
    if not cfg.get("jellyfin_api_key"):
        return
    try:
        jellyfin_request("POST", "/Library/Refresh", cfg)
    except Exception as e:
        print(f"[Jellyfin Refresh Error] {e}")


def query_mediathek(query: str, channel: str = "", size: int = 50) -> List[dict]:
    queries = [{"fields": ["topic", "title"], "query": query}]
    if channel.strip():
        queries.append({"fields": ["channel"], "query": channel.strip()})

    payload = {
        "queries": queries,
        "sortBy": "timestamp",
        "sortOrder": "desc",
        "size": size,
        "offset": 0
    }
    try:
        resp = requests.post(MVW_API_URL, json=payload, headers={"User-Agent": USER_AGENT}, timeout=12)
        resp.raise_for_status()
        return resp.json().get("result", {}).get("results", [])
    except Exception as e:
        print(f"[MVW Error] {e}")
        return []


def pick_best_mvw_url(item: dict) -> str:
    return item.get("url_video_hd") or item.get("url_video") or item.get("url_video_low") or item.get("url_website") or item.get("webpage_url") or item.get("url") or item.get("direct_url") or ""


def write_tvshow_nfo(show_dir: Path, title: str, studio: str, plot: str = ""):
    nfo_path = show_dir / "tvshow.nfo"
    if nfo_path.exists():
        return
    xml = f"""<?xml version="1.0" encoding="utf-8" standalone="yes"?>
<tvshow>
  <title>{xml_escape(title)}</title>
  <studio>{xml_escape(studio)}</studio>
  <plot>{xml_escape(plot or f"Importiert aus {studio}")}</plot>
</tvshow>
"""
    nfo_path.write_text(xml, encoding="utf-8")


def write_episode_nfo(
    nfo_path: Path,
    title: str,
    season: int,
    episode: int,
    plot: str,
    aired: str,
    studio: str,
    runtime_min: int
):
    xml = f"""<?xml version="1.0" encoding="utf-8" standalone="yes"?>
<episodedetails>
  <title>{xml_escape(title)}</title>
  <season>{season}</season>
  <episode>{episode}</episode>
  <plot>{xml_escape(plot or "")}</plot>
  <aired>{xml_escape(aired)}</aired>
  <studio>{xml_escape(studio)}</studio>
  <runtime>{runtime_min}</runtime>
</episodedetails>
"""
    nfo_path.write_text(xml, encoding="utf-8")


def write_movie_nfo(
    nfo_path: Path,
    title: str,
    plot: str,
    aired: str,
    studio: str,
    runtime_min: int
):
    year = aired[:4] if len(aired) >= 4 else ""
    xml = f"""<?xml version="1.0" encoding="utf-8" standalone="yes"?>
<movie>
  <title>{xml_escape(title)}</title>
  <year>{xml_escape(year)}</year>
  <plot>{xml_escape(plot or "")}</plot>
  <premiered>{xml_escape(aired)}</premiered>
  <studio>{xml_escape(studio)}</studio>
  <runtime>{runtime_min}</runtime>
</movie>
"""
    nfo_path.write_text(xml, encoding="utf-8")


def download_file_stream(url: str, dest: Path) -> bool:
    try:
        with requests.get(url, headers={"User-Agent": USER_AGENT}, stream=True, timeout=30) as r:
            r.raise_for_status()
            with open(dest, "wb") as f:
                for chunk in r.iter_content(chunk_size=1024 * 1024):
                    if cancel_requested.is_set():
                        dest.unlink(missing_ok=True)
                        return False
                    if chunk:
                        f.write(chunk)
        return True
    except Exception as e:
        print(f"[Download Stream Error] {url}: {e}")
        dest.unlink(missing_ok=True)
        return False


def fetch_thumbnail(item_url: str, dest: Path, stream_url: str = "") -> bool:
    if dest.exists() and dest.stat().st_size > 1000:
        return True

    # Stufe 1: Direkter Download falls Bild-URL angegeben
    if item_url and any(item_url.lower().endswith(ext) for ext in (".jpg", ".jpeg", ".png", ".webp")):
        try:
            with requests.get(item_url, headers={"User-Agent": USER_AGENT}, timeout=8) as r:
                if r.status_code == 200 and len(r.content) > 1000:
                    dest.write_bytes(r.content)
                    return True
        except Exception:
            pass

    # Stufe 2: yt-dlp Metadaten Thumbnail-Extraktion
    target_page = item_url if (item_url and item_url.startswith("http")) else stream_url
    if target_page and target_page.startswith("http"):
        try:
            cmd = ["yt-dlp", "--no-warnings", "--write-thumbnail", "--skip-download", "-o", str(dest.with_suffix("")), target_page]
            res = run_tracked_cmd(cmd, timeout=15)
            if res.returncode == 0:
                for ext in (".jpg", ".jpeg", ".png", ".webp"):
                    candidate = dest.with_suffix(ext)
                    if candidate.exists() and candidate.stat().st_size > 1000:
                        if candidate != dest:
                            shutil.move(str(candidate), str(dest))
                        return True
        except Exception:
            pass

    # Stufe 3: Schneller Frame-Grab mit ffmpeg
    if stream_url and stream_url.startswith("http") and not dest.exists():
        try:
            cmd = [
                "ffmpeg", "-y",
                "-ss", "00:01:00",
                "-i", stream_url,
                "-vframes", "1",
                "-q:v", "2",
                str(dest)
            ]
            res = run_tracked_cmd(cmd, timeout=12)
            if res.returncode == 0 and dest.exists() and dest.stat().st_size > 1000:
                return True
        except Exception:
            pass

    return False


def ensure_category_art(cat_dir: Path, thumb_src: Path):
    if not thumb_src or not thumb_src.exists():
        return
    for art_name in ("poster.jpg", "folder.jpg"):
        art_dest = cat_dir / art_name
        if not art_dest.exists():
            try:
                shutil.copy2(thumb_src, art_dest)
            except Exception:
                pass


def extract_season_episode(text: str, default_ep: int = 1) -> tuple[int, int]:
    if not text:
        return 1, default_ep
    
    # 1. S02E05, S2E5, S02/E05, S2.E5, S2_E5
    m = re.search(r'\bS(\d{1,2})[\s\.\-_/]*E(\d{1,3})\b', text, re.IGNORECASE)
    if m:
        return max(1, int(m.group(1))), max(1, int(m.group(2)))
        
    # 2. Staffel 2, Folge 5 / Staffel 2 Episode 5 / Season 2 Episode 5
    m = re.search(r'\b(?:Staffel|Season)\s*(\d{1,2})(?:[^\w\d]+(?:Folge|Episode)\s*(\d{1,3}))?', text, re.IGNORECASE)
    if m:
        s = max(1, int(m.group(1)))
        e = max(1, int(m.group(2))) if m.group(2) else default_ep
        return s, e
        
    # 3. Standalone 'Staffel 2' / 'Season 2'
    m = re.search(r'\b(?:Staffel|Season)\s*(\d{1,2})\b', text, re.IGNORECASE)
    if m:
        return max(1, int(m.group(1))), default_ep
        
    # 4. Standalone 'Folge 15' / 'Episode 15'
    m = re.search(r'\b(?:Folge|Episode)\s*(\d{1,3})\b', text, re.IGNORECASE)
    if m:
        return 1, max(1, int(m.group(1)))
        
    return 1, default_ep

def download_subtitle(sub_url: str, base_path: Path):
    if not sub_url:
        return
    for ext in (".de.srt", ".de.vtt"):
        sub_file = base_path.with_suffix(ext)
        if sub_file.exists():
            return
    try:
        with requests.get(sub_url, headers={"User-Agent": USER_AGENT}, timeout=8) as r:
            if r.status_code == 200:
                is_vtt = "vtt" in sub_url.lower() or "WEBVTT" in r.text[:20]
                ext = ".de.vtt" if is_vtt else ".de.srt"
                base_path.with_suffix(ext).write_text(r.text, encoding="utf-8")
    except Exception as e:
        print(f"[Subtitle Error] {sub_url}: {e}")


def import_mediathek_items(
    show_title: str,
    channel: str,
    items: List[dict],
    mode: str = "strm",
    subscribe: bool = False,
    category: str = "Serien",
    is_movie: bool = False,
    provider: str = "Mediathek"
):
    cfg = load_config()
    lang = cfg.get("language", "de")
    media_root = Path(cfg.get("media_root", "/media"))
    target_category_dir = media_root / sanitize_filename(category or "Serien")
    target_category_dir.mkdir(parents=True, exist_ok=True)

    state = load_state()

    if subscribe and not is_movie:
        sub_id = make_entry_id(f"sub_{show_title}_{channel}")
        state["subscriptions"][sub_id] = {
            "id": sub_id,
            "show": show_title,
            "channel": channel,
            "mode": mode,
            "category": category,
            "is_movie": False,
            "created_at": int(time.time())
        }
        save_state(state)

    filtered_items = [it for it in items if not is_accessibility_version(it)] or items

    seen_norms = set()
    deduped_items = []
    for it in filtered_items:
        raw_t = it.get("title") or show_title
        norm = normalize_title(show_title, raw_t)
        if norm not in seen_norms:
            seen_norms.add(norm)
            deduped_items.append(it)

    progress_state.update({
        "active": True,
        "percent": 0,
        "done": 0,
        "total": len(deduped_items),
        "current": show_title,
        "last_msg": ""
    })

    try:
        if is_movie:
            for idx, it in enumerate(deduped_items, start=1):
                if cancel_requested.is_set():
                    progress_state["last_msg"] = t("msg_cancelled", lang)
                    break

                raw_title = it.get("title") or show_title
                movie_title = clean_display_title(show_title, raw_title)
                stream_url = pick_best_mvw_url(it) or it.get("url_video") or it.get("url_website") or ""
                if not stream_url:
                    continue

                ts = it.get("timestamp") or 0
                aired = datetime.fromtimestamp(ts).strftime("%Y-%m-%d") if ts else ""
                year = aired[:4] if aired else ""
                duration_min = max(1, int((it.get("duration") or 0) / 60))

                folder_name = sanitize_filename(f"{movie_title} ({year})" if year else movie_title)
                movie_dir = target_category_dir / folder_name
                movie_dir.mkdir(parents=True, exist_ok=True)

                base_name = folder_name
                base_path = movie_dir / base_name

                entry_id = make_entry_id(f"mov_{sanitize_filename(movie_title)}")
                progress_state["current"] = f"{movie_title} ({idx}/{len(deduped_items)})"

                actual_mode = mode
                media_file = base_path.with_suffix(".strm")

                if mode == "mp4":
                    mp4_file = base_path.with_suffix(".mp4")
                    if not mp4_file.exists():
                        ok = download_file_stream(stream_url, mp4_file)
                        if ok:
                            media_file = mp4_file
                            base_path.with_suffix(".strm").unlink(missing_ok=True)
                        else:
                            actual_mode = "strm"
                    else:
                        media_file = mp4_file

                if actual_mode == "strm":
                    strm_file = base_path.with_suffix(".strm")
                    if not cfg.get("use_proxy_in_strm", False):
                        strm_file.write_text(stream_url + "\n", encoding="utf-8")
                    else:
                        proxy_url = f"{cfg.get('base_url', '').rstrip('/')}/play/{entry_id}"
                        strm_file.write_text(proxy_url + "\n", encoding="utf-8")
                    media_file = strm_file

                write_movie_nfo(
                    base_path.with_suffix(".nfo"),
                    title=movie_title,
                    plot=it.get("description", ""),
                    aired=aired,
                    studio=channel or it.get("channel", "Mediathek"),
                    runtime_min=duration_min
                )
                download_subtitle(it.get("url_subtitle", ""), base_path)

                poster_file = movie_dir / "poster.jpg"
                if fetch_thumbnail(it.get("url_website", ""), poster_file, stream_url):
                    ensure_category_art(target_category_dir, poster_file)

                state["entries"][entry_id] = {
                    "id": entry_id,
                    "source": "mediathek",
                    "provider": provider,
                    "show": show_title,
                    "channel": channel or it.get("channel", ""),
                    "title": movie_title,
                    "mode": actual_mode,
                    "category": category,
                    "is_movie": True,
                    "file_path": str(media_file),
                    "base_path": str(base_path),
                    "direct_url": stream_url,
                    "page_url": it.get("url_website", ""),
                    "subtitle_url": it.get("url_subtitle", ""),
                    "aired": aired,
                    "added_at": int(time.time())
                }
                save_state(state)
                progress_state["done"] = idx
                progress_state["percent"] = int((idx / max(1, len(deduped_items))) * 100)

        else:
            folder_name = sanitize_filename(show_title)
            show_dir = target_category_dir / folder_name
            show_dir.mkdir(parents=True, exist_ok=True)

            write_tvshow_nfo(
                show_dir,
                title=show_title,
                studio=channel or "Mediathek",
                plot=deduped_items[0].get("description", "") if deduped_items else ""
            )

            for idx, it in enumerate(deduped_items, start=1):
                if cancel_requested.is_set():
                    progress_state["last_msg"] = t("msg_cancelled", lang)
                    break

                raw_ep_title = it.get("title") or f"Folge {idx}"
                ep_title = clean_display_title(show_title, raw_ep_title)
                stream_url = pick_best_mvw_url(it) or it.get("url_video") or it.get("url_website") or ""
                if not stream_url:
                    continue

                season_num, ep_num = extract_season_episode(raw_ep_title, default_ep=idx)
                season_dir = show_dir / f"Season {season_num:02d}"
                season_dir.mkdir(parents=True, exist_ok=True)

                safe_ep = sanitize_filename(ep_title, max_len=80)
                base_name = f"{sanitize_filename(show_title, max_len=45)} - S{season_num:02d}E{ep_num:02d} - {safe_ep}"
                base_path = season_dir / base_name

                entry_id = make_entry_id(f"mvw_{sanitize_filename(show_title)}_{normalize_title(show_title, ep_title)}")

                ts = it.get("timestamp") or 0
                aired = datetime.fromtimestamp(ts).strftime("%Y-%m-%d") if ts else ""
                duration_min = max(1, int((it.get("duration") or 0) / 60))

                progress_state["current"] = f"{ep_title} ({idx}/{len(deduped_items)})"

                actual_mode = mode
                media_file = base_path.with_suffix(".strm")

                if mode == "mp4":
                    mp4_file = base_path.with_suffix(".mp4")
                    if not mp4_file.exists():
                        ok = download_file_stream(stream_url, mp4_file)
                        if ok:
                            media_file = mp4_file
                            base_path.with_suffix(".strm").unlink(missing_ok=True)
                        else:
                            actual_mode = "strm"
                    else:
                        media_file = mp4_file

                if actual_mode == "strm":
                    strm_file = base_path.with_suffix(".strm")
                    if not cfg.get("use_proxy_in_strm", False):
                        strm_file.write_text(stream_url + "\n", encoding="utf-8")
                    else:
                        proxy_url = f"{cfg.get('base_url', '').rstrip('/')}/play/{entry_id}"
                        strm_file.write_text(proxy_url + "\n", encoding="utf-8")
                    media_file = strm_file

                write_episode_nfo(
                    base_path.with_suffix(".nfo"),
                    title=ep_title,
                    season=season_num,
                    episode=ep_num,
                    plot=it.get("description", ""),
                    aired=aired,
                    studio=channel or it.get("channel", "Mediathek"),
                    runtime_min=duration_min
                )
                download_subtitle(it.get("url_subtitle", ""), base_path)

                thumb_file = base_path.with_name(base_path.stem + "-thumb.jpg")
                if fetch_thumbnail(it.get("url_website", ""), thumb_file, stream_url):
                    ensure_category_art(target_category_dir, thumb_file)
                    for art_name in ("poster.jpg", "backdrop.jpg", f"season{season_num:02d}-poster.jpg"):
                        art_path = show_dir / art_name
                        if not art_path.exists():
                            shutil.copy2(thumb_file, art_path)
                    for s_art in ("folder.jpg", "poster.jpg"):
                        s_art_path = season_dir / s_art
                        if not s_art_path.exists():
                            shutil.copy2(thumb_file, s_art_path)

                state["entries"][entry_id] = {
                    "id": entry_id,
                    "source": "mediathek",
                    "provider": provider,
                    "show": show_title,
                    "channel": channel or it.get("channel", ""),
                    "title": ep_title,
                    "mode": actual_mode,
                    "category": category,
                    "is_movie": False,
                    "file_path": str(media_file),
                    "base_path": str(base_path),
                    "direct_url": stream_url,
                    "page_url": it.get("url_website", ""),
                    "subtitle_url": it.get("url_subtitle", ""),
                    "aired": aired,
                    "added_at": int(time.time())
                }
                save_state(state)

                progress_state["done"] = idx
                progress_state["percent"] = int((idx / max(1, len(deduped_items))) * 100)

        trigger_jellyfin_refresh(cfg)
        if not cancel_requested.is_set():
            progress_state["last_msg"] = f"OK: {show_title} ({len(deduped_items)})"
    except Exception as e:
        progress_state["last_msg"] = f"Error: {e}"
    finally:
        progress_state["active"] = False


def import_custom_url(
    url: str,
    custom_show_name: str = "",
    mode: str = "strm",
    category: str = "YouTube"
):
    cfg = load_config()
    lang = cfg.get("language", "de")
    media_root = Path(cfg.get("media_root", "/media"))
    state = load_state()

    target_category_dir = media_root / sanitize_filename(category or "YouTube")
    target_category_dir.mkdir(parents=True, exist_ok=True)

    progress_state.update({
        "active": True,
        "percent": 0,
        "done": 0,
        "total": 1,
        "current": t("progress_working", lang),
        "last_msg": ""
    })

    try:
        cmd_meta = ["yt-dlp", "-J", "--flat-playlist", url]
        res = run_tracked_cmd(cmd_meta, timeout=40)
        if res.returncode != 0:
            raise ValueError(f"yt-dlp: {res.stderr[:200]}")

        meta = json.loads(res.stdout)
        is_playlist = "entries" in meta and bool(meta["entries"])
        raw_items = meta["entries"] if is_playlist else [meta]

        detected_title = custom_show_name.strip() or meta.get("title") or "YouTube Import"
        folder_name = sanitize_filename(detected_title)
        show_dir = target_category_dir / folder_name
        season_dir = show_dir / "Season 01"
        season_dir.mkdir(parents=True, exist_ok=True)

        write_tvshow_nfo(show_dir, title=detected_title, studio=meta.get("extractor_key") or "YouTube", plot=meta.get("description", ""))

        progress_state["total"] = len(raw_items)

        for idx, it in enumerate(raw_items, start=1):
            if cancel_requested.is_set():
                progress_state["last_msg"] = t("msg_cancelled", lang)
                break

            ep_title = clean_display_title(detected_title, it.get("title") or f"Video {idx}")
            item_url = it.get("webpage_url") or it.get("url") or url
            progress_state["current"] = f"{ep_title} ({idx}/{len(raw_items)})"

            entry_id = make_entry_id(f"yt_{it.get('id', idx)}_{idx}")
            safe_ep = sanitize_filename(ep_title, max_len=80)
            base_name = f"{sanitize_filename(detected_title, max_len=60)} - S01E{idx:02d} - {safe_ep}"
            base_path = season_dir / base_name

            upload_date = it.get("upload_date") or ""
            aired = f"{upload_date[:4]}-{upload_date[4:6]}-{upload_date[6:8]}" if len(upload_date) == 8 else ""
            duration_min = max(1, int((it.get("duration") or 0) / 60))

            actual_mode = mode
            media_file = base_path.with_suffix(".strm")

            if mode == "mp4":
                mp4_file = base_path.with_suffix(".mp4")
                if not mp4_file.exists():
                    dl_cmd = [
                        "yt-dlp",
                        "-f", "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
                        "--no-warnings",
                        "-o", str(mp4_file),
                        item_url
                    ]
                    dl_res = run_tracked_cmd(dl_cmd, timeout=600)
                    if dl_res.returncode == 0 and mp4_file.exists():
                        media_file = mp4_file
                        base_path.with_suffix(".strm").unlink(missing_ok=True)
                    else:
                        actual_mode = "strm"
                else:
                    media_file = mp4_file

            if actual_mode == "strm":
                strm_file = base_path.with_suffix(".strm")
                proxy_url = f"{cfg.get('base_url', '').rstrip('/')}/play/{entry_id}"
                strm_file.write_text(proxy_url + "\n", encoding="utf-8")
                media_file = strm_file

            write_episode_nfo(
                base_path.with_suffix(".nfo"),
                title=ep_title,
                season=1,
                episode=idx,
                plot=it.get("description", ""),
                aired=aired,
                studio=it.get("extractor_key") or "YouTube",
                runtime_min=duration_min
            )

            thumb_file = base_path.with_name(base_path.stem + "-thumb.jpg")
            if fetch_thumbnail(item_url, thumb_file):
                for art_name in ("poster.jpg", "backdrop.jpg", "season01-poster.jpg"):
                    art_path = show_dir / art_name
                    if not art_path.exists():
                        shutil.copy2(thumb_file, art_path)

            state["entries"][entry_id] = {
                "id": entry_id,
                "source": "youtube",
                "provider": "YouTube",
                "show": detected_title,
                "channel": it.get("extractor_key") or "YouTube",
                "title": ep_title,
                "mode": actual_mode,
                "category": category,
                "is_movie": False,
                "file_path": str(media_file),
                "base_path": str(base_path),
                "direct_url": "",
                "page_url": item_url,
                "subtitle_url": "",
                "aired": aired,
                "added_at": int(time.time())
            }
            save_state(state)

            progress_state["done"] = idx
            progress_state["percent"] = int((idx / max(1, len(raw_items))) * 100)

        trigger_jellyfin_refresh(cfg)
        if not cancel_requested.is_set():
            progress_state["last_msg"] = f"OK: {detected_title} ({len(raw_items)})"
    except Exception as e:
        progress_state["last_msg"] = f"Error: {e}"
    finally:
        progress_state["active"] = False


def resolve_stream_url(entry: dict) -> Optional[str]:
    now = time.time()
    entry_id = entry["id"]

    cached = stream_cache.get(entry_id)
    if cached and cached.get("expires", 0) > now:
        return cached["url"]

    direct = entry.get("direct_url") or ""
    page = entry.get("page_url") or ""

    is_direct_media = direct.startswith("http") and (
        ".mp4" in direct.lower() or
        ".m3u8" in direct.lower() or
        "mediathekviewweb" in direct.lower() or
        "daserste" in direct.lower() or
        "zdf.de" in direct.lower() or
        "arte.tv" in direct.lower()
    )

    if is_direct_media:
        return direct

    # Web portal stream (z.B. YouTube) -> Auflösen per yt-dlp
    target_url = page if (page and page.startswith("http")) else direct
    if target_url and target_url.startswith("http"):
        try:
            cmd = ["yt-dlp", "-g", "--no-warnings", target_url]
            res = run_tracked_cmd(cmd, timeout=30)
            lines = [ln.strip() for ln in res.stdout.splitlines() if ln.strip().startswith("http")]
            if lines:
                stream_cache[entry_id] = {"url": lines[0], "expires": now + 3600}
                return lines[0]
        except Exception as e:
            print(f"[Resolve Stream Error] {entry_id}: {e}")

    return direct or None


def download_single_entry_mp4(entry: dict) -> bool:
    try:
        base = Path(entry["base_path"])
        mp4_file = base.with_suffix(".mp4")
        if mp4_file.exists() and mp4_file.stat().st_size > 10000:
            base.with_suffix(".strm").unlink(missing_ok=True)
            return True

        ok = False
        if entry.get("direct_url"):
            ok = download_file_stream(entry["direct_url"], mp4_file)
        if not ok and entry.get("page_url") and not cancel_requested.is_set():
            cmd = ["yt-dlp", "-f", "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best", "-o", str(mp4_file), entry["page_url"]]
            res = run_tracked_cmd(cmd, timeout=600)
            ok = res.returncode == 0 and mp4_file.exists()
        if ok:
            base.with_suffix(".strm").unlink(missing_ok=True)
            return True
    except Exception as e:
        print(f"[Download Error] {entry.get('title')}: {e}")
    return False


def run_show_download_all(show_name: str):
    cancel_requested.clear()
    cfg = load_config()
    lang = cfg.get("language", "de")
    progress_state.update({
        "active": True,
        "percent": 0,
        "done": 0,
        "total": 1,
        "current": show_name,
        "last_msg": ""
    })

    clean_target = re.sub(r"\s*\([^\)]+\)$", "", show_name).strip().lower()

    try:
        st = load_state()
        to_download = []
        for eid, entry in st.get("entries", {}).items():
            e_show = re.sub(r"\s*\([^\)]+\)$", "", entry.get("show") or "").strip().lower()
            if e_show == clean_target and entry.get("mode") != "mp4":
                to_download.append(entry)

        progress_state["total"] = len(to_download)
        if not to_download:
            progress_state["last_msg"] = f"Keine STRM-Folgen für {show_name} gefunden."
            return

        downloaded = 0
        for idx, entry in enumerate(to_download, start=1):
            if cancel_requested.is_set():
                progress_state["last_msg"] = t("msg_download_cancelled", lang)
                break

            progress_state["current"] = f"{entry.get('title')} ({idx}/{len(to_download)})"
            progress_state["done"] = idx
            progress_state["percent"] = int((idx / len(to_download)) * 100)

            if download_single_entry_mp4(entry):
                entry["mode"] = "mp4"
                entry["file_path"] = str(Path(entry["base_path"]).with_suffix(".mp4"))
                downloaded += 1

        for sub in st.get("subscriptions", {}).values():
            s_show = re.sub(r"\s*\([^\)]+\)$", "", sub.get("show") or "").strip().lower()
            if s_show == clean_target:
                sub["mode"] = "mp4"
        save_state(st)

        trigger_jellyfin_refresh(cfg)
        if not cancel_requested.is_set():
            progress_state["last_msg"] = f"OK: {show_name} ({downloaded}/{len(to_download)})"
    finally:
        progress_state["active"] = False


def run_subscription_sync():
    cfg = load_config()
    state = load_state()
    subs = list(state.get("subscriptions", {}).values())

    for sub in subs:
        if cancel_requested.is_set():
            break
        try:
            results = query_mediathek(sub["show"], channel=sub.get("channel", ""), size=50)
            exact = [r for r in results if r.get("topic", "").lower() == sub["show"].lower()]
            if exact:
                import_mediathek_items(
                    sub["show"],
                    sub.get("channel", ""),
                    exact,
                    sub.get("mode", "strm"),
                    subscribe=True,
                    category=sub.get("category", "Serien"),
                    is_movie=sub.get("is_movie", False)
                )
        except Exception as e:
            print(f"[Abo-Sync] {sub['show']}: {e}")

    if cfg.get("auto_cleanup_expired", True):
        state = load_state()
        changed = False
        for eid, entry in list(state.get("entries", {}).items()):
            if entry.get("mode") == "strm" and entry.get("direct_url"):
                try:
                    head = requests.head(entry["direct_url"], timeout=6, allow_redirects=True)
                    if head.status_code in (404, 410):
                        Path(entry["file_path"]).unlink(missing_ok=True)
                        base = Path(entry["base_path"])
                        base.with_suffix(".nfo").unlink(missing_ok=True)
                        del state["entries"][eid]
                        changed = True
                except Exception:
                    pass
        if changed:
            save_state(state)
            trigger_jellyfin_refresh(cfg)


def run_catalog_sync():
    cancel_requested.clear()
    cfg = load_config()
    lang = cfg.get("language", "de")
    if not cfg.get("catalog_enabled", True):
        return

    cat_mode = cfg.get("catalog_mode", "strm")
    max_eps = max(1, int(cfg.get("catalog_max_episodes_per_show", 10)))

    active_presets = cfg.get("catalog_active_presets", ["filme", "krimi", "doku", "satire", "kochen", "kinder"])
    for p_key in active_presets:
        if cancel_requested.is_set():
            break
        if p_key in CATALOG_PRESETS:
            p_data = CATALOG_PRESETS[p_key]
            for s in p_data["shows"]:
                if cancel_requested.is_set():
                    break
                try:
                    results = query_mediathek(s["title"], channel=s.get("channel", ""), size=max_eps * 2)
                    exact = [r for r in results if r.get("topic", "").strip().lower() == s["title"].strip().lower()]
                    if not exact:
                        exact = results[:max_eps]
                    if exact:
                        import_mediathek_items(
                            s["title"],
                            s.get("channel", ""),
                            exact,
                            mode=cat_mode,
                            subscribe=True,
                            category=p_data["category"],
                            is_movie=p_data.get("is_movie", False),
                            provider="Mediathek"
                        )
                except Exception as e:
                    print(f"[Sync Mediathek Error] {s['title']}: {e}")

    # Benutzerdefinierte Sendungen synchronisieren
    for cs in cfg.get("catalog_custom_shows", []):
        if cancel_requested.is_set():
            break
        c_title = cs if isinstance(cs, str) else cs.get("title", "")
        c_cat = "Serien" if isinstance(cs, str) else cs.get("category", "Serien")
        c_movie = False if isinstance(cs, str) else cs.get("is_movie", False)
        if c_title:
            try:
                results = query_mediathek(c_title, size=max_eps * 2)
                exact = [r for r in results if r.get("topic", "").strip().lower() == c_title.strip().lower()]
                if not exact:
                    exact = results[:max_eps]
                if exact:
                    import_mediathek_items(
                        c_title,
                        "",
                        exact,
                        mode=cat_mode,
                        subscribe=True,
                        category=c_cat,
                        is_movie=c_movie,
                        provider="Mediathek"
                    )
            except Exception as e:
                print(f"[Sync Custom Show Error] {c_title}: {e}")

    trigger_jellyfin_refresh(cfg)
    if not cancel_requested.is_set():
        progress_state["last_msg"] = f"OK: Mediathek-Sync ({cat_mode.upper()})"
    progress_state["active"] = False


def background_loop():
    while True:
        cfg = load_config()
        interval = max(1, int(cfg.get("sync_interval_hours", 12)))
        time.sleep(interval * 3600)
        run_subscription_sync()
        if cfg.get("catalog_enabled", True) and cfg.get("catalog_auto_sync", True):
            run_catalog_sync()


threading.Thread(target=background_loop, daemon=True).start()


@app.get("/play/{entry_id}")
def play_proxy(entry_id: str):
    state = load_state()
    clean_id = entry_id.replace(".ts", "").replace(".strm", "")
    entry = state["entries"].get(clean_id) or state["entries"].get(entry_id)
    if not entry:
        for eid, ent in state["entries"].items():
            if eid.startswith(clean_id) or clean_id.startswith(eid):
                entry = ent
                break
    if not entry:
        raise HTTPException(status_code=404, detail="Eintrag nicht gefunden")

    url = resolve_stream_url(entry)
    if not url:
        raise HTTPException(status_code=502, detail="Stream nicht verfügbar")

    return RedirectResponse(
        url=url,
        status_code=302,
        headers={"Access-Control-Allow-Origin": "*"}
    )


@app.get("/api/progress")
def get_progress():
    return JSONResponse(progress_state)


@app.post("/api/cancel")
def cancel_current_operation(tab: str = "library"):
    cancel_requested.set()
    with procs_lock:
        for p in list(active_procs):
            try:
                p.terminate()
            except Exception:
                pass
    progress_state["active"] = False
    progress_state["last_msg"] = "Abgebrochen."
    return RedirectResponse(f"/?tab={tab}", status_code=303)


@app.get("/set-language/{lang}")
def route_set_language(lang: str, tab: str = "catalog"):
    if lang in ("de", "en"):
        cfg = load_config()
        cfg["language"] = lang
        save_config(cfg)
    return RedirectResponse(f"/?tab={tab}", status_code=303)


@app.get("/api/test-jellyfin")
def api_test_jellyfin():
    cfg = load_config()
    try:
        r = jellyfin_request("GET", "/System/Info", cfg)
        r.raise_for_status()
        info = r.json()
        return {"ok": True, "msg": f"OK: {info.get('ServerName')} (v{info.get('Version')})"}
    except Exception as e:
        return {"ok": False, "msg": str(e)}


@app.post("/catalog/sync")
def route_catalog_sync(tab: str = "catalog"):
    threading.Thread(target=run_catalog_sync, daemon=True).start()
    return RedirectResponse(f"/?tab={tab}", status_code=303)


@app.post("/catalog/config")
def route_catalog_config(
    catalog_enabled: Optional[str] = Form(None),
    catalog_auto_sync: Optional[str] = Form(None),
    catalog_mode: str = Form("strm"),
    catalog_max_episodes: int = Form(10),
    active_presets: List[str] = Form(default=[]),
    tab: str = Form("catalog")
):
    cfg = load_config()
    cfg["catalog_enabled"] = bool(catalog_enabled)
    cfg["catalog_auto_sync"] = bool(catalog_auto_sync)
    cfg["catalog_mode"] = catalog_mode
    cfg["catalog_max_episodes_per_show"] = max(1, min(50, catalog_max_episodes))
    cfg["catalog_active_presets"] = active_presets
    save_config(cfg)
    return RedirectResponse(f"/?tab={tab}", status_code=303)


@app.post("/catalog/add-custom")
def route_catalog_add_custom(
    show_title: str = Form(...),
    category: str = Form("Serien"),
    is_movie: Optional[str] = Form(None),
    tab: str = "catalog"
):
    cfg = load_config()
    shows = cfg.get("catalog_custom_shows", [])
    title = show_title.strip()
    if title:
        existing = [s for s in shows if (s if isinstance(s, str) else s.get("title", "")).lower() == title.lower()]
        if not existing:
            shows.append({
                "title": title,
                "category": category,
                "is_movie": bool(is_movie)
            })
            cfg["catalog_custom_shows"] = shows
            save_config(cfg)
    return RedirectResponse(f"/?tab={tab}", status_code=303)


@app.post("/catalog/delete-custom")
def route_catalog_delete_custom(show_title: str = Form(...), tab: str = "catalog"):
    cfg = load_config()
    shows = cfg.get("catalog_custom_shows", [])
    cfg["catalog_custom_shows"] = [s for s in shows if (s if isinstance(s, str) else s.get("title", "")).lower() != show_title.lower()]
    save_config(cfg)
    return RedirectResponse(f"/?tab={tab}", status_code=303)


@app.post("/upgrade/{entry_id}")
def route_upgrade_single(entry_id: str):
    state = load_state()
    entry = state["entries"].get(entry_id)
    if entry and entry.get("mode") != "mp4":
        threading.Thread(target=download_single_entry_mp4, args=(entry,), daemon=True).start()
    return RedirectResponse("/?tab=library", status_code=303)


def run_show_fetch_all(show_name: str, channel: str = "", category: str = "Serien"):
    cancel_requested.clear()
    cfg = load_config()
    lang = cfg.get("language", "de")
    progress_state.update({
        "active": True,
        "percent": 0,
        "done": 0,
        "total": 1,
        "current": f"{t('progress_working', lang)}: {show_name}",
        "last_msg": ""
    })
    try:
        results = query_mediathek(show_name, channel=channel, size=250)
        matching = [r for r in results if r.get("topic", "").strip().lower() == show_name.strip().lower()] or results
        if matching:
            import_mediathek_items(
                show_name,
                channel or (matching[0].get("channel", "") if matching else ""),
                matching,
                mode=cfg.get("default_mode", "strm"),
                subscribe=True,
                category=category,
                is_movie=False,
                provider="Mediathek"
            )
            progress_state["last_msg"] = f"{t('msg_complete_success', lang)}: {show_name} ({len(matching)} {t('label_entries_count', lang)})"
        else:
            progress_state["last_msg"] = f"{t('no_results', lang)}: {show_name}"
    except Exception as e:
        progress_state["last_msg"] = f"Error: {e}"
    finally:
        progress_state["active"] = False


@app.post("/show/fetch-all")
def route_fetch_all(show_name: str = Form(...), channel: str = Form(""), category: str = Form("Serien")):
    threading.Thread(target=run_show_fetch_all, args=(show_name, channel, category), daemon=True).start()
    return RedirectResponse("/?tab=library", status_code=303)

@app.post("/show/download-all")
def route_download_all(show_name: str = Form(...)):
    threading.Thread(target=run_show_download_all, args=(show_name,), daemon=True).start()
    return RedirectResponse("/?tab=library", status_code=303)


@app.post("/delete/{entry_id}")
def delete_entry(entry_id: str):
    state = load_state()
    entry = state["entries"].get(entry_id)
    if entry:
        base = Path(entry.get("base_path", ""))
        for suffix in (".strm", ".mp4", ".nfo", ".de.srt", ".de.vtt"):
            base.with_suffix(suffix).unlink(missing_ok=True)
        base.with_name(base.stem + "-thumb.jpg").unlink(missing_ok=True)
        del state["entries"][entry_id]
        save_state(state)
        trigger_jellyfin_refresh(load_config())
    return RedirectResponse("/?tab=library", status_code=303)


@app.post("/delete/show")
def delete_show(show_name: str = Form(...)):
    cfg = load_config()
    state = load_state()
    removed_count = 0
    show_dirs_to_clean = set()

    clean_target = re.sub(r"\s*\([^\)]+\)$", "", show_name).strip().lower()

    for eid, entry in list(state.get("entries", {}).items()):
        e_show = re.sub(r"\s*\([^\)]+\)$", "", entry.get("show") or "").strip().lower()
        if e_show == clean_target:
            removed_count += 1
            base = Path(entry.get("base_path", ""))
            for suffix in (".strm", ".mp4", ".nfo", ".de.srt", ".de.vtt"):
                base.with_suffix(suffix).unlink(missing_ok=True)
            base.with_name(base.stem + "-thumb.jpg").unlink(missing_ok=True)

            parent_dir = base.parent
            show_dir = parent_dir.parent if parent_dir.name.startswith("Season ") else parent_dir
            if show_dir.exists():
                show_dirs_to_clean.add(show_dir)

            del state["entries"][eid]

    for sdir in show_dirs_to_clean:
        shutil.rmtree(sdir, ignore_errors=True)

    for sub_id, sub in list(state.get("subscriptions", {}).items()):
        s_show = re.sub(r"\s*\([^\)]+\)$", "", sub.get("show") or "").strip().lower()
        if s_show == clean_target:
            del state["subscriptions"][sub_id]

    media_root = Path(cfg.get("media_root", "/media"))
    safe_show = sanitize_filename(show_name)
    clean_safe_show = sanitize_filename(re.sub(r"\s*\([^\)]+\)$", "", show_name).strip())

    if media_root.exists():
        for s_name in (safe_show, clean_safe_show):
            if (media_root / s_name).exists():
                shutil.rmtree(media_root / s_name, ignore_errors=True)
            for l1 in media_root.iterdir():
                if l1.is_dir():
                    if (l1 / s_name).exists():
                        shutil.rmtree(l1 / s_name, ignore_errors=True)
                    for l2 in l1.iterdir():
                        if l2.is_dir() and (l2 / s_name).exists():
                            shutil.rmtree(l2 / s_name, ignore_errors=True)

    save_state(state)
    trigger_jellyfin_refresh(cfg)
    return RedirectResponse("/?tab=library", status_code=303)


@app.post("/sub/delete/{sub_id}")
def delete_sub(sub_id: str):
    state = load_state()
    if sub_id in state.get("subscriptions", {}):
        del state["subscriptions"][sub_id]
        save_state(state)
    return RedirectResponse("/?tab=library", status_code=303)


@app.get("/", response_class=HTMLResponse)
def index(request: Request = None, tab: str = "catalog", q: str = "", channel: str = ""):
    cfg = load_config()
    lang = cfg.get("language", "de")

    # Automatische Host-Erkennung falls default
    if request:
        detected = str(request.base_url).rstrip("/")
        if detected and "127.0.0.1" not in detected and "localhost" not in detected:
            if cfg.get("base_url") in ("http://localhost:8082", "http://DEINE_OMV_IP:8082", ""):
                cfg["base_url"] = detected
                save_config(cfg)

    state = load_state()
    entries = list(state.get("entries", {}).values())
    subs = list(state.get("subscriptions", {}).values())

    shows_map: Dict[str, dict] = {}
    for e in entries:
        raw_show = e.get("show") or "Unbekannt"
        clean_show_title = re.sub(r"\s*\([^\)]+\)$", "", raw_show).strip() or raw_show.strip()
        prov = e.get("provider") or "Mediathek"
        show_key = f"{prov.lower()}_{clean_show_title.lower()}"

        if show_key not in shows_map:
            shows_map[show_key] = {
                "title": clean_show_title,
                "provider": prov,
                "channel": e.get("channel") or prov,
                "category": e.get("category") or "General",
                "episodes": [],
                "seen_episodes": set(),
                "latest_added": e.get("added_at") or 0,
                "has_mp4": False,
                "has_strm": False
            }

        ep_norm = normalize_title(clean_show_title, e.get("title") or "")
        if ep_norm not in shows_map[show_key]["seen_episodes"]:
            shows_map[show_key]["seen_episodes"].add(ep_norm)
            shows_map[show_key]["episodes"].append(e)

        if (e.get("added_at") or 0) > shows_map[show_key]["latest_added"]:
            shows_map[show_key]["latest_added"] = e.get("added_at") or 0
        if e.get("mode") == "mp4":
            shows_map[show_key]["has_mp4"] = True
        else:
            shows_map[show_key]["has_strm"] = True

    sorted_shows = sorted(shows_map.values(), key=lambda x: x["latest_added"], reverse=True)
    count_strm = sum(1 for e in entries if e.get("mode") != "mp4")
    count_mp4 = sum(1 for e in entries if e.get("mode") == "mp4")

    # --- TAB: CATALOG ---
    active_presets = set(cfg.get("catalog_active_presets", ["filme", "krimi", "doku", "satire", "kochen", "kinder"]))
    custom_shows = cfg.get("catalog_custom_shows", [])
    max_eps = cfg.get("catalog_max_episodes_per_show", 10)
    current_cat_mode = cfg.get("catalog_mode", "strm")

    catalog_cards_html = ""
    for p_id, p_info in CATALOG_PRESETS.items():
        is_checked = p_id in active_presets
        shows_list_str = ", ".join(s["title"] for s in p_info["shows"])
        p_title = t(p_info.get("title_key", ""), lang) or p_info.get("category", "")
        catalog_cards_html += f"""
        <div class="preset-row">
            <label class="preset-label">
                <input type="checkbox" name="active_presets" value="{p_id}" {'checked' if is_checked else ''}>
                <strong>{html.escape(p_title)}</strong>
                <span class="cat-pill">{html.escape(p_info['category'])}</span>
            </label>
            <div class="shows-preview">{html.escape(shows_list_str)}</div>
        </div>
        """

    custom_shows_rows = ""
    for s in custom_shows:
        title = s if isinstance(s, str) else s.get("title", "")
        cat = "Serien" if isinstance(s, str) else s.get("category", "Serien")
        is_m = False if isinstance(s, str) else s.get("is_movie", False)
        custom_shows_rows += f"""<tr>
            <td><strong>{html.escape(title)}</strong></td>
            <td><span class="cat-pill">{html.escape(cat)}</span> {'(Film)' if is_m else ''}</td>
            <td style="text-align:right;">
                <form method="post" action="/catalog/delete-custom" style="display:inline;">
                    <input type="hidden" name="show_title" value="{html.escape(title)}">
                    <button type="submit" class="btn-danger-sm">{t('btn_delete', lang)}</button>
                </form>
            </td>
        </tr>"""

    # --- TAB: SEARCH ---
    search_html = ""
    if tab == "search" and q.strip():
        try:
            raw = query_mediathek(q.strip(), channel=channel.strip(), size=100)
            grouped: Dict[tuple, List[dict]] = {}
            for r in raw:
                key = (r.get("topic") or "Unbekannt", r.get("channel") or "")
                grouped.setdefault(key, []).append(r)

            if not grouped:
                search_html = f"<div class='card'>{t('no_results', lang)}</div>"
            else:
                for (topic, chan), items in grouped.items():
                    norm_topic = clean_display_title(topic, topic)
                    search_html += f"""
                    <div class="card" style="margin-bottom:12px;">
                      <div class="card-head">
                        <div>
                          <strong>{html.escape(norm_topic)}</strong>
                          <span class="badge">{html.escape(chan)}</span>
                          <span class="muted" style="margin-left:8px;">{len(items)} {t('label_entries_count', lang)}</span>
                        </div>
                      </div>
                      <form method="post" action="/import" class="inline-form" style="margin-top:10px;">
                        <input type="hidden" name="show_title" value="{html.escape(topic)}">
                        <input type="hidden" name="channel" value="{html.escape(chan)}">
                        <input type="hidden" name="raw_items" value="{html.escape(json.dumps(items))}">
                        <select name="category">
                          <option value="Serien">{t('folder_prefix', lang)} {t('cat_krimi', lang)} (Serien)</option>
                          <option value="Filme">{t('folder_prefix', lang)} {t('cat_filme', lang)} (Filme)</option>
                          <option value="Kochen-Ernaehrung">{t('folder_prefix', lang)} {t('cat_kochen', lang)}</option>
                          <option value="Verbraucher">{t('folder_prefix', lang)} {t('cat_verbraucher', lang)}</option>
                          <option value="Dokus">{t('folder_prefix', lang)} {t('cat_doku', lang)}</option>
                          <option value="Wissen">{t('folder_prefix', lang)} {t('cat_wissen', lang)}</option>
                          <option value="Reise-Heimat">{t('folder_prefix', lang)} {t('cat_reise', lang)}</option>
                          <option value="Gesundheit">{t('folder_prefix', lang)} {t('cat_gesundheit', lang)}</option>
                          <option value="Satire-Talk">{t('folder_prefix', lang)} {t('cat_satire', lang)}</option>
                          <option value="Reportagen">{t('folder_prefix', lang)} {t('cat_reportage', lang)}</option>
                          <option value="Kultur">{t('folder_prefix', lang)} {t('cat_kultur', lang)}</option>
                          <option value="Kinder">{t('folder_prefix', lang)} {t('cat_kinder', lang)}</option>
                          <option value="Sport">{t('folder_prefix', lang)} {t('cat_sport', lang)}</option>
                        </select>
                        <select name="mode">
                          <option value="strm">{t('opt_strm', lang)}</option>
                          <option value="mp4">{t('opt_mp4', lang)}</option>
                        </select>
                        <label class="chk"><input type="checkbox" name="is_movie"> {t('label_movie', lang)}</label>
                        <label class="chk"><input type="checkbox" name="subscribe" checked> {t('label_sub', lang)}</label>
                        <button type="submit" class="btn">{t('btn_import', lang)}</button>
                      </form>
                    </div>
                    """
        except Exception as e:
            search_html = f"<div class='card err'>{t('search_error', lang)} {html.escape(str(e))}</div>"

    # --- TAB: LIBRARY CARDS ---
    shows_cards_html = ""
    for s in sorted_shows:
        s_title = s["title"]
        s_chan = s["channel"]
        s_cat = s.get("category", "Serien")
        eps = sorted(s["episodes"], key=lambda x: x.get("title", ""))
        added_date = datetime.fromtimestamp(s["latest_added"]).strftime("%d.%m.%Y, %H:%M") if s["latest_added"] else "-"

        badges = [f'<span class="cat-pill">{html.escape(s.get("provider", "Mediathek"))}</span>']
        if s["has_strm"]:
            badges.append('<span class="badge">STRM</span>')
        if s["has_mp4"]:
            badges.append('<span class="badge ok">MP4</span>')
        badges_html = " ".join(badges)

        fetch_all_btn = f'''
            <form method="post" action="/show/fetch-all" style="display:inline; margin-right:4px;">
                <input type="hidden" name="show_name" value="{html.escape(s_title)}">
                <input type="hidden" name="channel" value="{html.escape(s_chan)}">
                <input type="hidden" name="category" value="{html.escape(s_cat)}">
                <button type="submit" class="btn-sm" style="background:#15803d;" title="{t('btn_fetch_all_title', lang)}">{t('btn_fetch_all', lang)}</button>
            </form>
        ''' if s.get("provider", "Mediathek").lower() == "mediathek" else ""

        download_all_btn = f'''
            <form method="post" action="/show/download-all" style="display:inline; margin-right:4px;">
                <input type="hidden" name="show_name" value="{html.escape(s_title)}">
                <button type="submit" class="btn-sm" style="background:#2563eb;" title="{t('btn_download_season', lang)}">{t('btn_download_season', lang)}</button>
            </form>
        ''' if s["has_strm"] else ""

        ep_rows = ""
        for ep in eps:
            ep_mode = '<span class="badge ok">MP4</span>' if ep.get("mode") == "mp4" else '<span class="badge">STRM</span>'
            up_btn = f'''<form method="post" action="/upgrade/{ep['id']}" style="display:inline;">
                        <button type="submit" class="btn-sm">{t('btn_download_single', lang)}</button>
                    </form>''' if ep.get("mode") == "strm" else ""
            del_btn = f'''<form method="post" action="/delete/{ep['id']}" style="display:inline;" onsubmit="return confirm('{t('confirm_delete_entry', lang)}');">
                    <button type="submit" class="btn-danger-sm">{t('btn_delete', lang)}</button>
                </form>'''
            ep_rows += f'''
                <tr>
                    <td style="font-size:0.9rem;">{html.escape(ep.get('title') or 'Unbenannt')}</td>
                    <td>{ep_mode}</td>
                    <td class="muted" style="font-size:0.85rem;">{html.escape(ep.get('aired') or '-')}</td>
                    <td style="text-align:right;">{up_btn} {del_btn}</td>
                </tr>
            '''

        shows_cards_html += f'''
        <div class="card" style="margin-bottom:12px;">
            <div class="card-head">
                <div>
                    <strong style="font-size:1.05rem;">{html.escape(s_title)}</strong>
                    <span class="badge">{html.escape(s_chan)}</span>
                    <span class="cat-pill">{html.escape(s_cat)}</span>
                    <span class="badge ok">{len(eps)}</span>
                    {badges_html}
                    <span class="muted" style="margin-left:10px; font-size:0.8rem;">{added_date}</span>
                </div>
                <div>
                    {fetch_all_btn} {download_all_btn}
                    <form method="post" action="/delete/show" style="display:inline;" onsubmit="return confirm('{t('confirm_delete_show', lang)}');">
                        <input type="hidden" name="show_name" value="{html.escape(s_title)}">
                        <button type="submit" class="btn-danger-sm">{t('btn_delete', lang)}</button>
                    </form>
                </div>
            </div>
            <details style="margin-top:8px;">
                <summary class="muted" style="cursor:pointer; font-size:0.85rem;">{t('show_entries_toggle', lang)} ({len(eps)}) ▾</summary>
                <table style="margin-top:8px; width:100%;">
                    <thead>
                        <tr>
                            <th>{t('th_title', lang)}</th>
                            <th>{t('th_mode', lang)}</th>
                            <th>{t('th_date', lang)}</th>
                            <th style="text-align:right;">{t('th_action', lang)}</th>
                        </tr>
                    </thead>
                    <tbody>{ep_rows}</tbody>
                </table>
            </details>
        </div>
        '''

    sub_rows = "".join(
        f'''<tr>
            <td><strong>{html.escape(s['show'])}</strong> ({html.escape(s.get('channel',''))})</td>
            <td><span class="cat-pill">{html.escape(s.get('category','Serien'))}</span></td>
            <td>{html.escape(s.get('mode','strm').upper())}</td>
            <td style="text-align:right;">
                <form method="post" action="/sub/delete/{s['id']}" style="display:inline;">
                    <button type="submit" class="btn-danger-sm">{t('btn_sub_cancel', lang)}</button>
                </form>
                <form method="post" action="/show/download-all" style="display:inline; margin-left:6px;">
                    <input type="hidden" name="show_name" value="{html.escape(s['show'])}">
                    <button type="submit" class="btn-sm" style="background:#2563eb;">{t('btn_download_season', lang)}</button>
                </form>
            </td>
        </tr>'''
        for s in subs
    )

    return f"""<!doctype html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Mediathek-STRM</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; background: #0f1115; color: #d1d5db; margin: 0; padding: 18px; line-height: 1.4; }}
  .nav-bar {{ display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid #232730; padding-bottom: 10px; margin-bottom: 18px; flex-wrap: wrap; gap: 8px; }}
  .nav {{ display: flex; gap: 8px; flex-wrap: wrap; }}
  .nav a {{ color: #9ca3af; text-decoration: none; padding: 6px 12px; border-radius: 5px; font-weight: 500; font-size: 0.92rem; }}
  .nav a.active {{ background: #2563eb; color: #fff; }}
  .lang-switch {{ display: flex; gap: 4px; font-size: 0.85rem; align-items: center; }}
  .lang-switch a {{ color: #9ca3af; text-decoration: none; padding: 3px 7px; border-radius: 4px; border: 1px solid #2e3440; }}
  .lang-switch a.current {{ background: #374151; color: #fff; font-weight: bold; border-color: #4b5563; }}
  input, select {{ background: #161920; border: 1px solid #2e3440; color: #fff; padding: 6px 10px; border-radius: 5px; font-size: 0.9rem; }}
  .btn {{ background: #2563eb; color: #fff; border: none; padding: 6px 12px; border-radius: 5px; cursor: pointer; font-weight: 500; font-size: 0.9rem; }}
  .btn-sm {{ background: #374151; color: #fff; border: none; padding: 4px 8px; border-radius: 4px; cursor: pointer; font-size: 0.8rem; }}
  .btn-danger-sm {{ background: #991b1b; color: #fff; border: none; padding: 4px 8px; border-radius: 4px; cursor: pointer; font-size: 0.8rem; }}
  .btn-sync {{ background: #15803d; color: #fff; border: none; padding: 8px 16px; border-radius: 5px; cursor: pointer; font-weight: 600; font-size: 0.95rem; }}
  .card {{ background: #14171e; border: 1px solid #222630; border-radius: 6px; padding: 12px; margin-bottom: 10px; }}
  .card-head {{ display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; }}
  .inline-form {{ display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }}
  .badge {{ background: #2a303c; color: #9ca3af; padding: 2px 6px; border-radius: 4px; font-size: 0.78rem; }}
  .badge.ok {{ background: #14532d; color: #86efac; }}
  .cat-pill {{ background: #1e3a5f; color: #93c5fd; padding: 2px 6px; border-radius: 4px; font-size: 0.78rem; }}
  .muted {{ color: #6b7280; font-size: 0.85rem; }}
  .err {{ color: #ef4444; }}
  .chk {{ font-size: 0.85rem; display: flex; align-items: center; gap: 5px; cursor: pointer; }}
  table {{ width: 100%; border-collapse: collapse; background: #14171e; border-radius: 6px; overflow: hidden; }}
  th, td {{ padding: 8px 10px; border-bottom: 1px solid #222630; text-align: left; font-size: 0.88rem; }}
  th {{ background: #1a1e27; font-size: 0.78rem; text-transform: uppercase; color: #9ca3af; }}
  .progress-wrap {{ display: none; background: #14171e; border: 1px solid #2563eb; padding: 10px; border-radius: 6px; margin-bottom: 14px; font-size: 0.88rem; }}
  .bar-bg {{ background: #222630; height: 8px; border-radius: 4px; overflow: hidden; margin-top: 6px; }}
  .bar-fill {{ background: #2563eb; height: 100%; width: 0%; transition: width 0.3s; }}
  .form-grid {{ display: grid; gap: 10px; max-width: 550px; }}
  .form-grid label {{ display: flex; flex-direction: column; gap: 4px; font-size: 0.88rem; }}
  .preset-row {{ display: flex; align-items: center; justify-content: space-between; padding: 8px 10px; border-bottom: 1px solid #1f232b; gap: 12px; }}
  .preset-row:last-child {{ border-bottom: none; }}
  .preset-label {{ display: flex; align-items: center; gap: 8px; font-size: 0.92rem; cursor: pointer; min-width: 260px; }}
  .shows-preview {{ font-size: 0.8rem; color: #6b7280; text-align: right; }}
</style>
</head>
<body>
  <div class="nav-bar">
    <div class="nav">
      <a href="/?tab=catalog" class="{'active' if tab=='catalog' else ''}">{t('nav_catalog', lang)}</a>
      <a href="/?tab=url" class="{'active' if tab=='url' else ''}">{t('nav_youtube', lang)}</a>
      <a href="/?tab=search" class="{'active' if tab=='search' else ''}">{t('nav_search', lang)}</a>
      <a href="/?tab=library" class="{'active' if tab=='library' else ''}">{t('nav_library', lang)} ({len(sorted_shows)})</a>
      <a href="/?tab=settings" class="{'active' if tab=='settings' else ''}">{t('nav_settings', lang)}</a>
    </div>
    <div class="lang-switch">
      <a href="/set-language/de?tab={tab}" class="{'current' if lang=='de' else ''}">DE</a>
      <a href="/set-language/en?tab={tab}" class="{'current' if lang=='en' else ''}">EN</a>
    </div>
  </div>

  <div id="progressBox" class="progress-wrap">
    <div style="display:flex; justify-content:space-between; align-items:center; gap:10px;">
      <div id="progressText">{t('progress_working', lang)}</div>
      <form id="cancelForm" method="post" action="/api/cancel?tab={tab}" style="margin:0;">
        <button type="submit" class="btn-danger-sm" style="padding:4px 10px; font-weight:600;">{t('btn_cancel', lang)}</button>
      </form>
    </div>
    <div class="bar-bg"><div id="progressFill" class="bar-fill"></div></div>
  </div>

  {f'''
  <div class="card" style="margin-bottom:14px;">
    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px;">
      <div>
        <strong>{t('catalog_heading', lang)}</strong>
        <div class="muted" style="font-size:0.85rem;">{t('catalog_desc', lang)}</div>
      </div>
      <form method="post" action="/catalog/sync">
        <button type="submit" class="btn-sync">{t('btn_sync_now', lang)}</button>
      </form>
    </div>
  </div>

  <form method="post" action="/catalog/config">
    <div class="card" style="margin-bottom:14px;">
      <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px;">
        <div style="display:flex; gap:14px; align-items:center; flex-wrap:wrap;">
          <label class="chk">
            <input type="checkbox" name="catalog_enabled" {'checked' if cfg.get('catalog_enabled', True) else ''}> {t('chk_active', lang)}
          </label>
          <label class="chk">
            <input type="checkbox" name="catalog_auto_sync" {'checked' if cfg.get('catalog_auto_sync', True) else ''}> {t('chk_auto_sync', lang)}
          </label>
        </div>
        <div class="inline-form">
          <label style="font-size:0.85rem;">{t('label_import_type', lang)}
            <select name="catalog_mode">
              <option value="strm" {'selected' if current_cat_mode=='strm' else ''}>{t('opt_strm', lang)}</option>
              <option value="mp4" {'selected' if current_cat_mode=='mp4' else ''}>{t('opt_mp4', lang)}</option>
            </select>
          </label>
          <label style="font-size:0.85rem;">{t('label_max_episodes', lang)}
            <input type="number" name="catalog_max_episodes" value="{max_eps}" min="1" max="50" style="width:55px;">
          </label>
          <button type="submit" class="btn">{t('btn_save', lang)}</button>
        </div>
      </div>
    </div>

    <div class="card" style="padding:4px 0; margin-bottom:16px;">
      {catalog_cards_html}
    </div>
    <div style="text-align:right; margin-bottom:20px;">
      <button type="submit" class="btn">{t('btn_save_selection', lang)}</button>
    </div>
  </form>

  <h4 style="margin:18px 0 8px 0;">{t('custom_shows_heading', lang)}</h4>
  <div class="card">
    <form method="post" action="/catalog/add-custom" class="inline-form" style="margin-bottom:10px;">
      <input type="text" name="show_title" placeholder="{t('placeholder_show_title', lang)}" style="min-width:240px;" required>
      <select name="category">
        <option value="Serien">{t('folder_prefix', lang)} {t('cat_krimi', lang)} (Serien)</option>
        <option value="Filme">{t('folder_prefix', lang)} {t('cat_filme', lang)} (Filme)</option>
        <option value="Kochen-Ernaehrung">{t('folder_prefix', lang)} {t('cat_kochen', lang)}</option>
        <option value="Verbraucher">{t('folder_prefix', lang)} {t('cat_verbraucher', lang)}</option>
        <option value="Dokus">{t('folder_prefix', lang)} {t('cat_doku', lang)}</option>
        <option value="Wissen">{t('folder_prefix', lang)} {t('cat_wissen', lang)}</option>
        <option value="Reise-Heimat">{t('folder_prefix', lang)} {t('cat_reise', lang)}</option>
        <option value="Gesundheit">{t('folder_prefix', lang)} {t('cat_gesundheit', lang)}</option>
        <option value="Satire-Talk">{t('folder_prefix', lang)} {t('cat_satire', lang)}</option>
        <option value="Reportagen">{t('folder_prefix', lang)} {t('cat_reportage', lang)}</option>
        <option value="Kultur">{t('folder_prefix', lang)} {t('cat_kultur', lang)}</option>
        <option value="Kinder">{t('folder_prefix', lang)} {t('cat_kinder', lang)}</option>
        <option value="Sport">{t('folder_prefix', lang)} {t('cat_sport', lang)}</option>
      </select>
      <label class="chk"><input type="checkbox" name="is_movie"> {t('chk_is_movie', lang)}</label>
      <button type="submit" class="btn">{t('btn_add', lang)}</button>
    </form>
    {f"""
    <table>
      <thead><tr><th>{t('th_title', lang)}</th><th>{t('th_folder', lang)}</th><th style="text-align:right;">{t('th_action', lang)}</th></tr></thead>
      <tbody>{custom_shows_rows}</tbody>
    </table>
    """ if custom_shows else f"<span class='muted'>{t('no_custom_shows', lang)}</span>"}
  </div>
  ''' if tab == 'catalog' else ''}

  {f'''
  <div class="card">
    <h3 style="margin-top:0;">{t('url_heading', lang)}</h3>
    <p class="muted" style="margin-top:0;">{t('url_desc', lang)}</p>
    <form method="post" action="/import-url" class="form-grid">
      <label>
        {t('label_url', lang)}
        <input type="url" name="url" placeholder="https://www.youtube.com/playlist?list=... oder Video-Link" style="width:100%;" required>
      </label>
      <label>
        {t('label_custom_title', lang)}
        <input type="text" name="custom_title" placeholder="{t('placeholder_auto', lang)}">
      </label>
      <label>
        {t('label_category', lang)}
        <select name="category">
          <option value="YouTube">YouTube</option>
          <option value="Dokus">{t('cat_doku', lang)}</option>
          <option value="Kultur">{t('cat_kultur', lang)}</option>
          <option value="Kinder">{t('cat_kinder', lang)}</option>
          <option value="Kochen-Ernaehrung">{t('cat_kochen', lang)}</option>
          <option value="Sport">{t('cat_sport', lang)}</option>
          <option value="Filme">{t('cat_filme', lang)}</option>
          <option value="Serien">{t('cat_krimi', lang)}</option>
        </select>
      </label>
      <label>
        {t('label_import_type', lang)}
        <select name="mode">
          <option value="strm">{t('opt_strm', lang)}</option>
          <option value="mp4">{t('opt_mp4', lang)}</option>
        </select>
      </label>
      <div><button type="submit" class="btn">{t('btn_import_url', lang)}</button></div>
    </form>
  </div>
  ''' if tab == 'url' else ''}

  {f'''
  <div class="card" style="margin-bottom:14px;">
    <h3 style="margin-top:0;">{t('search_heading', lang)}</h3>
    <p class="muted" style="margin-top:0;">{t('search_desc', lang)}</p>
    <form method="get" action="/" class="inline-form">
      <input type="hidden" name="tab" value="search">
      <input type="text" name="q" value="{html.escape(q)}" placeholder="{t('search_placeholder', lang)}" style="min-width:280px;" required>
      <input type="text" name="channel" value="{html.escape(channel)}" placeholder="{t('channel_placeholder', lang)}" style="width:140px;">
      <button type="submit" class="btn">{t('btn_search', lang)}</button>
    </form>
  </div>
  {search_html}
  ''' if tab == 'search' else ''}

  {f'''
  <div class="card" style="margin-bottom:14px;">
    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px;">
      <div>
        <strong>Medien-Übersicht</strong>
        <span class="muted" style="margin-left:8px;">{len(sorted_shows)} Sendungen/Filme | {count_strm} STRM Streams | {count_mp4} Lokale MP4s</span>
      </div>
      <div>
        <form method="post" action="/catalog/sync" style="display:inline;">
          <button type="submit" class="btn-sync">{t('btn_sync_now', lang)}</button>
        </form>
      </div>
    </div>
  </div>

  <h4 style="margin:16px 0 8px 0;">{t('subs_heading', lang)}</h4>
  <div class="card" style="margin-bottom:18px;">
    {f"""
    <table>
      <thead><tr><th>{t('th_title', lang)}</th><th>{t('th_folder', lang)}</th><th>{t('th_mode', lang)}</th><th style="text-align:right;">{t('th_action', lang)}</th></tr></thead>
      <tbody>{sub_rows}</tbody>
    </table>
    """ if subs else f"<span class='muted'>{t('no_subs', lang)}</span>"}
  </div>

  <h4 style="margin:16px 0 8px 0;">Alle Medienordner ({len(sorted_shows)})</h4>
  {shows_cards_html if shows_cards_html else f"<div class='card muted'>Noch keine Medien vorhanden. Starte einen Abgleich im Reiter {t('nav_catalog', lang)}!</div>"}
  ''' if tab == 'library' else ''}

  {f'''
  <div class="card">
    <h3 style="margin-top:0;">{t('settings_heading', lang)}</h3>
    <form method="post" action="/settings" class="form-grid">
      <label>
        {t('label_media_root', lang)}
        <input type="text" name="media_root" value="{html.escape(cfg.get('media_root','/media'))}" required>
      </label>
      <label>
        {t('label_base_url', lang)}
        <input type="text" name="base_url" value="{html.escape(cfg.get('base_url','http://localhost:8082'))}" required>
      </label>
      <label>
        {t('label_jellyfin_url', lang)}
        <input type="text" name="jellyfin_url" value="{html.escape(cfg.get('jellyfin_url','http://localhost:8096'))}">
      </label>
      <label>
        {t('label_jellyfin_api_key', lang)}
        <input type="text" name="jellyfin_api_key" value="{html.escape(cfg.get('jellyfin_api_key',''))}">
      </label>
      <label>
        {t('label_default_mode', lang)}
        <select name="default_mode">
          <option value="strm" {'selected' if cfg.get('default_mode')=='strm' else ''}>{t('opt_strm', lang)}</option>
          <option value="mp4" {'selected' if cfg.get('default_mode')=='mp4' else ''}>{t('opt_mp4', lang)}</option>
        </select>
      </label>
      <label>
        {t('label_sync_interval', lang)}
        <input type="number" name="sync_interval_hours" value="{cfg.get('sync_interval_hours',12)}" min="1" max="168">
      </label>
      <label class="chk">
        <input type="checkbox" name="use_proxy_in_strm" {'checked' if cfg.get('use_proxy_in_strm', False) else ''}>
        {t('chk_use_proxy', lang)}
      </label>
      <label class="chk">
        <input type="checkbox" name="auto_cleanup_expired" {'checked' if cfg.get('auto_cleanup_expired', True) else ''}>
        {t('chk_cleanup_expired', lang)}
      </label>
      <div style="display:flex; gap:10px; margin-top:8px;">
        <button type="submit" class="btn">{t('btn_save_settings', lang)}</button>
        <button type="button" class="btn-sm" onclick="testJellyfin()">{t('btn_test_jellyfin', lang)}</button>
      </div>
      <div id="jfResult" style="margin-top:6px; font-size:0.88rem;"></div>
    </form>
  </div>
  ''' if tab == 'settings' else ''}

  <script>
    async function checkProgress() {{
      try {{
        const res = await fetch('/api/progress');
        const data = await res.json();
        const box = document.getElementById('progressBox');
        if (data.active) {{
          box.style.display = 'block';
          document.getElementById('progressText').innerText = data.current ? data.current : '{t("progress_working", lang)}';
          document.getElementById('progressFill').style.width = data.percent + '%';
        }} else {{
          if (box.style.display === 'block') {{
            box.style.display = 'none';
            if (data.last_msg) alert(data.last_msg);
            window.location.reload();
          }}
        }}
      }} catch (e) {{}}
    }}
    setInterval(checkProgress, 1200);

    async function testJellyfin() {{
      const el = document.getElementById('jfResult');
      el.innerHTML = '<span class="muted">Teste Verbindung...</span>';
      try {{
        const res = await fetch('/api/test-jellyfin');
        const d = await res.json();
        el.innerHTML = d.ok ? '<span style="color:#86efac;">✓ ' + d.msg + '</span>' : '<span class="err">✗ ' + d.msg + '</span>';
      }} catch(e) {{
        el.innerHTML = '<span class="err">✗ Fehler: ' + e + '</span>';
      }}
    }}
  </script>
</body>
</html>
"""


@app.post("/import")
def route_import(
    show_title: str = Form(...),
    channel: str = Form(""),
    raw_items: str = Form(...),
    category: str = Form("Serien"),
    mode: str = Form("strm"),
    subscribe: Optional[str] = Form(None),
    is_movie: Optional[str] = Form(None)
):
    try:
        items = json.loads(raw_items)
    except Exception:
        items = []

    threading.Thread(
        target=import_mediathek_items,
        args=(show_title, channel, items, mode, bool(subscribe), category, bool(is_movie)),
        daemon=True
    ).start()
    return RedirectResponse("/?tab=library", status_code=303)


@app.post("/import-url")
def route_import_url(
    url: str = Form(...),
    custom_title: str = Form(""),
    mode: str = Form("strm"),
    category: str = Form("YouTube")
):
    threading.Thread(
        target=import_custom_url,
        args=(url, custom_title, mode, category),
        daemon=True
    ).start()
    return RedirectResponse("/?tab=library", status_code=303)


@app.post("/settings")
def route_settings(
    media_root: str = Form("/media"),
    base_url: str = Form("http://localhost:8082"),
    jellyfin_url: str = Form("http://localhost:8096"),
    jellyfin_api_key: str = Form(""),
    default_mode: str = Form("strm"),
    sync_interval_hours: int = Form(12),
    use_proxy_in_strm: Optional[str] = Form(None),
    auto_cleanup_expired: Optional[str] = Form(None)
):
    cfg = load_config()
    cfg["media_root"] = media_root.strip() or "/media"
    cfg["base_url"] = base_url.strip().rstrip("/")
    cfg["jellyfin_url"] = jellyfin_url.strip().rstrip("/")
    cfg["jellyfin_api_key"] = jellyfin_api_key.strip()
    cfg["default_mode"] = default_mode
    cfg["sync_interval_hours"] = max(1, sync_interval_hours)
    cfg["use_proxy_in_strm"] = bool(use_proxy_in_strm)
    cfg["auto_cleanup_expired"] = bool(auto_cleanup_expired)
    save_config(cfg)
    return RedirectResponse("/?tab=settings", status_code=303)
