"""
Modulo di configurazione.
Contiene le costanti globali, i percorsi di base dell'applicazione e le info di versione.
"""

import logging
import os
import pathlib
import shutil
import sys
from typing import List, Mapping, Optional


# --- PERCORSO BASE DELLE RISORSE ---
# Da sorgente le risorse stanno accanto ai moduli; in un eseguibile PyInstaller
# (sys.frozen) sono impacchettate in sys._MEIPASS (cartella "_internal" in onedir).
def _resource_base() -> str:
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    return os.path.dirname(__file__)


def _get_app_dir() -> pathlib.Path:
    """Restituisce la cartella dell'eseguibile (frozen) o dei sorgenti."""
    if getattr(sys, "frozen", False):
        return pathlib.Path(sys.executable).resolve().parent
    return pathlib.Path(__file__).resolve().parent


# --- INFO VERSIONE E AGGIORNAMENTI ---
# Legge la versione da version.txt per evitare duplicazione.
# version.txt e' l'unica fonte di verita': se manca, la versione resta "0.0.0".
try:
    with open(os.path.join(_resource_base(), "version.txt"), "r", encoding="utf-8") as f:
        APP_VERSION = f.read().strip()
except OSError:
    APP_VERSION = "0.0.0"

# Sostituisci questi due valori con i dati reali del tuo account GitHub
GITHUB_OWNER = os.getenv("GITHUB_OWNER", "enkas79")
GITHUB_REPO = os.getenv("GITHUB_REPO", "GestioneFeriePAR")

GITHUB_API_URL = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"
GITHUB_RELEASES_URL = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"


# --- ICONA APPLICAZIONE ---
# Risolve icon.ico sia da sorgente sia da eseguibile PyInstaller (risorse in _MEIPASS).
def _get_icon_path() -> str:
    path = os.path.join(_resource_base(), "icon.ico")
    return path if os.path.exists(path) else ""


ICON_PATH = _get_icon_path()


# --- PERCORSI E FILE ---
def is_portable_mode(
    app_dir: Optional[pathlib.Path] = None,
    argv: Optional[List[str]] = None,
    env: Optional[Mapping[str, str]] = None,
) -> bool:
    """Verifica se l'applicazione è avviata in modalità portatile.

    La modalità portatile si attiva se è presente almeno una di queste condizioni:
    - variabile d'ambiente `FEPAR_PORTABLE` impostata a `1`, `true` o `yes`;
    - flag `--portable` negli argomenti della riga di comando;
    - file marker `portable.txt` o `.portable` accanto all'eseguibile;
    - sottocartella `data/` accanto all'eseguibile.
    """
    env_map = os.environ if env is None else env
    if env_map.get("FEPAR_PORTABLE", "").strip().lower() in {"1", "true", "yes"}:
        return True

    args = sys.argv if argv is None else argv
    if "--portable" in args:
        return True

    root = _get_app_dir() if app_dir is None else app_dir
    return (
        (root / "portable.txt").is_file()
        or (root / ".portable").is_file()
        or (root / "data").is_dir()
    )


# Percorsi di salvataggio:
# - Modalità portatile: <cartella_eseguibile>/data
# - Windows: %APPDATA%\FeParManager
# - macOS:   ~/Library/Application Support/FeParManager
# - Linux:   $XDG_DATA_HOME/FeParManager (o ~/.local/share/FeParManager)
def _get_base_dir(
    portable: Optional[bool] = None,
    app_dir: Optional[pathlib.Path] = None,
) -> pathlib.Path:
    root = _get_app_dir() if app_dir is None else app_dir
    if is_portable_mode(app_dir=root) if portable is None else portable:
        return root / "data"

    if sys.platform == "win32":
        base = os.environ.get("APPDATA", os.path.expanduser("~"))
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share"))
    return pathlib.Path(base) / "FeParManager"


