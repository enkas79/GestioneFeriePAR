"""
Modulo dei modelli e della logica di business.
Gestisce il salvataggio dei dati (DataManager), il calcolo logico dei ratei,
il parsing delle email (CalendarManager), la lettura dei PDF (BustaPageParser)
e il controllo degli aggiornamenti (UpdateManager).
"""

import json
import os
import re
import shutil
import tempfile
import urllib.request
import urllib.error
import base64
import hashlib
from dataclasses import dataclass
from datetime import date
from typing import Dict, List, Optional, Set, Tuple, Any
from PyQt6.QtCore import QDate

import config
import utils

try:
    from pypdf import PdfReader
    HAS_PYPDF = True
except ImportError:
    HAS_PYPDF = False

# --- CRITTOGRAFIA ---
try:
    from cryptography.fernet import Fernet
    HAS_CRYPTOGRAPHY = True
except ImportError:
    HAS_CRYPTOGRAPHY = False
    config.logger.warning("Libreria 'cryptography' non installata. I dati verranno salvati in chiaro.")


# Iterazioni PBKDF2-HMAC-SHA256 per la derivazione della chiave (indicazione OWASP 2023).
_PBKDF2_ITERATIONS = 480_000
_SALT_SIZE = 16
# Tutti i token Fernet iniziano con questi byte (version=0x80 codificato in base64 url-safe):
# serve per riconoscere i database cifrati con il vecchio schema (senza salt).
_LEGACY_TOKEN_PREFIX = b"gAAAAA"


class EncryptionManager:
    """Gestisce la crittografia e decrittografia dei dati usando AES-256 (Fernet).

    La chiave viene derivata dalla password con PBKDF2-HMAC-SHA256 e un salt
    casuale generato ad ogni cifratura (il salt viene prependuto ai dati cifrati).
    In lettura è comunque supportato il vecchio schema (chiave = SHA-256 diretto
    della password, senza salt), usato dalle versioni precedenti dell'app, per non
    rendere illeggibili i database già cifrati in passato.
    """

    def __init__(self, password: str = ""):
        """
        Inizializza il gestore di crittografia.

        Args:
            password (str): Password utente per derivare la chiave. Se vuota, usa una chiave predefinita.
        """
        self.password = password
        self._has_key = bool(password)

    def _derive_key(self, password: str, salt: bytes) -> bytes:
        """Deriva una chiave Fernet (32-byte URL-safe base64) dalla password con PBKDF2."""
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

        kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=_PBKDF2_ITERATIONS)
        return base64.urlsafe_b64encode(kdf.derive(password.encode('utf-8')))

    def _derive_key_legacy(self, password: str) -> bytes:
        """Vecchio schema di derivazione (SHA-256 diretto, senza salt).

        Mantenuto solo per decifrare i database creati con versioni precedenti
        dell'app: non va usato per nuove cifrature.
        """
        digest = hashlib.sha256(password.encode()).digest()
        return base64.urlsafe_b64encode(digest)

    def encrypt(self, data: str) -> bytes:
        """Cifra una stringa JSON con un nuovo salt casuale (prependuto al risultato)."""
        if not self._has_key:
            raise ValueError("Nessuna chiave di crittografia disponibile.")
        salt = os.urandom(_SALT_SIZE)
        key = self._derive_key(self.password, salt)
        return salt + Fernet(key).encrypt(data.encode('utf-8'))

    def decrypt(self, encrypted_data: bytes) -> str:
        """Decifra dati cifrati, supportando sia il formato attuale (salt+token) sia quello legacy."""
        if not self._has_key:
            raise ValueError("Nessuna chiave di crittografia disponibile.")
        if encrypted_data.startswith(_LEGACY_TOKEN_PREFIX):
            key = self._derive_key_legacy(self.password)
            token = encrypted_data
        else:
            salt, token = encrypted_data[:_SALT_SIZE], encrypted_data[_SALT_SIZE:]
            key = self._derive_key(self.password, salt)
        return Fernet(key).decrypt(token).decode('utf-8')

    @staticmethod
    def is_encrypted(file_path: str) -> bool:
        """Verifica se un file è cifrato (contiene dati binari)."""
        try:
            if os.path.getsize(file_path) < 4:
                return False
            with open(file_path, 'rb') as f:
                first_bytes = f.read(4)
                # I file JSON iniziano con '{' o '['
                return not (first_bytes.startswith(b'{') or first_bytes.startswith(b'['))
        except OSError:
            return False


@dataclass
class EsitoAggiornamento:
    """Risultato del controllo aggiornamenti (errore valorizzato se il controllo e' fallito)."""
    disponibile: bool = False
    versione: str = ""
    url: str = ""
    changelog: str = ""
    errore: str = ""


