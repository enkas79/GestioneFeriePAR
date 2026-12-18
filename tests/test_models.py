"""
Test per le classi in models.py.
"""

import pytest
from datetime import date
from PyQt6.QtCore import QDate

import config
from models import (
    CalcolatoreLogica,
    CalendarManager,
    DataManager,
    EncryptionManager,
    BustaPageParser,
    HAS_CRYPTOGRAPHY,
)


class TestCalcolatoreLogica:
    """Test per CalcolatoreLogica."""

    def test_calcola_mesi_maturati_anno_corrente(self, sample_assunzione):
        """Test calcolo mesi maturati nell'anno corrente."""
        oggi = date(2023, 6, 15)
        mesi = CalcolatoreLogica.calcola_mesi_maturati(sample_assunzione, oggi)
        # Assunzione: 1 gennaio 2018 -> a giugno 2023: 5 mesi chiusi (gen-mag)
        assert mesi == 5

    def test_calcola_mesi_maturati_anno_assunzione(self):
        """Test calcolo mesi maturati nell'anno di assunzione."""
        assunzione = date(2023, 3, 15)
        oggi = date(2023, 6, 15)
        mesi = CalcolatoreLogica.calcola_mesi_maturati(assunzione, oggi)
        # Logica: mesi_chiusi = 5 (gen-mag), mesi_lavorati = 5 - 3 + 1 = 3
        # Poiché assunzione.day == 15 (non > 15), non viene sottratto 1
        assert mesi == 3

    def test_calcola_spettanze_senza_patrono(self, sample_assunzione):
        """Test calcolo spettanze senza S. Patrono (fino al 31/12/2026)."""
        sp_ferie, sp_par = CalcolatoreLogica.calcola_spettanze(
            sample_assunzione, False, data_riferimento=date(2026, 12, 31)
        )
        # Dipendente assunto nel 2018: 160h ferie + 104h PAR (nessun bonus anzianità)
        assert sp_ferie == 160.0
        assert sp_par == 104.0

    def test_calcola_spettanze_con_patrono(self, sample_assunzione):
        """Test calcolo spettanze con S. Patrono (fino al 31/12/2026)."""
        sp_ferie, sp_par = CalcolatoreLogica.calcola_spettanze(
            sample_assunzione, True, data_riferimento=date(2026, 12, 31)
        )
        # Dipendente assunto nel 2018: 160h ferie + 8h patrono + 104h PAR
        assert sp_ferie == 168.0
        assert sp_par == 104.0

    def test_calcola_spettanze_anzianita_10_anni(self):
        """Test calcolo spettanze con anzianità >10 anni fino al 31/12/2026."""
        assunzione = date(2010, 1, 1)
        sp_ferie, sp_par = CalcolatoreLogica.calcola_spettanze(
            assunzione, False, data_riferimento=date(2026, 12, 31)
        )
        # +8h nelle Ferie per anzianità >10 anni
        assert sp_ferie == 168.0
        assert sp_par == 104.0

    def test_calcola_spettanze_anzianita_18_anni(self):
        """Test calcolo spettanze con anzianità >18 anni fino al 31/12/2026."""
        assunzione = date(2000, 1, 1)
        sp_ferie, sp_par = CalcolatoreLogica.calcola_spettanze(
            assunzione, False, data_riferimento=date(2026, 12, 31)
        )
        # +40h nelle Ferie per anzianità >18 anni
        assert sp_ferie == 200.0
        assert sp_par == 104.0

    def test_fifo_avanzato_base(self):
        """Test FIFO avanzato con valori base."""
        risultato = CalcolatoreLogica.fifo_avanzato(
            diritto=160.0,
            res_ap=40.0,
            maturato=80.0,
            goduto_normale=30.0,
            goduto_cal=0.0,
        )
        # Residuo AP: 40 - 30 = 10
        # Maturato netto: 80 - 0 = 80
        # Saldo: 10 + 80 = 90
        assert risultato["res_ap_netto"] == 10.0
        assert risultato["ac_usato"] == 0.0
        assert risultato["ac_restante"] == 80.0
        assert risultato["maturato_netto"] == 80.0
        assert risultato["saldo"] == 90.0

    def test_fifo_avanzato_con_goduto_cal(self):
        """Test FIFO avanzato con goduto da calendario."""
        risultato = CalcolatoreLogica.fifo_avanzato(
            diritto=160.0,
            res_ap=40.0,
            maturato=80.0,
            goduto_normale=20.0,
            goduto_cal=10.0,
        )
        # Residuo AP: 40 - 20 = 20
        # AC usato = goduto_tot (30) - ap_scalato_anno_corrente (20) = 10
        # AC restante = 80 - 10 = 70
        # Saldo: 20 + 70 = 90
        assert risultato["res_ap_netto"] == 20.0
        assert risultato["ac_usato"] == 10.0
        assert risultato["ac_restante"] == 70.0
        assert risultato["maturato_netto"] == 70.0
        assert risultato["saldo"] == 90.0

    def test_fifo_avanzato_sforo_oltre_ap(self):
        """Test FIFO avanzato quando il goduto supera il residuo AP."""
        risultato = CalcolatoreLogica.fifo_avanzato(
            diritto=160.0,
            res_ap=16.0,
            maturato=80.0,
            goduto_normale=24.0,
            goduto_cal=8.0,
        )
        # AP Usato = 16, AP Restante = 0
        # AC Usato = 32 - 16 = 16 (8 normale eccedente + 8 cal)
        # AC Restante = 80 - 16 = 64
        # Disponibili oggi = 0 + 64 = 64
        # Presunto fine anno = 0 + 160 - 16 = 144
        assert risultato["ap_scalato_totale"] == 16.0
        assert risultato["res_ap_netto"] == 0.0
        assert risultato["ac_usato"] == 16.0
        assert risultato["ac_restante"] == 64.0
        assert risultato["saldo"] == 64.0
        assert risultato["presunto_fine_anno"] == 144.0


