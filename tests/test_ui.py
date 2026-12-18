"""
Test di integrazione per la UI (richiede PyQt6 e pytest-qt).
"""

import pytest
from unittest.mock import patch

import config

# Verifica se PyQt6/pytest-qt sono disponibili (import diretto: in tests/conftest.py
# PyQt6 può già essere presente in sys.modules come mock, per cui importlib.util.find_spec
# fallirebbe non trovando un vero __spec__).
try:
    import PyQt6.QtWidgets  # noqa: F401
    HAS_PYQT6 = True
except ImportError:
    HAS_PYQT6 = False

try:
    import pytestqt.plugin  # noqa: F401
    HAS_PYTEST_QT = True
except ImportError:
    HAS_PYTEST_QT = False


@pytest.mark.skipif(not (HAS_PYQT6 and HAS_PYTEST_QT), reason="Richiede PyQt6 e pytest-qt")
class TestCalcolatoreFeriePAR:
    """Test di integrazione per la finestra principale."""

    @pytest.fixture(autouse=True)
    def setup_qapplication(self, qapp):
        """Assicura che QApplication sia creato."""
        pass

    def test_ui_init(self, qtbot):
        """Test inizializzazione della UI."""
        from ui import CalcolatoreFeriePAR

        # Crea la finestra principale
        window = CalcolatoreFeriePAR()
        qtbot.addWidget(window)

        # Verifica che la finestra sia stata creata
        assert window is not None
        assert window.windowTitle() == f"Gestione Ferie/PAR - Pro v{config.APP_VERSION}"

    def test_ui_sezioni_presenti(self, qtbot):
        """Test che tutte le sezioni della UI siano presenti."""
        from ui import CalcolatoreFeriePAR

        window = CalcolatoreFeriePAR()
        qtbot.addWidget(window)

        # Verifica che i widget principali siano presenti
        assert hasattr(window, 'txt_nominativo')
        assert hasattr(window, 'txt_matricola')
        assert hasattr(window, 'date_assunzione')
        assert hasattr(window, 'check_patrono')
        assert hasattr(window, 'tab_storico')
        assert hasattr(window, 'tab_saldi')
        assert hasattr(window, 'bar_ferie')
        assert hasattr(window, 'bar_par')
        assert hasattr(window, 'check_includi_futuri')
        assert hasattr(window, 'lbl_badge_futuri')
        assert hasattr(window, 'lbl_kpi_ferie_valore')
        assert hasattr(window, 'lbl_kpi_par_valore')
        assert hasattr(window, 'combo_filtro_tipo')
        assert hasattr(window, 'lbl_riepilogo_storico')
        assert hasattr(window, 'btn_toggle_legenda')
        assert hasattr(window, 'lbl_stato_salvataggio')
        assert hasattr(window, 'btn_import')
        assert window.check_includi_futuri.isChecked() is False
        assert window.lbl_badge_futuri.isHidden() is True

    def test_validazione_nominativo(self, qtbot):
        """Test validazione nominativo vuoto."""
        from ui import CalcolatoreFeriePAR
        from PyQt6.QtWidgets import QMessageBox

        window = CalcolatoreFeriePAR()
        qtbot.addWidget(window)

        # Simula click su "Inserisci" senza nominativo
        with patch.object(QMessageBox, 'warning', return_value=QMessageBox.StandardButton.Ok):
            window.txt_nominativo.setText("")
            window.aggiungi_assenza()
            # Verifica che sia stato mostrato un messaggio di errore
            QMessageBox.warning.assert_called_once()

    def test_aggiungi_assenza_valida(self, qtbot):
        """Test aggiunta di un'assenza valida."""
        from ui import CalcolatoreFeriePAR
        from PyQt6.QtCore import QDate

        window = CalcolatoreFeriePAR()
        qtbot.addWidget(window)

        # Imposta dati validi
        window.txt_nominativo.setText("Mario Rossi")
        window.date_inizio.setDate(QDate(2023, 1, 10))
        window.combo_tipo.setCurrentText("FERIE")
        window.check_giorno_intero.setChecked(True)

        # Aggiungi assenza
        initial_count = len(window.dm.storico_assenze)
        window.aggiungi_assenza()

        # Verifica che l'assenza sia stata aggiunta
        assert len(window.dm.storico_assenze) == initial_count + 1

    def test_calcola_saldi(self, qtbot):
        """Test calcolo saldi dopo aggiunta assenza."""
        from ui import CalcolatoreFeriePAR
        from PyQt6.QtCore import QDate

        window = CalcolatoreFeriePAR()
        qtbot.addWidget(window)

        # Imposta dati validi
        window.txt_nominativo.setText("Mario Rossi")
        window.date_assunzione.setDate(QDate(2018, 1, 1))
        window.check_patrono.setChecked(True)

        # Aggiungi un'assenza
        window.date_inizio.setDate(QDate(2023, 1, 10))
        window.combo_tipo.setCurrentText("FERIE")
        window.check_giorno_intero.setChecked(True)
        window.aggiungi_assenza()

        # Calcola saldi
        window.calcola()

        # Verifica che i saldi siano stati calcolati e la tabella abbia le 10 colonne previste
        assert window._ultimo_calc_ferie != {}
        assert window._ultimo_calc_par != {}
        assert window.tab_saldi.columnCount() == 10
        assert window.tab_saldi.rowCount() == 2
        headers = [
            window.tab_saldi.horizontalHeaderItem(c).text().replace("\n", " ")
            for c in range(10)
        ]
        assert headers == [
            "Tipo",
            "Diritto annuo",
            "AP Iniziale",
            "AP Usato",
            "AP Restante",
            "AC Maturato",
            "AC Usato",
            "AC Restante",
            "Disponibili oggi",
            "Presunto fine anno",
        ]
        assert hasattr(window, "box_legenda")
        assert "AP Restante" in window.lbl_legenda.text()
        assert "calendario AC" in window.lbl_legenda.text()
        assert "AC Restante" in window.lbl_legenda.text()
        assert "Toggle futuri" in window.lbl_legenda.text()

    def test_toggle_futuri_cascata_e_badge(self, qtbot):
        """Test attivazione/disattivazione toggle futuri con cascata AP -> AC."""
        from datetime import date
        from ui import CalcolatoreFeriePAR
        from PyQt6.QtCore import QDate

        class _FixedDate(date):
            @classmethod
            def today(cls):
                return date(2026, 7, 1)

        window = CalcolatoreFeriePAR()
        qtbot.addWidget(window)

        window.txt_nominativo.setText("Mario Rossi")
        window.dm.calendario.aggiorna_da_testo("")
        window.dm.storico_assenze = [
            {"data": QDate(2026, 3, 10), "tipo": config.TIPO_FERIE, "ore": 8.0},
            {"data": QDate(2026, 8, 5), "tipo": config.TIPO_FERIE, "ore": 8.0},
            {"data": QDate(2026, 9, 10), "tipo": config.TIPO_PAR, "ore": 4.0},
        ]
        window.dm.calendario.date_collettive.add("2026-08-14")
        window.dm.calendario.tipi_collettivi["2026-08-14"] = config.TIPO_FERIE
        window.dm.res_ap_ferie = 16.0
        window.dm.res_ap_par = 0.0
        window.date_assunzione.setDate(QDate(2018, 1, 1))
        window.check_patrono.setChecked(False)

        with patch("ui.date", _FixedDate):
            window.check_includi_futuri.setChecked(False)
            window.calcola()

            # Stato base (OFF): AP Restante 8h, AC Usato 0h, Disponibili 88h, badge nascosto
            assert window.lbl_badge_futuri.isHidden() is True
            assert window.tab_saldi.item(0, 4).text() == "8 h"
            assert window.tab_saldi.item(0, 6).text() == "0 h"
            assert window.tab_saldi.item(0, 8).text() == "88 h"
            assert window.lbl_kpi_ferie_valore.text() == "88 h"
            assert window.bar_ferie.format() == "88 h disponibili"
            bar_ferie_base = window.bar_ferie.value()
            bar_par_base = window.bar_par.value()

            # Attiva toggle (ON): 16h future FERIE -> 8h su AP Restante, 8h su AC Usato
            window.check_includi_futuri.setChecked(True)
            assert window.lbl_badge_futuri.isHidden() is False
            assert "FUTURI INCLUSI" in window.lbl_badge_futuri.text()
            assert "Ferie 16 h | PAR 4 h" in window.lbl_badge_futuri.text()
            assert window.tab_saldi.item(0, 4).text() == "0 h"
            assert window.tab_saldi.item(0, 6).text() == "8 h"
            assert window.tab_saldi.item(0, 8).text() == "72 h"
            assert window.tab_saldi.item(0, 9).text() == "152 h"
            assert window.lbl_kpi_ferie_valore.text() == "72 h"
            assert "152 h" in window.lbl_kpi_ferie_presunto.text()
            assert window.bar_ferie.format() == "72 h disponibili"
            assert window.bar_ferie.value() < bar_ferie_base
            assert window.tab_saldi.item(1, 6).text() == "4 h"
            assert window.lbl_kpi_par_valore.text() == "48 h"
            assert window.bar_par.format() == "48 h disponibili"
            assert window.bar_par.value() < bar_par_base

            # Disattiva nuovamente (OFF): ripristina saldi base e nasconde badge
            window.check_includi_futuri.setChecked(False)
            assert window.lbl_badge_futuri.isHidden() is True
            assert window.tab_saldi.item(0, 8).text() == "88 h"
            assert window.lbl_kpi_ferie_valore.text() == "88 h"
            assert window.bar_ferie.format() == "88 h disponibili"
            assert window.bar_ferie.value() == bar_ferie_base

    def test_kpi_legenda_e_filtro_storico(self, qtbot):
        """Test legenda collassabile, filtro tipo nello storico e riepilogo ore."""
        from ui import CalcolatoreFeriePAR
        from PyQt6.QtCore import QDate

        window = CalcolatoreFeriePAR()
        qtbot.addWidget(window)

        window.dm.calendario.aggiorna_da_testo("")
        window.dm.storico_assenze = [
            {"data": QDate(2025, 3, 10), "tipo": config.TIPO_FERIE, "ore": 8.0},
            {"data": QDate(2025, 4, 15), "tipo": config.TIPO_PAR, "ore": 4.0},
        ]
        window._aggiorna_combo_anni()
        window.aggiorna_tabella_storico()

        assert window.tab_storico.rowCount() == 2
        assert "2 righe · 12 h" in window.lbl_riepilogo_storico.text()

        window.combo_filtro_tipo.setCurrentText(config.TIPO_PAR)
        assert window.tab_storico.rowCount() == 1
        assert "1 riga · 4 h" in window.lbl_riepilogo_storico.text()

        assert window.box_legenda.isHidden() is False
        window.btn_toggle_legenda.click()
        assert window.box_legenda.isHidden() is True
        window.btn_toggle_legenda.click()
        assert window.box_legenda.isHidden() is False

    def test_notifica_aggiornamento_senza_crash(self, qtbot):
        """Verifica che la notifica di aggiornamento in PyQt6 non sollevi AttributeError su setButtonText."""
        from PyQt6.QtWidgets import QMessageBox
        from models import EsitoAggiornamento
        from ui import CalcolatoreFeriePAR

        window = CalcolatoreFeriePAR()
        qtbot.addWidget(window)

        captured = {}

        def fake_exec(msg_box):
            btn_yes = msg_box.button(QMessageBox.StandardButton.Yes)
            btn_no = msg_box.button(QMessageBox.StandardButton.No)
            captured["yes"] = btn_yes.text() if btn_yes is not None else None
            captured["no"] = btn_no.text() if btn_no is not None else None
            return int(QMessageBox.StandardButton.No)

        with patch.object(QMessageBox, "exec", fake_exec):
            window._on_update_check_finito(
                EsitoAggiornamento(disponibile=True, versione="v9.9.9", url="https://example.com", changelog="- fix")
            )

        assert captured["yes"] == "Scarica Ora"
        assert captured["no"] == "Più Tardi"


