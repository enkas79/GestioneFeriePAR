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


class UpdateManager:
    """Gestisce il controllo degli aggiornamenti interrogando le API di GitHub Releases."""

    @staticmethod
    def check_for_updates() -> Tuple[bool, str, str]:
        """
        Verifica la presenza di una nuova release su GitHub confrontando i Tag.

        Returns:
            Tuple[bool, str, str]: (Aggiornamento disponibile, Nuova versione, URL della release)
        """
        try:
            config.logger.info(f"Controllo aggiornamenti da {config.GITHUB_API_URL}")
            # Creiamo la richiesta aggiungendo uno User-Agent (richiesto dalle API GitHub)
            req = urllib.request.Request(config.GITHUB_API_URL, headers={'User-Agent': 'GestioneFeriePAR'})

            with urllib.request.urlopen(req, timeout=3) as response:
                if response.status == 200:
                    data = json.loads(response.read().decode('utf-8'))
                    latest_version = data.get("tag_name", "").strip()

                    if not latest_version:
                        config.logger.warning("Nessun tag di versione trovato nella risposta GitHub.")
                        return False, config.APP_VERSION, ""

                    # Funzione interna per estrarre i numeri e normalizzarli a 3 componenti
                    # (es. "v1.0" -> (1, 0, 0), "v2.4.0" -> (2, 4, 0)) per confronti corretti.
                    def parse_version(v: str) -> Tuple[int, int, int]:
                        numeri = re.findall(r'\d+', v)
                        componenti = (list(map(int, numeri)) + [0, 0, 0])[:3]
                        return (componenti[0], componenti[1], componenti[2])

                    v_latest = parse_version(latest_version)
                    v_current = parse_version(config.APP_VERSION)

                    # Se la versione su GitHub è maggiore di quella locale
                    if v_latest > v_current:
                        html_url = data.get("html_url", config.GITHUB_RELEASES_URL)
                        config.logger.info(f"Aggiornamento disponibile: {latest_version}")
                        return True, latest_version, html_url
                    else:
                        config.logger.info("Nessun aggiornamento disponibile.")

        except urllib.error.URLError as e:
            config.logger.warning(f"Errore di rete durante il controllo aggiornamenti: {e}")
        except Exception as e:
            config.logger.error(f"Errore controllo aggiornamenti: {e}", exc_info=True)

        return False, config.APP_VERSION, ""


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
                linea_pulita = re.sub(r'\b\d+\s*(gg|giorni)\b', '', linea_lower)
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

            pattern_numerico = r"\b(\d{1,2})[/\.-](\d{1,2})(?:[/\.-](\d{2,4}))?\b"
            for d_str, m_str, y_str in re.findall(pattern_numerico, linea_lower):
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
        self.storico_assenze: List[Dict[str, Any]] = []
        self.password = password
        self.encryption_manager = EncryptionManager(password) if HAS_CRYPTOGRAPHY and password else None
        self.reset()

    def reset(self) -> None:
        """Resetta in memoria tutti i parametri ai valori di default."""
        self.nominativo = ""
        self.matricola = ""
        self.data_assunzione = QDate.currentDate().addYears(-5).toString(config.DATE_FORMAT_INTERNAL)
        self.res_ap_ferie = 0.0
        self.res_ap_par = 0.0
        self.includi_patrono = True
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
            "includi_patrono": self.includi_patrono,
            "storico_assenze": storico_serial,
            "testo_mail_calendario": self.calendario.testo_mail
        }

    def _applica_payload(self, raw: Dict[str, Any]) -> None:
        """Sostituisce completamente i dati in memoria con quelli letti da un payload JSON."""
        self.reset()
        self.nominativo = raw.get("nominativo", "")
        self.matricola = raw.get("matricola", "")
        self.data_assunzione = raw.get("data_assunzione", self.data_assunzione)
        self.res_ap_ferie = float(raw.get("res_ap_ferie_start", 0.0))
        self.res_ap_par = float(raw.get("res_ap_par_start", 0.0))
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
            return True, ""
        except (OSError, json.JSONDecodeError, ValueError, KeyError) as e:
            return False, str(e)

    def salva(
        self, nominativo: str, matricola: str, data_assunzione_str: str, includi_patrono: bool
    ) -> Tuple[bool, str]:
        """Salva i dati correnti sul database predefinito effettuando un backup preventivo."""
        self.nominativo = nominativo
        self.matricola = matricola
        self.data_assunzione = data_assunzione_str
        self.includi_patrono = includi_patrono

        try:
            self._salva_payload_su_file(config.FILE_DATI, self._crea_payload(), crea_backup=True)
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
            return True
        except OSError as e:
            config.logger.error(f"Errore eliminazione file: {e}")
            return False

    def calcola_saldi(
        self,
        data_assunzione: date,
        includi_patrono: bool,
        oggi: date = None,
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

        god_f_cal, god_p_cal = 0.0, 0.0
        god_f_totale, god_p_totale = 0.0, 0.0
        god_f_anno_precedente, god_p_anno_precedente = 0.0, 0.0
        god_f_programmato_personale, god_p_programmato_personale = 0.0, 0.0
        futuri_f_ore, futuri_p_ore = 0.0, 0.0
        anno_precedente = oggi.year - 1
        data_rif_tuple = (oggi.year, oggi.month, oggi.day)

        # Unisce storico reale e calendario collettivo
        assenze = self.assenze_effettive_e_programmate()

        for x in assenze:
            anno_assenza = x["data"].year()

            # Le assenze dell'anno precedente scaricano il Residuo AP inserito/importato
            if anno_assenza == anno_precedente:
                if x["tipo"] == config.TIPO_FERIE:
                    god_f_anno_precedente += x["ore"]
                elif x["tipo"] == config.TIPO_PAR:
                    god_p_anno_precedente += x["ore"]
                continue

            # Il calcolo del maturato/usato dell'anno corrente resta limitato all'anno corrente
            if anno_assenza != oggi.year:
                continue

            data_item_tuple = (x["data"].year(), x["data"].month(), x["data"].day())
            if data_item_tuple > data_rif_tuple:
                if x["tipo"] == config.TIPO_FERIE:
                    futuri_f_ore += x["ore"]
                elif x["tipo"] == config.TIPO_PAR:
                    futuri_p_ore += x["ore"]
                continue

            is_cal = self.calendario.is_collettivo(x["data"]) or x.get("origine") == "Calendario"

            if x["tipo"] == config.TIPO_FERIE:
                god_f_totale += x["ore"]
                if is_cal:
                    god_f_cal += x["ore"]
            elif x["tipo"] == config.TIPO_PAR:
                god_p_totale += x["ore"]
                if is_cal:
                    god_p_cal += x["ore"]

        mat_f = (sp_ferie / 12.0) * mesi
        mat_p = (sp_par / 12.0) * mesi

        god_f_normale = max(0.0, god_f_totale - god_f_cal)
        god_p_normale = max(0.0, god_p_totale - god_p_cal)

        res_ap_ferie_corretto = self.res_ap_ferie - god_f_anno_precedente
        res_ap_par_corretto = self.res_ap_par - god_p_anno_precedente

        risultato_ferie = calc.fifo_avanzato(
            sp_ferie, res_ap_ferie_corretto, mat_f, god_f_normale, god_f_cal,
            ap_scalato_anno_precedente=god_f_anno_precedente,
            res_ap_iniziale=self.res_ap_ferie,
            goduto_programmato_personale=god_f_programmato_personale
        )
        risultato_par = calc.fifo_avanzato(
            sp_par, res_ap_par_corretto, mat_p, god_p_normale, god_p_cal,
            ap_scalato_anno_precedente=god_p_anno_precedente,
            res_ap_iniziale=self.res_ap_par,
            goduto_programmato_personale=god_p_programmato_personale
        )

        self._applica_futuri_cascata(risultato_ferie, futuri_f_ore, includi_futuri)
        self._applica_futuri_cascata(risultato_par, futuri_p_ore, includi_futuri)

        return {
            "ferie": risultato_ferie,
            "par": risultato_par
        }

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

        pat_f = r"FERIE(?:.|\n){0,60}Res\.?AP\s*(-?[\d\.,]+)"
        pat_p = r"P\.?A\.?R\.?(?:.|\n){0,60}Res\.?AP\s*(-?[\d\.,]+)"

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
    def calcola_mesi_maturati(data_assunzione: date, data_calcolo: date) -> int:
        """Calcola quanti mesi ha maturato il dipendente nell'anno corrente."""
        if data_assunzione > data_calcolo:
            return 0
        mesi_chiusi = data_calcolo.month - 1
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

        Fino al 31/12/2026 le ore aggiuntive per anzianità (+8h oltre 10 anni, +40h
        oltre 18 anni) spettano nelle Ferie. Dal 01/01/2027 confluiscono nei PAR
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
                      goduto_normale: float, goduto_cal: float,
                      ap_scalato_anno_precedente: float = 0.0,
                      res_ap_iniziale: Optional[float] = None,
                      goduto_programmato_personale: float = 0.0) -> Dict[str, float]:
        """
        Esegue lo scarico delle ore privilegiando il Residuo AP prima del Maturato corrente.

        Nota importante:
        - res_ap è il Residuo AP effettivo da usare nel calcolo, già corretto con eventuali
          assenze dell'anno precedente presenti in calendario/storico.
        - res_ap_iniziale è il valore inserito/importato, usato solo per visualizzazione.
        - goduto_programmato_personale è la quota di FERIE/PAR future inserite manualmente:
          viene riservata/scalata dal Residuo AP prima di intaccare il maturato corrente.
        """
        if res_ap_iniziale is None:
            res_ap_iniziale = res_ap

        # Valori difensivi: la quota programmata personale è un sottoinsieme del goduto normale.
        goduto_programmato_personale = max(0.0, min(goduto_programmato_personale, goduto_normale))
        goduto_normale_non_programmato = max(0.0, goduto_normale - goduto_programmato_personale)

        maturato_netto = maturato - goduto_cal

        # Se il residuo AP è già negativo dopo lo scarico dell'anno precedente,
        # non deve generare un consumo AP negativo sulle assenze dell'anno corrente.
        res_ap_consumabile = max(res_ap, 0.0)

        # Le assenze personali future devono consumare/prenotare prima il Residuo AP.
        consumo_ap_programmato = min(goduto_programmato_personale, res_ap_consumabile)
        res_ap_dopo_programmate = res_ap - consumo_ap_programmato

        res_ap_consumabile = max(res_ap_dopo_programmate, 0.0)
        consumo_ap_normale = min(goduto_normale_non_programmato, res_ap_consumabile)
        res_ap_netto = res_ap_dopo_programmate - consumo_ap_normale

        consumo_mat_programmato = goduto_programmato_personale - consumo_ap_programmato
        consumo_mat_normale = goduto_normale_non_programmato - consumo_ap_normale
        maturato_netto -= (consumo_mat_programmato + consumo_mat_normale)

        saldo = res_ap_netto + maturato_netto

        goduto_totale = goduto_normale + goduto_cal
        presunto_fine_anno = res_ap + diritto - goduto_totale
        ap_scalato_anno_corrente = consumo_ap_programmato + consumo_ap_normale
        ap_scalato_totale = ap_scalato_anno_precedente + ap_scalato_anno_corrente
        ac_usato = goduto_cal + consumo_mat_programmato + consumo_mat_normale
        ac_restante = maturato - ac_usato

        return {
            "diritto": diritto,
            "res_ap_iniziale": res_ap_iniziale,
            "ap_scalato_anno_precedente": ap_scalato_anno_precedente,
            "ap_scalato_programmate_personali": consumo_ap_programmato,
            "ap_scalato_anno_corrente": ap_scalato_anno_corrente,
            "ap_scalato_totale": ap_scalato_totale,
            "res_ap": res_ap,
            "maturato": maturato,
            "goduto_normale": goduto_normale,
            "goduto_programmato_personale": goduto_programmato_personale,
            "goduto_cal": goduto_cal,
            "goduto_tot": goduto_totale,
            "ac_usato": ac_usato,
            "ac_restante": ac_restante,
            "maturato_netto": maturato_netto,
            "res_ap_netto": res_ap_netto,
            "saldo": saldo,
            "presunto_fine_anno": presunto_fine_anno,
        }