class TestCalendarManager:
    """Test per CalendarManager."""

    def test_aggiorna_da_testo_data_singola(self):
        """Test parsing di una singola data."""
        cm = CalendarManager()
        testo = "Chiusura il 24 aprile 2023 per ponte"
        date_trovate = cm.aggiorna_da_testo(testo)
        assert date_trovate >= 1
        # Verifica che la data sia stata aggiunta (usando stringa ISO)
        assert "2023-04-24" in cm.date_collettive

    def test_aggiorna_da_testo_range_date(self):
        """Test parsing di un range di date."""
        cm = CalendarManager()
        testo = "Chiusura dal 1 al 5 agosto 2023"
        date_trovate = cm.aggiorna_da_testo(testo)
        # Verifica che siano state aggiunte almeno alcune date
        assert date_trovate >= 1

    def test_aggiorna_da_testo_tipo_ferie(self):
        """Test parsing con tipo FERIE."""
        cm = CalendarManager()
        testo = "Ferie collettive dal 1 al 3 agosto 2023"
        cm.aggiorna_da_testo(testo)
        for d in cm.date_collettive:
            assert cm.tipi_collettivi.get(d, config.TIPO_FERIE) == config.TIPO_FERIE

    def test_aggiorna_da_testo_tipo_par(self):
        """Test parsing con tipo PAR."""
        cm = CalendarManager()
        testo = "PAR collettivi il 24 dicembre 2023"
        cm.aggiorna_da_testo(testo)
        for d in cm.date_collettive:
            assert cm.tipi_collettivi.get(d, config.TIPO_PAR) == config.TIPO_PAR

    def test_is_collettivo(self):
        """Test verifica se una data è collettiva."""
        cm = CalendarManager()
        cm.aggiorna_da_testo("Chiusura il 24 aprile 2023")
        assert cm.is_collettivo(QDate(2023, 4, 24)) is True
        assert cm.is_collettivo(QDate(2023, 4, 26)) is False


@pytest.mark.skipif(not HAS_CRYPTOGRAPHY, reason="cryptography non installato")
class TestEncryptionManager:
    """Test per EncryptionManager."""

    def test_encrypt_decrypt(self):
        """Test crittografia e decrittografia."""
        password = "test_password_123"
        em = EncryptionManager(password)

        data = '{"test": "data", "value": 42}'
        encrypted = em.encrypt(data)
        decrypted = em.decrypt(encrypted)

        assert decrypted == data

    def test_encrypt_decrypt_different_password(self):
        """Test che password diverse non decifrano lo stesso dato."""
        em1 = EncryptionManager("password1")
        em2 = EncryptionManager("password2")

        data = '{"test": "data"}'
        encrypted = em1.encrypt(data)

        with pytest.raises(Exception):
            em2.decrypt(encrypted)

    def test_is_encrypted(self):
        """Test verifica se un file è cifrato."""
        import tempfile
        import os

        password = "test_password"
        em = EncryptionManager(password)

        # Crea un file cifrato temporaneo
        with tempfile.NamedTemporaryFile(mode='wb', delete=False) as f:
            encrypted_data = em.encrypt('{"test": "data"}')
            f.write(encrypted_data)
            temp_path = f.name

        try:
            assert EncryptionManager.is_encrypted(temp_path) is True
        finally:
            os.unlink(temp_path)

    def test_is_not_encrypted(self):
        """Test verifica se un file JSON non è cifrato."""
        import tempfile
        import os

        # Crea un file JSON temporaneo
        with tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.json') as f:
            f.write('{"test": "data"}')
            temp_path = f.name

        try:
            assert EncryptionManager.is_encrypted(temp_path) is False
        finally:
            os.unlink(temp_path)