class UpdateManager:
    """Gestisce il controllo degli aggiornamenti interrogando le API di GitHub Releases."""

    TIMEOUT_SECONDI = 10

    @staticmethod
    def _parse_version(v: str) -> Tuple[int, int, int]:
        """Estrae i numeri e li normalizza a 3 componenti ("v1.0" -> (1, 0, 0))."""
        numeri = re.findall(r'\d+', v)
        componenti = (list(map(int, numeri)) + [0, 0, 0])[:3]
        return (componenti[0], componenti[1], componenti[2])

    @staticmethod
    def check_for_updates() -> EsitoAggiornamento:
        """Verifica la presenza di una nuova release su GitHub confrontando i Tag.

        Non solleva eccezioni: in caso di problemi restituisce un esito con `errore`.
        """
        try:
            config.logger.info(f"Controllo aggiornamenti da {config.GITHUB_API_URL}")
            # User-Agent richiesto dalle API GitHub
            req = urllib.request.Request(config.GITHUB_API_URL, headers={'User-Agent': 'GestioneFeriePAR'})

            with urllib.request.urlopen(req, timeout=UpdateManager.TIMEOUT_SECONDI) as response:
                if response.status != 200:
                    return EsitoAggiornamento(versione=config.APP_VERSION, errore=f"Risposta GitHub {response.status}")
                data = json.loads(response.read().decode('utf-8'))

            latest_version = data.get("tag_name", "").strip()
            if not latest_version:
                config.logger.warning("Nessun tag di versione trovato nella risposta GitHub.")
                return EsitoAggiornamento(versione=config.APP_VERSION, errore="Nessuna versione pubblicata.")

            if UpdateManager._parse_version(latest_version) > UpdateManager._parse_version(config.APP_VERSION):
                config.logger.info(f"Aggiornamento disponibile: {latest_version}")
                return EsitoAggiornamento(
                    disponibile=True,
                    versione=latest_version,
                    url=data.get("html_url", config.GITHUB_RELEASES_URL),
                    changelog=(data.get("body") or "").strip(),
                )
            config.logger.info("Nessun aggiornamento disponibile.")
            return EsitoAggiornamento(versione=config.APP_VERSION)

        except urllib.error.URLError as e:
            config.logger.warning(f"Errore di rete durante il controllo aggiornamenti: {e}")
            return EsitoAggiornamento(versione=config.APP_VERSION, errore=f"Connessione a GitHub non riuscita: {e}")
        except Exception as e:
            config.logger.error(f"Errore controllo aggiornamenti: {e}", exc_info=True)
            return EsitoAggiornamento(versione=config.APP_VERSION, errore=f"Errore imprevisto: {e}")


class CalendarManager:
    """Gestisce l'estrazione intelligente dei giorni collettivi (Cal) dalle mail."""

    def __init__(self) -> None:
        self.testo_mail: str = ""
        self.date_collettive: Set[str] = set()
        # Mappa data ISO -> tipo assenza collettiva (FERIE/PAR).
        # Serve per scalare automaticamente le date del calendario dai saldi,
        # anche quando non sono state inserite manualmente nello storico.
        self.tipi_collettivi: Dict[str, str] = {}

    def aggiorna_da_testo(self, testo: str) -> int:
        """
        Analizza il testo della mail e popola il set di date collettive.

        Args:
            testo (str): Testo grezzo copiato dalla mail aziendale.

        Returns:
            int: Numero di giorni lavorativi collettivi identificati.
        """
        self.testo_mail = testo
        self.date_collettive.clear()
        self.tipi_collettivi.clear()

        mesi_it: Dict[str, int] = config.MESI_IT_NUMERO

        anno_corrente = date.today().year

        for linea in testo.split('\n'):
            linea_lower = linea.strip().lower()
            if not linea_lower:
                continue

            m_year = re.search(r'\b(20\d{2})\b', linea_lower)
            year_esteso = int(m_year.group(1)) if m_year else anno_corrente

            tipo_collettivo = self._tipo_da_linea(linea_lower)

            pat_range = (
                r'da[l]?\s+(?:[a-zì]+\s+)?(\d{1,2})\s*(?:([a-z]+)\s+)?(?:20\d{2}\s+)?'
                r'a[l]?\s+(?:[a-zì]+\s+)?(\d{1,2})\s+([a-z]+)'
            )
            m_range = re.search(pat_range, linea_lower)

            if m_range:
                d_start_str, m_start_str, d_end_str, m_end_str = m_range.groups()
                m_start_str = m_start_str if m_start_str else m_end_str

                if m_start_str in mesi_it and m_end_str in mesi_it:
                    y_start = year_esteso
                    if mesi_it[m_start_str] == 12 and mesi_it[m_end_str] == 1:
                        y_start = year_esteso - 1

                    start_date = QDate(y_start, mesi_it[m_start_str], int(d_start_str))
                    end_date = QDate(year_esteso, mesi_it[m_end_str], int(d_end_str))

                    if start_date.isValid() and end_date.isValid():
                        curr = start_date
                        while curr <= end_date:
                            if not utils.is_giorno_festivo(curr):
                                self._aggiungi_data_collettiva(curr, tipo_collettivo)
                            curr = curr.addDays(1)
                    continue

            mese_trovato = None
            for m, m_int in mesi_it.items():
                if m in linea_lower:
                    mese_trovato = m_int
                    break

            if mese_trovato:
                # Toglie numeri che non sono giorni del mese: durate ("2 giorni"), orari ("9:30", "ore 9", "9h")
                linea_pulita = re.sub(r'\b\d+\s*(gg|giorni)\b', '', linea_lower)
                linea_pulita = re.sub(
                    r'\b\d{1,2}[:.]\d{2}\b|\bore\s+\d{1,2}\b|\b\d{1,2}\s*(?:h|ore)\b', '', linea_pulita
                )
                giorni = re.findall(r'\b(\d{1,2})\b', linea_pulita)
                for g_str in giorni:
                    try:
                        d_val = int(g_str)
                        if 1 <= d_val <= 31:
                            qdate = QDate(year_esteso, mese_trovato, d_val)
                            if qdate.isValid() and not utils.is_giorno_festivo(qdate):
                                self._aggiungi_data_collettiva(qdate, tipo_collettivo)
                    except ValueError:
                        continue

            # Senza anno accetta solo "gg/mm": "3-4" o "9.30" sono troppo ambigui (intervalli, orari).
            pattern_numerico = r"\b(\d{1,2})([/\.-])(\d{1,2})(?:[/\.-](\d{4}|\d{2}))?\b"
            for d_str, sep, m_str, y_str in re.findall(pattern_numerico, linea_lower):
                if not y_str and sep != "/":
                    continue
                try:
                    d, m = int(d_str), int(m_str)
                    y = int(y_str) if y_str else year_esteso
                    if y < 100:
                        y += 2000
                    qdate = QDate(y, m, d)
                    if qdate.isValid() and not utils.is_giorno_festivo(qdate):
                        self._aggiungi_data_collettiva(qdate, tipo_collettivo)
                except ValueError:
                    continue

        return len(self.date_collettive)

    def _tipo_da_linea(self, linea_lower: str) -> str:
        """Deduce il tipo assenza dalla riga del calendario aziendale."""
        if re.search(r'\bpar\b', linea_lower):
            return config.TIPO_PAR
        if re.search(r'\bferie\b', linea_lower):
            return config.TIPO_FERIE
        # Default prudente: in assenza di indicazione, mantiene il vecchio comportamento
        # di sola marcatura calendario e usa FERIE come tipo scalabile.
        return config.TIPO_FERIE

    def _aggiungi_data_collettiva(self, qdate: QDate, tipo: str) -> None:
        """Registra una data collettiva con il relativo tipo FERIE/PAR."""
        key = qdate.toString(config.DATE_FORMAT_INTERNAL)
        self.date_collettive.add(key)
        self.tipi_collettivi[key] = tipo

    def is_collettivo(self, qdate: QDate) -> bool:
        """Verifica se una data specifica rientra nei giorni collettivi."""
        return qdate.toString(config.DATE_FORMAT_INTERNAL) in self.date_collettive

    def tipo_collettivo(self, qdate: QDate) -> str:
        """Restituisce il tipo FERIE/PAR associato alla data collettiva."""
        return self.tipi_collettivi.get(qdate.toString(config.DATE_FORMAT_INTERNAL), config.TIPO_FERIE)

    def assenze_collettive_programmate(self) -> List[Dict[str, Any]]:
        """Restituisce le date collettive come assenze virtuali da 8 ore."""
        result: List[Dict[str, Any]] = []
        for key in sorted(self.date_collettive):
            qdate = QDate.fromString(key, config.DATE_FORMAT_INTERNAL)
            if qdate.isValid():
                result.append({
                    "data": qdate,
                    "tipo": self.tipi_collettivi.get(key, config.TIPO_FERIE),
                    "ore": config.MAX_ORE_GIORNALIERE,
                    "origine": "Calendario",
                })
        return result