IS_PORTABLE = is_portable_mode()
BASE_DIR = _get_base_dir(portable=IS_PORTABLE)

FILE_DATI = str(BASE_DIR / "dati_ferie_par.json")
FILE_BACKUP = str(BASE_DIR / "dati_ferie_par.bak")
FILE_LOG = str(BASE_DIR / "ferie_par.log")
MAX_BACKUP_COUNT = 3  # numero di backup rotanti mantenuti (.bak, .bak.1, .bak.2, ...)

# --- REGOLE DI BUSINESS ---
MAX_ORE_GIORNALIERE = 8.0

# Spettanze annue base (ore) e bonus per anzianita'.
# Bonus anzianita': 8h oltre 10 anni, 40h in totale (8+32) oltre 18 anni, non cumulabili.
# Il bonus anzianita' spetta nelle FERIE fino al 31/12/2026 e nei PAR dal 01/01/2027
# (vedi CalcolatoreLogica.calcola_spettanze): le ore sono le stesse, cambia la voce.
SPETTANZA_BASE_FERIE = 160.0
SPETTANZA_BASE_PAR = 104.0
BONUS_ANZIANITA_10 = 8.0
BONUS_ANZIANITA_18 = 40.0
DATA_ENTRATA_VIGORE_PAR_ANZIANITA = (2027, 1, 1)
BONUS_PATRONO = 8.0
SOGLIA_ANZIANITA_10 = 10.0
SOGLIA_ANZIANITA_18 = 18.0
# Prima del 2008 l'anzianita' si conta dal 1/1/2008 (limite di discriminante)
DATA_LIMITE_ANZIANITA = (2007, 12, 31)
DATA_PARTENZA_ANZIANITA = (2008, 1, 1)

# Nomi dei mesi in italiano (indice 0 = Gennaio)
MESI_NOMI_IT = [
    "Gennaio", "Febbraio", "Marzo", "Aprile", "Maggio", "Giugno",
    "Luglio", "Agosto", "Settembre", "Ottobre", "Novembre", "Dicembre",
]
# Mappa mese italiano (minuscolo) -> numero mese
MESI_IT_NUMERO = {nome.lower(): i + 1 for i, nome in enumerate(MESI_NOMI_IT)}

# --- ETICHETTE E CODICI ZUCCHETTI ---
TIPO_FERIE = "FERIE"
TIPO_PAR = "PAR"
CODICE_FERIE_BUSTA = "132"
CODICE_PAR_BUSTA = "134"

# --- FORMATTAZIONE DATE ---
DATE_FORMAT_INTERNAL = "yyyy-MM-dd"
DATE_FORMAT_DISPLAY = "dd/MM/yyyy"

# --- LOGGING ---
logger = logging.getLogger(__name__)


def init() -> None:
    """Prepara cartella dati, migrazione dei vecchi file e logging su file.

    Va chiamata una sola volta da main(): importare il modulo non tocca il disco.
    Solleva OSError se la cartella dati non e' creabile.
    """
    BASE_DIR.mkdir(parents=True, exist_ok=True)

    # Migrazione una tantum: le versioni precedenti salvavano sempre in ~/FeParManager
    # anche su Linux/macOS. In modalita' portatile non tocca i dati locali del PC ospite.
    if not IS_PORTABLE:
        vecchia_dir = pathlib.Path(os.path.expanduser("~")) / "FeParManager"
        if vecchia_dir != BASE_DIR and vecchia_dir.is_dir():
            for nome_file in ("dati_ferie_par.json", "dati_ferie_par.bak", "ferie_par.log"):
                vecchio = vecchia_dir / nome_file
                nuovo = BASE_DIR / nome_file
                if vecchio.exists() and not nuovo.exists():
                    shutil.move(str(vecchio), str(nuovo))

    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(levelname)s - %(message)s',
        handlers=[logging.FileHandler(FILE_LOG, encoding='utf-8'), logging.StreamHandler()],
    )