class TestDataManager:
    """Test per DataManager."""

    def test_init(self):
        """Test inizializzazione DataManager."""
        dm = DataManager()
        assert dm.nominativo == ""
        assert dm.matricola == ""
        assert dm.res_ap_ferie == 0.0
        assert dm.res_ap_par == 0.0
        assert dm.includi_patrono is True
        assert len(dm.storico_assenze) == 0

    def test_reset(self):
        """Test reset DataManager."""
        dm = DataManager()
        dm.nominativo = "Mario Rossi"
        dm.res_ap_ferie = 40.0
        dm.storico_assenze.append({"data": QDate(2023, 1, 1), "tipo": "FERIE", "ore": 8.0})

        dm.reset()

        assert dm.nominativo == ""
        assert dm.res_ap_ferie == 0.0
        assert len(dm.storico_assenze) == 0

    def test_crea_payload(self):
        """Test creazione payload JSON."""
        dm = DataManager()
        dm.nominativo = "Mario Rossi"
        dm.matricola = "12345"
        dm.res_ap_ferie = 40.0
        dm.res_ap_par = 20.0

        payload = dm._crea_payload()

        assert payload["nominativo"] == "Mario Rossi"
        assert payload["matricola"] == "12345"
        assert payload["res_ap_ferie_start"] == 40.0
        assert payload["res_ap_par_start"] == 20.0

    def test_applica_payload(self):
        """Test applicazione payload JSON."""
        dm = DataManager()
        payload = {
            "nominativo": "Mario Rossi",
            "matricola": "12345",
            "res_ap_ferie_start": 40.0,
            "res_ap_par_start": 20.0,
            "includi_patrono": False,
            "storico_assenze": [],
            "testo_mail_calendario": "",
        }

        dm._applica_payload(payload)

        assert dm.nominativo == "Mario Rossi"
        assert dm.matricola == "12345"
        assert dm.res_ap_ferie == 40.0
        assert dm.res_ap_par == 20.0
        assert dm.includi_patrono is False

    def test_calcola_saldi(self, sample_assunzione):
        """Test calcolo saldi con DataManager."""
        dm = DataManager()
        dm.res_ap_ferie = 40.0
        dm.res_ap_par = 20.0

        oggi = date(2023, 6, 15)
        risultati = dm.calcola_saldi(sample_assunzione, True, oggi=oggi)

        assert "ferie" in risultati
        assert "par" in risultati
        assert "saldo" in risultati["ferie"]
        assert "saldo" in risultati["par"]


class TestBustaPageParser:
    """Test per BustaPageParser."""

    def test_parse_testo_vuoto(self):
        """Test parsing di testo vuoto."""
        parser = BustaPageParser()
        risultato = parser.parse("")

        assert risultato["ferie"] is None
        assert risultato["par"] is None
        assert risultato["mese"] is None
        assert risultato["anno"] is None

    def test_parse_res_ap_ferie(self):
        """Test parsing Residuo AP Ferie."""
        parser = BustaPageParser()
        testo = "FERIE Res.AP 40,00"
        risultato = parser.parse(testo)

        assert risultato["ferie"] is not None
        assert risultato["ferie"]["res_ap"] == 40.0

    def test_parse_res_ap_par(self):
        """Test parsing Residuo AP PAR."""
        parser = BustaPageParser()
        testo = "P.A.R. Res.AP 20,00"
        risultato = parser.parse(testo)

        assert risultato["par"] is not None
        assert risultato["par"]["res_ap"] == 20.0

    def test_parse_res_ap_ferie_e_par_vicini(self):
        """Con Ferie e PAR a breve distanza ognuno prende il proprio Res.AP, non quello dell'altro."""
        parser = BustaPageParser()
        risultato = parser.parse("FERIE Res.AP 40,00\nP.A.R. Res.AP 20,00")
        assert risultato["ferie"]["res_ap"] == 40.0
        assert risultato["par"]["res_ap"] == 20.0

    def test_parse_mese_anno(self):
        """Test parsing mese e anno."""
        parser = BustaPageParser()
        testo = "MAGGIO 2023"
        risultato = parser.parse(testo)

        assert risultato["mese"] == 5
        assert risultato["anno"] == 2023
        assert risultato["mese_str"] == "Maggio"

    def test_parse_giornate(self):
        """Test parsing giornate."""
        parser = BustaPageParser()
        # Simula un testo di busta paga con mese/anno
        # Testo sintetico nel formato atteso da pat_g (non e' un cedolino reale)
        testo = "MAGGIO 2023\n10F 132 8,00\n15P 134 4,00"
        risultato = parser.parse(testo)

        assert risultato["mese"] == 5
        assert risultato["anno"] == 2023
        assert [(g["data"], g["tipo"], g["ore"]) for g in risultato["giornate"]] == [
            (QDate(2023, 5, 10), config.TIPO_FERIE, 8.0),
            (QDate(2023, 5, 15), config.TIPO_PAR, 4.0),
        ]