class DataManager:
    """Gestisce la persistenza dei dati utente su file JSON locale (con crittografia opzionale)."""

    def __init__(self, password: str = "") -> None:
        """
        Inizializza il DataManager.

        Args:
            password (str): Password per la crittografia. Se vuota, i dati verranno salvati in chiaro.
        """
        self.calendario = CalendarManager()
        self.nominativo: str = ""
        self.matricola: str = ""
        self.data_assunzione: str = ""
        self.res_ap_ferie: float = 0.0
        self.res_ap_par: float = 0.0
        self.includi_patrono: bool = True
        # False finche' la data di assunzione e' quella di default: va confermata dall'utente.
        self.data_assunzione_impostata: bool = False
        # (anno, mese) dell'ultima busta da cui arriva il Residuo AP: una busta piu' vecchia non lo sovrascrive.
        self.res_ap_periodo: Optional[Tuple[int, int]] = None
        # Se valorizzato, salva() rifiuta di scrivere: il file esistente non e' stato letto
        # e verrebbe sovrascritto con dati vuoti.
        self.salvataggio_bloccato: str = ""
        self._backup_fatto: bool = False
        self.storico_assenze: List[Dict[str, Any]] = []
        self.imposta_password(password)
        self.reset()

    def imposta_password(self, password: str) -> None:
        """Imposta (o, se vuota, rimuove) la password di cifratura usata dai prossimi salvataggi."""
        self.password = password
        self.encryption_manager = EncryptionManager(password) if HAS_CRYPTOGRAPHY and password else None

    def reset(self) -> None:
        """Resetta in memoria tutti i parametri ai valori di default."""
        self.nominativo = ""
        self.matricola = ""
        self.data_assunzione = QDate.currentDate().addYears(-5).toString(config.DATE_FORMAT_INTERNAL)
        self.res_ap_ferie = 0.0
        self.res_ap_par = 0.0
        self.res_ap_periodo = None
        self.includi_patrono = True
        self.data_assunzione_impostata = False
        self.storico_assenze.clear()
        self.calendario.aggiorna_da_testo("")

    def _crea_payload(self) -> Dict[str, Any]:
        """Crea il dizionario JSON completo dei dati correnti."""
        storico_serial = [
            {"data": item["data"].toString(config.DATE_FORMAT_INTERNAL),
             "tipo": item["tipo"], "ore": item["ore"]}
            for item in self.storico_assenze
        ]
        return {
            "versione_app": config.APP_VERSION,
            "nominativo": self.nominativo,
            "matricola": self.matricola,
            "data_assunzione": self.data_assunzione,
            "res_ap_ferie_start": self.res_ap_ferie,
            "res_ap_par_start": self.res_ap_par,
            "res_ap_periodo": list(self.res_ap_periodo) if self.res_ap_periodo else None,
            "includi_patrono": self.includi_patrono,
            "storico_assenze": storico_serial,
            "testo_mail_calendario": self.calendario.testo_mail
        }

    def _applica_payload(self, raw: Dict[str, Any]) -> None:
        """Sostituisce completamente i dati in memoria con quelli letti da un payload JSON."""
        self.reset()
        self.nominativo = raw.get("nominativo", "")
        self.matricola = raw.get("matricola", "")
        if raw.get("data_assunzione"):
            self.data_assunzione = raw["data_assunzione"]
            self.data_assunzione_impostata = True
        self.res_ap_ferie = float(raw.get("res_ap_ferie_start", 0.0))
        self.res_ap_par = float(raw.get("res_ap_par_start", 0.0))
        periodo = raw.get("res_ap_periodo")
        self.res_ap_periodo = (int(periodo[0]), int(periodo[1])) if periodo else None
        self.includi_patrono = raw.get("includi_patrono", True)

        testo_mail = raw.get("testo_mail_calendario", "")
        self.calendario.aggiorna_da_testo(testo_mail)

        storico_raw = raw.get("storico_assenze", [])
        self.storico_assenze.clear()
        for item in storico_raw:
            qdate = QDate.fromString(item["data"], config.DATE_FORMAT_INTERNAL)
            if qdate.isValid():
                self.storico_assenze.append({
                    "data": qdate,
                    "tipo": item["tipo"],
                    "ore": float(item["ore"])
                })
        self.storico_assenze.sort(key=lambda x: x["data"])

    def _leggi_payload_da_file(self, path: str) -> Dict[str, Any]:
        """Legge e restituisce un payload JSON da file (con decrittografia se necessario)."""
        try:
            # Verifica se il file è cifrato
            if HAS_CRYPTOGRAPHY and self.encryption_manager and EncryptionManager.is_encrypted(path):
                with open(path, 'rb') as f:
                    encrypted_data = f.read()
                decrypted_data = self.encryption_manager.decrypt(encrypted_data)
                raw = json.loads(decrypted_data)
            else:
                # Prova a leggere come JSON in chiaro
                with open(path, 'r', encoding='utf-8') as f:
                    raw = json.load(f)

            if not isinstance(raw, dict):
                raise ValueError("Il file non contiene un database valido.")
            return raw
        except json.JSONDecodeError as e:
            config.logger.error(f"Errore decodifica JSON in {path}: {e}")
            raise ValueError(f"File corrotto o non valido: {e}")
        except Exception as e:
            config.logger.error(f"Errore lettura file {path}: {e}")
            raise ValueError(f"Impossibile leggere il file: {e}")

    @staticmethod
    def _percorsi_backup_rotanti() -> List[str]:
        """Restituisce i percorsi dei backup rotanti in ordine dal più recente al più vecchio."""
        return [config.FILE_BACKUP] + [
            f"{config.FILE_BACKUP}.{i}" for i in range(1, config.MAX_BACKUP_COUNT)
        ]

    def _ruota_backup(self) -> None:
        """Fa scorrere i backup esistenti (.bak, .bak.1, .bak.2, ...) prima di crearne uno nuovo,
        così da mantenere più copie storiche invece di sovrascrivere l'unico backup disponibile."""
        percorsi = self._percorsi_backup_rotanti()
        for i in range(len(percorsi) - 1, 0, -1):
            src, dst = percorsi[i - 1], percorsi[i]
            if os.path.exists(src):
                shutil.move(src, dst)

    def _salva_payload_su_file(self, path: str, payload: Dict[str, Any], crea_backup: bool = False) -> None:
        """Scrive un payload JSON su file (con crittografia se disponibile).

        Se `crea_backup` è True, ruota i backup rotanti prima di scriverne uno nuovo.
        """
        try:
            if crea_backup and os.path.exists(path):
                self._ruota_backup()
                shutil.copy2(path, config.FILE_BACKUP)

            # Salva con crittografia se disponibile e password impostata
            if HAS_CRYPTOGRAPHY and self.encryption_manager and self.password:
                json_data = json.dumps(payload, indent=4, ensure_ascii=False)
                dati = self.encryption_manager.encrypt(json_data)
                mode = 'wb'
                config.logger.info(f"Dati salvati con crittografia in {path}")
            else:
                # Salva in chiaro (fallback)
                dati = json.dumps(payload, indent=4, ensure_ascii=False)
                mode = 'w'
                if not HAS_CRYPTOGRAPHY:
                    config.logger.warning(f"Dati salvati in chiaro in {path} (cryptography non installato)")
                elif not self.password:
                    config.logger.warning(f"Dati salvati in chiaro in {path} (nessuna password fornita)")

            # Scrittura atomica: prima su file temporaneo poi rename, cosi' un
            # crash a meta' scrittura non corrompe il database esistente.
            fd, tmp_path = tempfile.mkstemp(dir=os.path.dirname(path) or '.', prefix='.tmp_')
            try:
                if mode == 'wb':
                    with os.fdopen(fd, mode) as f:
                        f.write(dati)
                else:
                    with os.fdopen(fd, mode, encoding='utf-8') as f:
                        f.write(dati)
                os.replace(tmp_path, path)
            except BaseException:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
                raise
        except Exception as e:
            config.logger.error(f"Errore salvataggio file {path}: {e}")
            raise OSError(f"Impossibile salvare il file: {e}")

    def carica(self) -> bool:
        """Carica i dati utente dal file di salvataggio predefinito."""
        if not os.path.exists(config.FILE_DATI):
            config.logger.info("Nessun file di dati esistente. Verrà creato un nuovo database.")
            return False
        try:
            self._applica_payload(self._leggi_payload_da_file(config.FILE_DATI))
            config.logger.info(f"Dati caricati correttamente da {config.FILE_DATI}")
            return True
        except (OSError, json.JSONDecodeError, ValueError, KeyError) as e:
            config.logger.error(f"Errore caricamento dati da {config.FILE_DATI}: {e}")
            return False

    def carica_da_file(self, path: str) -> Tuple[bool, str]:
        """Carica un database salvato dall'utente e sostituisce completamente i dati correnti."""
        try:
            self._applica_payload(self._leggi_payload_da_file(path))
            self.salvataggio_bloccato = ""
            return True, ""
        except (OSError, json.JSONDecodeError, ValueError, KeyError) as e:
            return False, str(e)

    def salva(
        self, nominativo: str, matricola: str, data_assunzione_str: str, includi_patrono: bool
    ) -> Tuple[bool, str]:
        """Salva i dati correnti sul database predefinito effettuando un backup preventivo."""
        if self.salvataggio_bloccato:
            return False, self.salvataggio_bloccato

        self.nominativo = nominativo
        self.matricola = matricola
        self.data_assunzione = data_assunzione_str
        self.includi_patrono = includi_patrono

        try:
            # Backup solo al primo salvataggio della sessione: con l'autosalvataggio, uno per salvataggio
            # riempirebbe in pochi secondi tutte le copie rotanti con lo stesso stato.
            self._salva_payload_su_file(config.FILE_DATI, self._crea_payload(), crea_backup=not self._backup_fatto)
            self._backup_fatto = True
            config.logger.info(f"Dati salvati correttamente in {config.FILE_DATI}")
            return True, ""
        except OSError as e:
            config.logger.error(f"Errore salvataggio dati: {e}")
            return False, str(e)

    def salva_su_file(self, path: str) -> Tuple[bool, str]:
        """Esporta il database corrente in un file JSON scelto dall'utente."""
        try:
            self._salva_payload_su_file(path, self._crea_payload(), crea_backup=False)
            return True, ""
        except OSError as e:
            return False, str(e)

    def elimina_salvataggi(self) -> bool:
        """Rimuove permanentemente il file di salvataggio e tutti i backup rotanti dal disco."""
        try:
            if os.path.exists(config.FILE_DATI):
                os.remove(config.FILE_DATI)
            for percorso in self._percorsi_backup_rotanti():
                if os.path.exists(percorso):
                    os.remove(percorso)
            self.salvataggio_bloccato = ""
            return True
        except OSError as e:
            config.logger.error(f"Errore eliminazione file: {e}")
            return False

    def calcola_saldi(
        self,
        data_assunzione: date,
        includi_patrono: bool,
        oggi: Optional[date] = None,
        includi_futuri: bool = False,
    ) -> Dict[str, Dict[str, float]]:
        """
        Calcola i saldi di Ferie e PAR in modo indipendente dalla UI.

        Args:
            data_assunzione (date): Data di assunzione del dipendente.
            includi_patrono (bool): Se includere il S. Patrono (+8h).
            oggi (date, optional): Data di riferimento per il calcolo. Default: date.today().
            includi_futuri (bool, optional): Se True, include nel prospetto anche le
                assenze future dell'anno corrente (a calendario e non), scalandole in
                cascata prima sull'AP residuo e poi sull'AC residuo. Default: False.

        Returns:
            Dict[str, Dict[str, float]]: Dizionario con i risultati per Ferie e PAR.
        """
        if oggi is None:
            oggi = date.today()

        calc = CalcolatoreLogica()
        sp_ferie, sp_par = calc.calcola_spettanze(data_assunzione, includi_patrono, data_riferimento=oggi)
        mesi = calc.calcola_mesi_maturati(data_assunzione, oggi)

        god = self._goduto_anno(oggi.year, oggi)
        god_f_totale, god_f_cal, futuri_f_ore = god[config.TIPO_FERIE]
        god_p_totale, god_p_cal, futuri_p_ore = god[config.TIPO_PAR]

        # Residuo AP all'1/1 dell'anno corrente (riportato dal saldo di fine anno se l'ultima busta e' vecchia)
        res_ap_ferie, res_ap_par = self.res_ap_a_inizio_anno(oggi.year, data_assunzione, includi_patrono)

        mat_f = (sp_ferie / 12.0) * mesi
        mat_p = (sp_par / 12.0) * mesi

        god_f_normale = max(0.0, god_f_totale - god_f_cal)
        god_p_normale = max(0.0, god_p_totale - god_p_cal)

        risultato_ferie = calc.fifo_avanzato(
            sp_ferie, res_ap_ferie, mat_f, god_f_normale, god_f_cal
        )
        risultato_par = calc.fifo_avanzato(
            sp_par, res_ap_par, mat_p, god_p_normale, god_p_cal
        )

        self._applica_futuri_cascata(risultato_ferie, futuri_f_ore, includi_futuri)
        self._applica_futuri_cascata(risultato_par, futuri_p_ore, includi_futuri)

        return {
            "ferie": risultato_ferie,
            "par": risultato_par
        }

    def _goduto_anno(self, anno: int, rif: date) -> Dict[str, Tuple[float, float, float]]:
        """Ore per tipo nell'`anno`: {tipo: (goduto totale fino a `rif`, di cui a calendario, future dopo `rif`)}.

        Il Residuo AP vale all'1/1 dell'anno (gia' al netto degli anni precedenti): contano solo
        le assenze dell'anno richiesto.
        """
        totale = {config.TIPO_FERIE: [0.0, 0.0, 0.0], config.TIPO_PAR: [0.0, 0.0, 0.0]}
        rif_tuple = (rif.year, rif.month, rif.day)
        for x in self.assenze_effettive_e_programmate():
            if x["data"].year() != anno or x["tipo"] not in totale:
                continue
            voce = totale[x["tipo"]]
            if (x["data"].year(), x["data"].month(), x["data"].day()) > rif_tuple:
                voce[2] += x["ore"]
                continue
            voce[0] += x["ore"]
            if self.calendario.is_collettivo(x["data"]) or x.get("origine") == "Calendario":
                voce[1] += x["ore"]
        return {tipo: (v[0], v[1], v[2]) for tipo, v in totale.items()}

    def _saldi_fine_anno(
        self, anno: int, res_ap_ferie: float, res_ap_par: float, data_assunzione: date, includi_patrono: bool
    ) -> Tuple[float, float]:
        """Saldo (AP + maturato - goduto) di Ferie e PAR al 31/12/`anno`, dicembre incluso."""
        calc = CalcolatoreLogica()
        fine = date(anno, 12, 31)
        sp_ferie, sp_par = calc.calcola_spettanze(data_assunzione, includi_patrono, data_riferimento=fine)
        mesi = calc.calcola_mesi_maturati(data_assunzione, fine, a_fine_anno=True)
        god = self._goduto_anno(anno, fine)
        saldi = []
        voci = ((sp_ferie, res_ap_ferie, config.TIPO_FERIE), (sp_par, res_ap_par, config.TIPO_PAR))
        for diritto, res_ap, tipo in voci:
            totale, cal, _ = god[tipo]
            saldi.append(CalcolatoreLogica.fifo_avanzato(
                diritto, res_ap, diritto / 12.0 * mesi, max(0.0, totale - cal), cal
            )["saldo"])
        return saldi[0], saldi[1]

    def res_ap_a_inizio_anno(
        self, anno: int, data_assunzione: date, includi_patrono: bool
    ) -> Tuple[float, float]:
        """Residui AP (Ferie, PAR) all'1/1 di `anno`.

        Il residuo importato/inserito vale all'1/1 dell'anno della sua busta. Se quell'anno e'
        precedente ad `anno`, viene riportato avanti anno per anno col saldo di fine anno
        (calcolato fino a dicembre); la busta di gennaio lo confermera' o lo correggera'.
        """
        ferie, par = self.res_ap_ferie, self.res_ap_par
        if self.res_ap_periodo is None:
            return ferie, par
        for k in range(self.res_ap_periodo[0], anno):
            ferie, par = self._saldi_fine_anno(k, ferie, par, data_assunzione, includi_patrono)
        return ferie, par

    @staticmethod
    def _applica_futuri_cascata(
        risultato: Dict[str, float], futuri_ore: float, includi_futuri: bool
    ) -> None:
        """Applica le ore future pianificate in cascata AP -> AC quando il toggle è attivo."""
        risultato["futuri_pianificati"] = futuri_ore
        risultato["futuri_inclusi"] = futuri_ore if includi_futuri else 0.0
        if not includi_futuri or futuri_ore <= 0.0:
            return

        ap_restante_base = risultato["res_ap_netto"]
        consumo_ap = min(futuri_ore, max(ap_restante_base, 0.0))
        consumo_ac = futuri_ore - consumo_ap

        risultato["ap_scalato_anno_corrente"] += consumo_ap
        risultato["ap_scalato_totale"] += consumo_ap
        risultato["res_ap_netto"] = ap_restante_base - consumo_ap
        risultato["ac_usato"] += consumo_ac
        risultato["ac_restante"] = risultato["maturato"] - risultato["ac_usato"]
        risultato["maturato_netto"] = risultato["ac_restante"]
        risultato["goduto_tot"] += futuri_ore
        risultato["saldo"] = risultato["res_ap_netto"] + risultato["ac_restante"]
        risultato["presunto_fine_anno"] = (
            risultato["res_ap_netto"] + risultato["diritto"] - risultato["ac_usato"]
        )

    def assenze_effettive_e_programmate(self) -> List[Dict[str, Any]]:
        """
        Unisce storico reale, assenze personali programmate e calendario collettivo,
        evitando doppi conteggi.

        Nota: le assenze personali future restano salvate nello storico_assenze come
        normali record, ma vengono marcate a runtime con origine="Programmata"
        per renderle distinguibili nella UI, nel report e nel CSV.
        """
        oggi = QDate.currentDate()
        righe: List[Dict[str, Any]] = []

        for item in self.storico_assenze:
            origine = "Programmata" if item["data"] > oggi else "Storico"
            righe.append({**item, "origine": origine})

        date_storico = {
            item["data"].toString(config.DATE_FORMAT_INTERNAL)
            for item in self.storico_assenze
        }

        for item in self.calendario.assenze_collettive_programmate():
            key = item["data"].toString(config.DATE_FORMAT_INTERNAL)
            if key not in date_storico:
                righe.append(item)

        righe.sort(key=lambda x: (x["data"], x["tipo"], x.get("origine", "")))
        return righe

    def residuo_ap_riportato(self, oggi: Optional[date] = None) -> bool:
        """True se il Residuo AP importato e' di un anno passato e quindi viene riportato col saldo di fine anno."""
        oggi = oggi or date.today()
        return self.res_ap_periodo is not None and self.res_ap_periodo[0] < oggi.year

    def _confronta_con_saldo_fine_anno(self, anno: int, dati: Dict[str, Any]) -> List[str]:
        """Avvisi se il Res.AP di una busta dell'`anno` differisce dal saldo calcolato a fine anno precedente."""
        attesi = self.res_ap_a_inizio_anno(anno, date.fromisoformat(self.data_assunzione), self.includi_patrono)
        avvisi = []
        for nome, atteso in (("ferie", attesi[0]), ("par", attesi[1])):
            if dati.get(nome) and abs(dati[nome]["res_ap"] - atteso) > 0.02:
                busta = utils.format_ore_decimali(dati[nome]["res_ap"])
                avvisi.append(
                    f"Res.AP {nome.upper()} della busta ({busta}) diverso dal saldo calcolato a fine {anno - 1} "
                    f"({utils.format_ore_decimali(atteso)}): controlla di aver importato tutte le buste fino a dicembre"
                )
        return avvisi

    def importa_dati_busta(self, dati: Dict[str, Any]) -> Tuple[int, List[str]]:
        """Unisce nello storico i dati letti da una busta (output di BustaPageParser.parse).

        Il Residuo AP viene aggiornato solo se la busta e' piu' recente dell'ultima gia' importata
        (importare i PDF in ordine sparso non deve far tornare indietro il residuo).
        Se la busta e' di un anno successivo all'ultimo residuo (es. gennaio), il suo Res.AP viene
        confrontato col saldo di fine anno calcolato fino a dicembre: devono coincidere.

        Returns:
            Tuple[int, List[str]]: (numero di assenze nuove, avvisi da mostrare all'utente).
        """
        avvisi: List[str] = []
        anno, mese = dati.get("anno"), dati.get("mese")
        periodo = (anno, mese) if anno and mese else None

        if not periodo:
            avvisi.append("mese/anno non riconosciuti")

        if dati.get("ferie") is None or dati.get("par") is None:
            avvisi.append("Residuo AP non trovato per " + (
                "Ferie e PAR" if dati.get("ferie") is None and dati.get("par") is None
                else "Ferie" if dati.get("ferie") is None else "PAR"))

        if periodo and self.res_ap_periodo and periodo[0] > self.res_ap_periodo[0] and self.data_assunzione_impostata:
            avvisi += self._confronta_con_saldo_fine_anno(periodo[0], dati)

        if dati.get("ferie") or dati.get("par"):
            if periodo and (self.res_ap_periodo is None or periodo > self.res_ap_periodo):
                if dati.get("ferie"):
                    self.res_ap_ferie = dati["ferie"]["res_ap"]
                if dati.get("par"):
                    self.res_ap_par = dati["par"]["res_ap"]
                self.res_ap_periodo = periodo
            elif not periodo and self.res_ap_periodo is None:
                # Busta senza periodo: nessun confronto possibile, vale solo se non c'e' un residuo datato.
                if dati.get("ferie"):
                    self.res_ap_ferie = dati["ferie"]["res_ap"]
                if dati.get("par"):
                    self.res_ap_par = dati["par"]["res_ap"]
            else:
                avvisi.append("Residuo AP non aggiornato: esiste una busta piu' recente gia' importata")

        aggiunte = 0
        for g in dati.get("giornate", []):
            if not any(a["data"] == g["data"] and a["tipo"] == g["tipo"] for a in self.storico_assenze):
                self.storico_assenze.append(g)
                aggiunte += 1
        self.storico_assenze.sort(key=lambda x: x["data"])
        return aggiunte, avvisi

    def esporta_csv(self, path: str) -> bool:
        """Esporta lo storico delle assenze in formato CSV delimitato da punto e virgola."""
        import csv
        try:
            oggi = QDate.currentDate()
            with open(path, 'w', encoding='utf-8', newline='') as f:
                writer = csv.writer(f, delimiter=';')
                writer.writerow(["Data", "Tipo", "Ore", "Info"])
                for item in self.storico_assenze:
                    is_cal = self.calendario.is_collettivo(item['data'])
                    if is_cal:
                        info = "(Cal)"
                    elif item['data'] > oggi:
                        info = "(Programmata)"
                    else:
                        info = ""
                    ore_formattate = f"{item['ore']:.2f}".replace('.', ',')
                    writer.writerow([
                        item['data'].toString(config.DATE_FORMAT_DISPLAY),
                        item['tipo'],
                        ore_formattate,
                        info,
                    ])
            return True
        except OSError:
            return False