@pytest.mark.skipif(not (HAS_PYQT6 and HAS_PYTEST_QT), reason="Richiede PyQt6 e pytest-qt")
class TestDialog:
    """Test per dialoghi della UI."""

    def test_dialog_calendario_chiede_conferma_prima_di_salvare(self, qtbot):
        from PyQt6.QtWidgets import QMessageBox
        from dialogs import CalendarioCollettivoDialog

        chiamate = []
        dlg = CalendarioCollettivoDialog(None, "", lambda testo: chiamate.append(testo) or 3)
        qtbot.addWidget(dlg)
        dlg.txt_edit.setPlainText("Ferie collettive il 10 agosto 2026")

        with patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.No):
            dlg._on_salva()
        assert chiamate == []

        with patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.Yes), \
                patch.object(QMessageBox, "information"):
            dlg._on_salva()
        assert chiamate == ["Ferie collettive il 10 agosto 2026"]


@pytest.mark.skipif(not (HAS_PYQT6 and HAS_PYTEST_QT), reason="Richiede PyQt6 e pytest-qt")
class TestAvvioESalvataggio:
    """Il file dati esistente non deve essere sovrascritto se non e' stato letto."""

    PASSWORD = "segreta"

    def _crea_file_cifrato(self):
        from models import DataManager
        dm = DataManager(self.PASSWORD)
        dm.salva("Mario Rossi", "7", "2018-01-01", True)

    def test_password_errata_poi_corretta(self, qtbot):
        from PyQt6.QtWidgets import QInputDialog, QMessageBox
        from ui import CalcolatoreFeriePAR

        self._crea_file_cifrato()
        with patch.object(QInputDialog, "getText", side_effect=[("sbagliata", True), (self.PASSWORD, True)]), \
                patch.object(QMessageBox, "critical") as critical:
            window = CalcolatoreFeriePAR()
        qtbot.addWidget(window)

        critical.assert_called_once()
        assert window.dm.nominativo == "Mario Rossi"
        assert window.dm.salvataggio_bloccato == ""

    def test_password_annullata_blocca_il_salvataggio(self, qtbot):
        from PyQt6.QtWidgets import QInputDialog, QMessageBox
        from ui import CalcolatoreFeriePAR

        self._crea_file_cifrato()
        with open(config.FILE_DATI, "rb") as f:
            originale = f.read()

        with patch.object(QInputDialog, "getText", return_value=("", False)), \
                patch.object(QMessageBox, "warning"):
            window = CalcolatoreFeriePAR()
        qtbot.addWidget(window)

        window.txt_nominativo.setText("Altro")
        assert window.dm.salvataggio_bloccato
        assert window.salva_dati_su_file() is False
        with open(config.FILE_DATI, "rb") as f:
            assert f.read() == originale

    def test_file_illeggibile_blocca_il_salvataggio(self, qtbot):
        from PyQt6.QtWidgets import QMessageBox
        from ui import CalcolatoreFeriePAR

        with open(config.FILE_DATI, "w", encoding="utf-8") as f:
            f.write("{non json")

        with patch.object(QMessageBox, "warning"):
            window = CalcolatoreFeriePAR()
        qtbot.addWidget(window)

        assert window.dm.salvataggio_bloccato
        window.txt_nominativo.setText("Mario")
        assert window.salva_dati_su_file() is False
        with open(config.FILE_DATI, encoding="utf-8") as f:
            assert f.read() == "{non json"

    def test_data_assunzione_di_default_va_confermata(self, qtbot):
        from PyQt6.QtCore import QDate
        from ui import CalcolatoreFeriePAR

        window = CalcolatoreFeriePAR()
        qtbot.addWidget(window)
        window.txt_nominativo.setText("Mario")

        assert window.salva_dati_su_file() is False
        window.date_assunzione.setDate(QDate(2018, 1, 1))
        assert window.salva_dati_su_file() is True