class TestUpdateManagerParseVersion:
    """Test per il confronto versioni normalizzato di UpdateManager."""

    def _run_check(self, tag_name, body=""):
        import json as _json
        from unittest.mock import patch, MagicMock
        from models import UpdateManager
        payload = _json.dumps({"tag_name": tag_name, "html_url": "http://x", "body": body}).encode()
        resp = MagicMock()
        resp.status = 200
        resp.read.return_value = payload
        resp.__enter__.return_value = resp
        resp.__exit__.return_value = False
        with patch("urllib.request.urlopen", return_value=resp):
            return UpdateManager.check_for_updates()

    def test_versione_uguale_non_aggiorna(self):
        # Versione remota uguale a quella corrente (letta da version.txt)
        assert self._run_check(f"v{config.APP_VERSION}").disponibile is False

    def test_versione_maggiore_aggiorna(self):
        # Patch superiore a quella corrente
        parti = [int(x) for x in config.APP_VERSION.split(".")]
        tag = f"v{parti[0]}.{parti[1]}.{parti[2] + 1}"
        esito = self._run_check(tag)
        assert esito.disponibile is True
        assert esito.versione == tag

    def test_versione_minore_piu_corta_non_falsa_positiva(self):
        # "vX.Y" con minor superiore deve essere > "X.Y.Z" (normalizzazione a 3 componenti)
        parti = [int(x) for x in config.APP_VERSION.split(".")]
        tag = f"v{parti[0]}.{parti[1] + 1}"
        assert self._run_check(tag).disponibile is True

    def test_changelog_dal_body_della_release(self):
        parti = [int(x) for x in config.APP_VERSION.split(".")]
        tag = f"v{parti[0] + 1}.0.0"
        esito = self._run_check(tag, body="  - corretto bug X  ")
        assert esito.changelog == "- corretto bug X"

    def test_errore_di_rete_riportato(self):
        import urllib.error
        from unittest.mock import patch
        from models import UpdateManager
        with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("offline")):
            esito = UpdateManager.check_for_updates()
        assert esito.disponibile is False
        assert "offline" in esito.errore


class TestCalcolatoreLogicaDataRiferimento:
    """Test deterministici per calcola_spettanze con data_riferimento (pre e post 01/01/2027)."""

    def test_spettanze_con_data_riferimento_fissa(self):
        from datetime import date as _date
        sp_f, sp_p = CalcolatoreLogica.calcola_spettanze(
            _date(2018, 1, 1), True, data_riferimento=_date(2023, 6, 15)
        )
        assert sp_f == 168.0
        assert sp_p == 104.0

    def test_spettanze_18_anni_con_data_riferimento(self):
        from datetime import date as _date
        # Anzianita' misurata dal 1/1/2008: al 2030 sono 22 anni -> dal 2027 i +40h sono nei PAR
        sp_f, sp_p = CalcolatoreLogica.calcola_spettanze(
            _date(2000, 1, 1), False, data_riferimento=_date(2030, 1, 1)
        )
        assert sp_f == 160.0
        assert sp_p == 144.0

    def test_spettanze_2027_meno_10_anni(self):
        from datetime import date as _date
        # Assunto nel 2020 -> al 01/01/2027 ha ~7 anni (<10)
        sp_f, sp_p = CalcolatoreLogica.calcola_spettanze(
            _date(2020, 1, 1), False, data_riferimento=_date(2027, 1, 1)
        )
        assert sp_f == 160.0
        assert sp_p == 104.0

    def test_spettanze_2027_tra_10_e_18_anni_con_patrono(self):
        from datetime import date as _date
        # Assunto nel 2014 -> al 01/01/2027 ha ~13 anni (>10 e <=18)
        # Il S. Patrono (+8h) resta nelle Ferie; i +8h di anzianità confluiscono nei PAR
        sp_f, sp_p = CalcolatoreLogica.calcola_spettanze(
            _date(2014, 1, 1), True, data_riferimento=_date(2027, 1, 1)
        )
        assert sp_f == 168.0
        assert sp_p == 112.0

    def test_spettanze_2027_oltre_18_anni_con_patrono(self):
        from datetime import date as _date
        # In forza al 31/12/2007: anzianità dal 01/01/2008 -> al 01/01/2027 è >18 anni
        sp_f, sp_p = CalcolatoreLogica.calcola_spettanze(
            _date(2005, 6, 1), True, data_riferimento=_date(2027, 1, 1)
        )
        assert sp_f == 168.0
        assert sp_p == 144.0

    def test_spettanze_2027_soglia_esatta_10_anni(self):
        from datetime import date as _date
        # Esattamente 10 anni (<= 10) resta nella fascia 104h; superati i 10 anni passa a 112h
        sp_f_eq, sp_p_eq = CalcolatoreLogica.calcola_spettanze(
            _date(2017, 1, 1), False, data_riferimento=_date(2027, 1, 1)
        )
        assert sp_f_eq == 160.0
        assert sp_p_eq == 104.0

        sp_f_gt, sp_p_gt = CalcolatoreLogica.calcola_spettanze(
            _date(2017, 1, 1), False, data_riferimento=_date(2027, 1, 10)
        )
        assert sp_f_gt == 160.0
        assert sp_p_gt == 112.0

    def test_calcola_saldi_2027_mantiene_residui_ap_2026(self):
        from datetime import date as _date
        dm = DataManager()
        dm.res_ap_ferie = 48.0
        dm.res_ap_par = 16.0

        # Dipendente assunto prima del 2008 con calcolo al 01/06/2027 (5 mesi chiusi)
        risultati = dm.calcola_saldi(_date(2005, 1, 1), False, oggi=_date(2027, 6, 1))

        assert risultati["ferie"]["diritto"] == 160.0
        assert risultati["par"]["diritto"] == 144.0
        # I residui AP maturati entro il 31/12/2026 restano nei rispettivi contatori
        assert risultati["ferie"]["res_ap_iniziale"] == 48.0
        assert risultati["ferie"]["res_ap_netto"] == 48.0
        assert risultati["par"]["res_ap_iniziale"] == 16.0
        assert risultati["par"]["res_ap_netto"] == 16.0
        # Maturato su 5 mesi chiusi: 160/12*5 e 144/12*5 = 60.0
        assert risultati["par"]["maturato"] == 60.0