class BustaPageParser:
    """Gestisce il parsing intelligente dei cedolini Zucchetti in formato PDF."""

    MESI_ITA = {nome.upper(): i + 1 for i, nome in enumerate(config.MESI_NOMI_IT)}

    def leggi_testo(self, file_path: str) -> str:
        """Legge ed estrae tutto il testo da un file PDF o TXT."""
        try:
            if file_path.lower().endswith(".pdf"):
                if not HAS_PYPDF:
                    config.logger.error("Libreria pypdf non installata. Impossibile leggere PDF.")
                    raise ImportError("Libreria pypdf non installata.")
                reader = PdfReader(file_path)
                testo = "\n".join(p.extract_text() or "" for p in reader.pages)
                config.logger.info(f"Testo estratto da PDF: {file_path}")
                return testo
            else:
                with open(file_path, 'r', encoding='utf-8') as f:
                    testo = f.read()
                config.logger.info(f"Testo letto da file TXT: {file_path}")
                return testo
        except Exception as e:
            config.logger.error(f"Errore lettura file {file_path}: {e}")
            raise ValueError(f"Impossibile leggere il file {file_path}: {e}")

    def parse(self, text: str) -> Dict[str, Any]:
        """
        Analizza il testo della busta paga estrapolando i Residui AP
        e lo storico delle singole giornate godute nel mese.
        """
        tc = text.replace('"', '').replace("'", "")
        result: Dict[str, Any] = {
            "ferie": None, "par": None, "mese": None, "anno": None,
            "mese_str": "", "giornate": []
        }

        # Quantificatore non greedy: con Ferie e PAR vicini deve prendere il PRIMO "Res.AP" dopo l'etichetta.
        pat_f = r"\bFERIE\b(?:.|\n){0,60}?Res\.?AP\s*(-?[\d\.,]+)"
        pat_p = r"\bP\.?A\.?R\b\.?(?:.|\n){0,60}?Res\.?AP\s*(-?[\d\.,]+)"

        m = re.search(pat_f, tc, re.IGNORECASE)
        if m:
            result["ferie"] = {"res_ap": utils.parse_ore_zucchetti(m.group(1))}

        m = re.search(pat_p, tc, re.IGNORECASE)
        if m:
            result["par"] = {"res_ap": utils.parse_ore_zucchetti(m.group(1))}

        m = re.search(
            r"(GENNAIO|FEBBRAIO|MARZO|APRILE|MAGGIO|GIUGNO|LUGLIO|AGOSTO|"
            r"SETTEMBRE|OTTOBRE|NOVEMBRE|DICEMBRE)\s+(\d{4})",
            tc, re.IGNORECASE
        )
        if m:
            result["mese_str"] = m.group(1).capitalize()
            result["mese"] = self.MESI_ITA.get(m.group(1).upper())
            result["anno"] = int(m.group(2))

            pat_g = r"(\d{2})[A-Z][\s\d,]*?(132|134)[\s,]+(-?\d{1,2},\d{2})"
            for giorno_str, codice, ore_str in re.findall(pat_g, tc):
                try:
                    data_q = QDate(result["anno"], result["mese"], int(giorno_str))  # type: ignore
                    if data_q.isValid():
                        result["giornate"].append({
                            "data": data_q,
                            "tipo": config.TIPO_FERIE if codice == config.CODICE_FERIE_BUSTA else config.TIPO_PAR,
                            "ore": utils.parse_ore_zucchetti(ore_str)
                        })
                except ValueError:
                    continue
        return result