@pytest.mark.skipif(not (HAS_PYQT6 and HAS_PYTEST_QT), reason="Richiede PyQt6 e pytest-qt")
class TestImportazioneBuste:
    """Test per importazione buste paga (lettura in thread separato)."""

    def test_importa_busta_da_file_di_testo(self, qtbot, tmp_path):
        from PyQt6.QtCore import QDate
        from PyQt6.QtWidgets import QFileDialog, QMessageBox
        from ui import CalcolatoreFeriePAR

        # Testo sintetico nel formato atteso dal parser (non e' un cedolino reale)
        busta = tmp_path / "busta.txt"
        busta.write_text("FERIE Res.AP 40,00\nP.A.R. Res.AP 20,00\nGIUGNO 2026\n10F 132 8,00\n", encoding="utf-8")
        vuota = tmp_path / "vuota.txt"
        vuota.write_text("niente di utile", encoding="utf-8")

        window = CalcolatoreFeriePAR()
        qtbot.addWidget(window)

        with patch.object(QFileDialog, "getOpenFileNames", return_value=([str(busta), str(vuota)], "")), \
                patch.object(QMessageBox, "information") as info:
            window.importa_busta_paga()
            qtbot.waitUntil(lambda: window._import_worker is None, timeout=5000)

        assert (window.dm.res_ap_ferie, window.dm.res_ap_par) == (40.0, 20.0)
        assert window.dm.res_ap_periodo == (2026, 6)
        assert [a["data"] for a in window.dm.storico_assenze] == [QDate(2026, 6, 10)]
        messaggio = info.call_args[0][2]
        assert "Elaborati 2 file" in messaggio
        assert "vuota.txt" in messaggio  # avviso: nessun dato riconosciuto

    def test_importa_busta_paga_no_pypdf(self, qtbot):
        """Test importazione buste paga senza pypdf."""
        from ui import CalcolatoreFeriePAR
        from models import HAS_PYPDF

        window = CalcolatoreFeriePAR()
        qtbot.addWidget(window)

        # Se pypdf non è installato, il pulsante dovrebbe essere disabilitato
        if not HAS_PYPDF:
            assert window.btn_import.isEnabled() is False