class TestDataManagerExport:
    """Test per esporta_csv e salvataggio atomico."""

    def test_esporta_csv_formato_italiano(self, tmp_path):
        dm = DataManager()
        dm.nominativo = "Mario Rossi"
        dm.storico_assenze.append({"data": QDate(2023, 1, 10), "tipo": "FERIE", "ore": 3.5})
        path = str(tmp_path / "out.csv")
        assert dm.esporta_csv(path) is True
        contenuto = open(path, encoding='utf-8').read()
        assert contenuto.splitlines()[0] == "Data;Tipo;Ore;Info"
        assert "3,50" in contenuto

    def test_salva_su_file_atomico(self, tmp_path):
        import os
        dm = DataManager()
        path = str(tmp_path / "db.json")
        ok, err = dm.salva_su_file(path)
        assert ok is True, err
        import json
        with open(path, encoding='utf-8') as f:
            payload = json.load(f)
        assert payload["versione_app"] == config.APP_VERSION
        # Nessun file temporaneo residuo dopo scrittura atomica
        residui = [f for f in os.listdir(tmp_path) if f.startswith('.tmp_')]
        assert residui == []

    def test_assenze_effettive_e_programmate_pubblico(self):
        dm = DataManager()
        dm.storico_assenze.append({"data": QDate(2023, 1, 10), "tipo": "FERIE", "ore": 8.0})
        righe = dm.assenze_effettive_e_programmate()
        assert len(righe) == 1
        assert righe[0]["origine"] in ("Storico", "Programmata")


class TestCoerenzaVersione:
    """La versione letta da config deve coincidere con version.txt (unica fonte di verita')."""

    def test_app_version_da_version_txt(self):
        import os
        percorso = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "version.txt")
        with open(percorso, encoding="utf-8") as f:
            versione_txt = f.read().strip()
        assert config.APP_VERSION == versione_txt