class CalcolatoreLogica:
    """Classe dedicata al calcolo di ratei, spettanze e logiche di scalamento (FIFO)."""

    @staticmethod
    def calcola_mesi_maturati(data_assunzione: date, data_calcolo: date, a_fine_anno: bool = False) -> int:
        """Calcola quanti mesi ha maturato il dipendente nell'anno di `data_calcolo`.

        Di norma conta i mesi chiusi prima del mese corrente; con `a_fine_anno` conta tutti e 12
        (saldo finale dell'anno, dicembre incluso).
        """
        if data_assunzione > data_calcolo:
            return 0
        mesi_chiusi = 12 if a_fine_anno else data_calcolo.month - 1
        if data_assunzione.year == data_calcolo.year:
            mesi_lavorati = mesi_chiusi - data_assunzione.month + 1
            if data_assunzione.day > 15:
                mesi_lavorati -= 1
            return max(0, mesi_lavorati)
        elif data_assunzione.year < data_calcolo.year:
            return mesi_chiusi
        return 0

    @staticmethod
    def calcola_spettanze(
        d_ass: date, includi_patrono: bool, data_riferimento: Optional[date] = None
    ) -> Tuple[float, float]:
        """Calcola i diritti annui maturabili per Ferie e PAR basandosi sull'anzianità.

        Fino al 31/12/2026 le ore aggiuntive per anzianità (8h oltre 10 anni; 40h in
        totale, cioè 8 + 32, oltre 18 anni; non cumulabili) spettano nelle Ferie.
        Dal 01/01/2027 confluiscono nei PAR
        (104h / 112h / 144h), lasciando le Ferie base a 160h (+8h S. Patrono se attivo).

        Args:
            d_ass (date): Data di assunzione.
            includi_patrono (bool): Se includere il S. Patrono (+8h sulle Ferie).
            data_riferimento (date, optional): Data usata per il calcolo dell'anzianità
                e per stabilire il regime applicabile. Default: date.today().
        """
        if data_riferimento is None:
            data_riferimento = date.today()
        limite_disc = date(*config.DATA_LIMITE_ANZIANITA)
        start_anz = date(*config.DATA_PARTENZA_ANZIANITA) if d_ass <= limite_disc else d_ass
        anni_anzianita = (data_riferimento - start_anz).days / 365.25

        bonus_anzianita = 0.0
        if anni_anzianita > config.SOGLIA_ANZIANITA_18:
            bonus_anzianita = config.BONUS_ANZIANITA_18
        elif anni_anzianita > config.SOGLIA_ANZIANITA_10:
            bonus_anzianita = config.BONUS_ANZIANITA_10

        spettanza_ferie = config.SPETTANZA_BASE_FERIE
        spettanza_par = config.SPETTANZA_BASE_PAR

        if data_riferimento >= date(*config.DATA_ENTRATA_VIGORE_PAR_ANZIANITA):
            spettanza_par += bonus_anzianita
        else:
            spettanza_ferie += bonus_anzianita

        if includi_patrono:
            spettanza_ferie += config.BONUS_PATRONO

        return spettanza_ferie, spettanza_par

    @staticmethod
    def fifo_avanzato(diritto: float, res_ap: float, maturato: float,
                      goduto_normale: float, goduto_cal: float) -> Dict[str, float]:
        """
        Esegue lo scarico delle ore privilegiando il Residuo AP prima del Maturato corrente.

        Nota importante:
        - res_ap è il Residuo AP all'1/1 dell'anno corrente (già al netto degli anni precedenti).
        - le assenze a calendario (goduto_cal) scalano sempre il maturato corrente.
        """
        maturato_netto = maturato - goduto_cal

        # Se il residuo AP è negativo,
        # non deve generare un consumo AP negativo sulle assenze dell'anno corrente.
        consumo_ap = min(goduto_normale, max(res_ap, 0.0))
        res_ap_netto = res_ap - consumo_ap
        consumo_mat = goduto_normale - consumo_ap
        maturato_netto -= consumo_mat

        saldo = res_ap_netto + maturato_netto

        goduto_totale = goduto_normale + goduto_cal
        presunto_fine_anno = res_ap + diritto - goduto_totale
        ap_scalato_totale = consumo_ap
        ac_usato = goduto_cal + consumo_mat
        ac_restante = maturato - ac_usato

        return {
            "diritto": diritto,
            "res_ap_iniziale": res_ap,
            "ap_scalato_anno_corrente": consumo_ap,
            "ap_scalato_totale": ap_scalato_totale,
            "res_ap": res_ap,
            "maturato": maturato,
            "goduto_normale": goduto_normale,
            "goduto_cal": goduto_cal,
            "goduto_tot": goduto_totale,
            "ac_usato": ac_usato,
            "ac_restante": ac_restante,
            "maturato_netto": maturato_netto,
            "res_ap_netto": res_ap_netto,
            "saldo": saldo,
            "presunto_fine_anno": presunto_fine_anno,
        }