class TestFuturiToggle:
    """Test per inclusione/esclusione assenze future (a calendario e non) in cascata AP -> AC."""

    @staticmethod
    def _crea_dm_con_futuri():
        dm = DataManager()
        dm.res_ap_ferie = 16.0
        dm.res_ap_par = 4.0

        # Assenze passate/odierne (<= 2025-07-01)
        dm.storico_assenze.append({"data": QDate(2025, 3, 10), "tipo": config.TIPO_FERIE, "ore": 8.0})
        dm.storico_assenze.append({"data": QDate(2025, 4, 15), "tipo": config.TIPO_PAR, "ore": 4.0})

        # Assenza futura personale (> 2025-07-01)
        dm.storico_assenze.append({"data": QDate(2025, 8, 5), "tipo": config.TIPO_FERIE, "ore": 8.0})
        dm.storico_assenze.append({"data": QDate(2025, 9, 10), "tipo": config.TIPO_PAR, "ore": 4.0})

        # Assenza futura da calendario collettivo (> 2025-07-01)
        dm.calendario.date_collettive.add("2025-08-14")
        dm.calendario.tipi_collettivi["2025-08-14"] = config.TIPO_FERIE
        dm.calendario.date_collettive.add("2025-12-24")
        dm.calendario.tipi_collettivi["2025-12-24"] = config.TIPO_PAR
        return dm

    def test_default_esclude_futuri_calendario_e_non(self):
        dm = self._crea_dm_con_futuri()
        oggi = date(2025, 7, 1)
        assunzione = date(2018, 1, 1)

        ris = dm.calcola_saldi(assunzione, False, oggi=oggi)
        ris_off = dm.calcola_saldi(assunzione, False, oggi=oggi, includi_futuri=False)

        assert ris == ris_off
        # Base Ferie: diritto 160, maturato 80 (6 mesi chiusi), AP iniziale 16, usato AP 8 -> AP restante 8
        assert ris["ferie"]["res_ap_netto"] == 8.0
        assert ris["ferie"]["ac_usato"] == 0.0
        assert ris["ferie"]["ac_restante"] == 80.0
        assert ris["ferie"]["saldo"] == 88.0
        assert ris["ferie"]["futuri_pianificati"] == 16.0
        assert ris["ferie"]["futuri_inclusi"] == 0.0

        # Base PAR: diritto 104, maturato 52, AP iniziale 4, usato AP 4 -> AP restante 0
        assert ris["par"]["res_ap_netto"] == 0.0
        assert ris["par"]["ac_usato"] == 0.0
        assert ris["par"]["ac_restante"] == 52.0
        assert ris["par"]["futuri_pianificati"] == 12.0
        assert ris["par"]["futuri_inclusi"] == 0.0

    def test_includi_futuri_applica_cascata_ap_poi_ac(self):
        dm = self._crea_dm_con_futuri()
        oggi = date(2025, 7, 1)
        assunzione = date(2018, 1, 1)

        ris = dm.calcola_saldi(assunzione, False, oggi=oggi, includi_futuri=True)

        # Ferie: 16h future (8 personali + 8 calendario). Prima azzerano AP restante (8h), poi 8h su AC.
        f = ris["ferie"]
        assert f["futuri_pianificati"] == 16.0
        assert f["futuri_inclusi"] == 16.0
        assert f["ap_scalato_totale"] == 16.0
        assert f["res_ap_netto"] == 0.0
        assert f["ac_usato"] == 8.0
        assert f["ac_restante"] == 72.0
        assert f["saldo"] == 72.0
        assert f["presunto_fine_anno"] == 152.0

        # PAR: 12h future (4 personali + 8 calendario). AP restante era 0, quindi vanno tutte su AC.
        p = ris["par"]
        assert p["futuri_pianificati"] == 12.0
        assert p["futuri_inclusi"] == 12.0
        assert p["res_ap_netto"] == 0.0
        assert p["ac_usato"] == 12.0
        assert p["ac_restante"] == 40.0
        assert p["saldo"] == 40.0
        assert p["presunto_fine_anno"] == 92.0

    def test_regole_2027_invariate_con_toggle_futuri(self):
        dm = DataManager()
        dm.res_ap_ferie = 10.0
        dm.res_ap_par = 16.0
        dm.storico_assenze.append({"data": QDate(2027, 8, 20), "tipo": config.TIPO_PAR, "ore": 8.0})
        oggi = date(2027, 6, 1)
        assunzione = date(2005, 1, 1)

        ris_off = dm.calcola_saldi(assunzione, False, oggi=oggi, includi_futuri=False)
        ris_on = dm.calcola_saldi(assunzione, False, oggi=oggi, includi_futuri=True)

        # Diritto e maturato 2027 restano identici (PAR 144h, maturato 60h su 5 mesi chiusi)
        assert ris_off["ferie"]["diritto"] == 160.0
        assert ris_off["par"]["diritto"] == 144.0
        assert ris_on["ferie"]["diritto"] == 160.0
        assert ris_on["par"]["diritto"] == 144.0
        assert ris_on["par"]["maturato"] == 60.0
        # Le 8h future PAR vengono scalate da AP restante (16 -> 8), AC resta intatto
        assert ris_on["par"]["res_ap_netto"] == 8.0
        assert ris_on["par"]["ac_usato"] == 0.0
        assert ris_on["par"]["ac_restante"] == 60.0

    def test_report_html_rispetta_stato_toggle_futuri(self):
        import report
        dm = self._crea_dm_con_futuri()
        oggi = date(2025, 7, 1)
        assunzione = date(2018, 1, 1)

        ris_off = dm.calcola_saldi(assunzione, False, oggi=oggi, includi_futuri=False)
        html_off = report.build_report_html(
            "2.8.1", "Mario Rossi", "123", "01/01/2018",
            ris_off["ferie"], ris_off["par"], [], includi_futuri=False,
        )
        assert "assenze future a calendario e non escluse dal prospetto" in html_off
        assert "FUTURI INCLUSI (calendario e non):" not in html_off

        ris_on = dm.calcola_saldi(assunzione, False, oggi=oggi, includi_futuri=True)
        html_on = report.build_report_html(
            "2.8.1", "Mario Rossi", "123", "01/01/2018",
            ris_on["ferie"], ris_on["par"], [], includi_futuri=True,
        )
        assert "FUTURI INCLUSI (calendario e non):" in html_on
        assert "Ferie 16 h | PAR 12 h" in html_on


class TestParserCalendarioMail:
    """Il parser del testo mail non deve inventare date da orari, durate o numeri ambigui."""

    def test_orari_e_durate_non_diventano_giorni(self):
        cm = CalendarManager()
        cm.aggiorna_da_testo("Ferie collettive il 10 agosto 2026, ufficio chiuso dalle ore 9 alle 17:30, 2 giorni")
        assert cm.date_collettive == {"2026-08-10"}

    def test_numerico_senza_anno_solo_con_slash(self):
        cm = CalendarManager()
        cm.aggiorna_da_testo("Chiusura 3-4 e 9.30 e 12/10/2026")
        assert cm.date_collettive == {"2026-10-12"}

    def test_numerico_con_anno_accettato(self):
        cm = CalendarManager()
        cm.aggiorna_da_testo("PAR il 14-08-2026")
        assert cm.tipi_collettivi == {"2026-08-14": config.TIPO_PAR}


class TestImportaDatiBusta:
    """Unione dei dati di una busta nello storico e regola sul Residuo AP piu' recente."""

    @staticmethod
    def _busta(anno, mese, ferie, par, giornate=()):
        return {
            "anno": anno, "mese": mese, "mese_str": "x",
            "ferie": {"res_ap": ferie} if ferie is not None else None,
            "par": {"res_ap": par} if par is not None else None,
            "giornate": list(giornate),
        }

    def test_residuo_non_torna_indietro_con_busta_piu_vecchia(self):
        dm = DataManager()
        dm.importa_dati_busta(self._busta(2026, 12, 40.0, 20.0))
        _, avvisi = dm.importa_dati_busta(self._busta(2026, 1, 99.0, 99.0))
        assert (dm.res_ap_ferie, dm.res_ap_par) == (40.0, 20.0)
        assert dm.res_ap_periodo == (2026, 12)
        assert any("piu' recente" in a for a in avvisi)

    def test_busta_piu_recente_aggiorna_il_residuo(self):
        dm = DataManager()
        dm.importa_dati_busta(self._busta(2026, 1, 99.0, 99.0))
        dm.importa_dati_busta(self._busta(2026, 2, 80.0, 50.0))
        assert (dm.res_ap_ferie, dm.res_ap_par) == (80.0, 50.0)

    def test_duplicati_non_aggiunti_e_conteggio(self):
        dm = DataManager()
        g = {"data": QDate(2026, 5, 10), "tipo": config.TIPO_FERIE, "ore": 8.0}
        aggiunte, _ = dm.importa_dati_busta(self._busta(2026, 5, 1.0, 1.0, [g]))
        aggiunte_bis, _ = dm.importa_dati_busta(self._busta(2026, 5, 1.0, 1.0, [dict(g)]))
        assert (aggiunte, aggiunte_bis) == (1, 0)
        assert len(dm.storico_assenze) == 1

    def test_avviso_se_residuo_mancante_o_periodo_ignoto(self):
        dm = DataManager()
        _, avvisi = dm.importa_dati_busta({"ferie": None, "par": None, "mese": None, "anno": None, "giornate": []})
        assert any("Residuo AP non trovato" in a for a in avvisi)
        assert any("mese/anno" in a for a in avvisi)

    def test_periodo_residuo_persistito(self):
        dm = DataManager()
        dm.importa_dati_busta(self._busta(2026, 12, 40.0, 20.0))
        dm2 = DataManager()
        dm2._applica_payload(dm._crea_payload())
        assert dm2.res_ap_periodo == (2026, 12)


class TestSalvataggioSicuro:
    """Il file esistente non va sovrascritto se non e' stato letto, e il backup e' uno per sessione."""

    def _salva(self, dm):
        return dm.salva("Mario", "1", "2018-01-01", True)

    def test_salvataggio_bloccato_non_tocca_il_file(self):
        with open(config.FILE_DATI, "w", encoding="utf-8") as f:
            f.write("contenuto originale")
        dm = DataManager()
        dm.salvataggio_bloccato = "file non letto"
        ok, err = self._salva(dm)
        assert ok is False and err == "file non letto"
        with open(config.FILE_DATI, encoding="utf-8") as f:
            assert f.read() == "contenuto originale"

    def test_carica_da_file_valido_sblocca(self, tmp_path):
        dm = DataManager()
        valido = tmp_path / "ok.json"
        dm.salva_su_file(str(valido))
        dm.salvataggio_bloccato = "x"
        assert dm.carica_da_file(str(valido))[0] is True
        assert dm.salvataggio_bloccato == ""

    def test_backup_solo_al_primo_salvataggio(self):
        import os
        self._salva(DataManager())             # sessione precedente: crea il file dati

        with open(config.FILE_DATI, encoding="utf-8") as f:
            stato_iniziale = f.read()

        dm = DataManager()                     # nuova sessione
        dm.res_ap_ferie = 123.0
        for _ in range(5):
            assert self._salva(dm)[0] is True

        with open(config.FILE_BACKUP, encoding="utf-8") as f:
            assert f.read() == stato_iniziale  # il backup e' lo stato pre-sessione, non l'ultimo salvataggio
        assert not os.path.exists(config.FILE_BACKUP + ".1")

    @pytest.mark.skipif(not HAS_CRYPTOGRAPHY, reason="cryptography non installato")
    def test_imposta_password_cifra_e_rimuove(self):
        dm = DataManager()
        dm.imposta_password("segreta")
        assert self._salva(dm)[0] is True
        assert EncryptionManager.is_encrypted(config.FILE_DATI) is True
        dm.imposta_password("")
        assert self._salva(dm)[0] is True
        assert EncryptionManager.is_encrypted(config.FILE_DATI) is False

    def test_data_assunzione_impostata_solo_da_file_o_utente(self):
        dm = DataManager()
        assert dm.data_assunzione_impostata is False
        dm._applica_payload({"data_assunzione": "2018-01-01"})
        assert dm.data_assunzione_impostata is True
        dm.reset()
        assert dm.data_assunzione_impostata is False


class TestBonusAnzianitaCambioRegime:
    """Il bonus anzianita' e' nelle FERIE fino al 31/12/2026 e nei PAR dal 01/01/2027."""

    def test_confine_31_12_2026_e_01_01_2027(self):
        ass = date(2010, 1, 1)  # oltre 10 anni in entrambe le date, sotto i 18
        ferie_2026, par_2026 = CalcolatoreLogica.calcola_spettanze(ass, False, data_riferimento=date(2026, 12, 31))
        ferie_2027, par_2027 = CalcolatoreLogica.calcola_spettanze(ass, False, data_riferimento=date(2027, 1, 1))
        assert (ferie_2026, par_2026) == (160.0 + config.BONUS_ANZIANITA_10, 104.0)
        assert (ferie_2027, par_2027) == (160.0, 104.0 + config.BONUS_ANZIANITA_10)

    def test_confine_oltre_18_anni(self):
        ass = date(2000, 1, 1)
        assert CalcolatoreLogica.calcola_spettanze(ass, False, data_riferimento=date(2026, 12, 31)) == (200.0, 104.0)
        assert CalcolatoreLogica.calcola_spettanze(ass, False, data_riferimento=date(2027, 1, 1)) == (160.0, 144.0)


class TestResiduoApAllUnoGennaio:
    """Il Residuo AP vale all'1/1 dell'anno corrente: le assenze degli anni precedenti non lo scalano di nuovo."""

    def test_assenze_anno_precedente_non_scalano_il_residuo(self):
        dm = DataManager()
        dm.res_ap_ferie = 40.0
        dm.storico_assenze.append({"data": QDate(2025, 12, 22), "tipo": config.TIPO_FERIE, "ore": 8.0})
        dm.storico_assenze.append({"data": QDate(2026, 2, 10), "tipo": config.TIPO_FERIE, "ore": 8.0})
        r = dm.calcola_saldi(date(2018, 1, 1), False, oggi=date(2026, 3, 1))["ferie"]
        assert r["res_ap_iniziale"] == 40.0
        assert r["ap_scalato_totale"] == 8.0   # solo l'assenza del 2026
        assert r["res_ap_netto"] == 32.0

    def test_residuo_riportato_se_busta_di_anno_passato(self):
        dm = DataManager()
        assert dm.residuo_ap_riportato(date(2027, 1, 15)) is False   # nessuna busta importata
        dm.res_ap_periodo = (2026, 12)
        assert dm.residuo_ap_riportato(date(2026, 12, 31)) is False
        assert dm.residuo_ap_riportato(date(2027, 1, 1)) is True


class TestRiportoResiduoApFineAnno:
    """A cavallo d'anno il Res.AP del nuovo anno e' il saldo di fine anno (dicembre incluso)
    e deve coincidere col Res.AP della busta di gennaio."""

    @staticmethod
    def _dm_2026():
        dm = DataManager()
        dm.data_assunzione, dm.data_assunzione_impostata, dm.includi_patrono = "2018-01-01", True, False
        dm.res_ap_ferie, dm.res_ap_par, dm.res_ap_periodo = 40.0, 8.0, (2026, 12)
        dm.storico_assenze.append({"data": QDate(2026, 3, 10), "tipo": config.TIPO_FERIE, "ore": 16.0})
        dm.storico_assenze.append({"data": QDate(2026, 12, 22), "tipo": config.TIPO_PAR, "ore": 8.0})
        return dm

    def test_saldo_fine_anno_include_dicembre(self):
        # Ferie: 40 AP + 160 maturato (12 mesi) - 16 = 184; PAR: 8 AP + 104 - 8 (22/12) = 104
        assert self._dm_2026().res_ap_a_inizio_anno(2027, date(2018, 1, 1), False) == (184.0, 104.0)

    def test_calcola_saldi_usa_il_residuo_riportato(self):
        r = self._dm_2026().calcola_saldi(date(2018, 1, 1), False, oggi=date(2027, 2, 1))
        assert r["ferie"]["res_ap_iniziale"] == 184.0
        assert r["par"]["res_ap_iniziale"] == 104.0
        assert r["ferie"]["ap_scalato_totale"] == 0.0   # le assenze 2026 sono gia' nel saldo riportato

    def test_busta_di_gennaio_coerente_nessun_avviso(self):
        dm = self._dm_2026()
        busta = TestImportaDatiBusta._busta(2027, 1, 184.0, 104.0)
        _, avvisi = dm.importa_dati_busta(busta)
        assert avvisi == []
        assert (dm.res_ap_ferie, dm.res_ap_par, dm.res_ap_periodo) == (184.0, 104.0, (2027, 1))

    def test_busta_di_gennaio_diversa_avvisa_e_vince_la_busta(self):
        dm = self._dm_2026()
        _, avvisi = dm.importa_dati_busta(TestImportaDatiBusta._busta(2027, 1, 180.0, 104.0))
        assert len(avvisi) == 1 and "FERIE" in avvisi[0]
        assert dm.res_ap_ferie == 180.0

    def test_senza_busta_importata_il_residuo_non_viene_riportato(self):
        dm = DataManager()
        dm.res_ap_ferie = 48.0   # inserito a mano: vale per l'anno corrente
        assert dm.res_ap_a_inizio_anno(2027, date(2018, 1, 1), False) == (48.0, 0.0)
