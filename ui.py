"""
Layer di Presentazione (UI).
Costruisce la finestra grafica utilizzando le classi di PyQt6.
"""

import os
import logging
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from PyQt6.QtWidgets import (QMainWindow, QWidget, QVBoxLayout,
                             QHBoxLayout, QLabel, QDateEdit, QDoubleSpinBox,
                             QCheckBox, QPushButton, QTableWidget,
                             QTableWidgetItem, QHeaderView, QComboBox, QMessageBox,
                             QAbstractItemView, QLineEdit, QFileDialog, QInputDialog,
                             QGridLayout, QDialog, QTextBrowser,
                             QDialogButtonBox, QProgressBar, QProgressDialog,
                             QFrame, QStyledItemDelegate, QSizePolicy)
from PyQt6.QtCore import Qt, QDate, QUrl, QThread, QTimer, pyqtSignal, QObject
from PyQt6.QtGui import (QFont, QColor, QAction, QTextDocument, QKeySequence,
                         QShortcut, QDesktopServices, QPainter, QPen)
from PyQt6.QtPrintSupport import QPrinter

import config
import report
import theme
import utils
from dialogs import CalendarioCollettivoDialog
from models import (DataManager, BustaPageParser, CalcolatoreLogica, EncryptionManager,
                    EsitoAggiornamento, HAS_PYPDF, UpdateManager, HAS_CRYPTOGRAPHY)

# Configura logging per la UI
ui_logger = logging.getLogger("ui")

# Colonne in cui inizia un nuovo blocco logico nella tabella saldi (AP, AC, Totali)
_SALDI_BLOCCO_INIZIO = {2, 5, 8}
_SALDI_BLOCCO_ACCENTI = {
    2: "#d97706", 3: "#d97706", 4: "#d97706",  # Blocco AP (ambra)
    5: "#2563eb", 6: "#2563eb", 7: "#2563eb",  # Blocco AC (blu primario)
    8: "#16a34a", 9: "#475569",                # Blocco Totali (verde / ardesia)
}


class _SaldiHeaderView(QHeaderView):
    """Header della tabella saldi con accento superiore per gruppo e separatori tra blocchi."""

    def paintSection(self, painter: QPainter, rect, logicalIndex: int) -> None:
        super().paintSection(painter, rect, logicalIndex)
        painter.save()
        accent = _SALDI_BLOCCO_ACCENTI.get(logicalIndex)
        if accent:
            painter.fillRect(rect.left(), rect.top(), rect.width(), 3, QColor(accent))
        if logicalIndex in _SALDI_BLOCCO_INIZIO:
            painter.setPen(QPen(QColor("#94a3b8"), 2))
            painter.drawLine(rect.left() + 1, rect.top(), rect.left() + 1, rect.bottom())
        painter.restore()


class _SaldiBlockDelegate(QStyledItemDelegate):
    """Delegate della tabella saldi per disegnare i separatori verticali tra i blocchi logici."""

    def paint(self, painter: QPainter, option, index) -> None:
        super().paint(painter, option, index)
        painter.save()
        rect = option.rect
        if index.column() in _SALDI_BLOCCO_INIZIO:
            painter.setPen(QPen(QColor("#94a3b8"), 2))
            painter.drawLine(rect.left() + 1, rect.top(), rect.left() + 1, rect.bottom())
        else:
            painter.setPen(QPen(QColor("#e2e8f0"), 1))
            painter.drawLine(rect.left(), rect.top(), rect.left(), rect.bottom())
        painter.setPen(QPen(QColor("#e2e8f0"), 1))
        painter.drawLine(rect.left(), rect.bottom(), rect.right(), rect.bottom())
        painter.restore()


class _ThreadedWorker(QObject):
    """Base per i lavori lunghi (rete, I/O): l'oggetto vive in un QThread dedicato, fuori dal main thread."""
    finito = pyqtSignal()

    def __init__(self, thread_parent: Optional[QObject] = None) -> None:
        super().__init__()
        self._worker_thread = QThread(thread_parent)
        self.moveToThread(self._worker_thread)
        self._worker_thread.started.connect(self._esegui)
        self.finito.connect(self._worker_thread.quit)

    def _esegui(self) -> None:
        raise NotImplementedError

    def avvia(self) -> None:
        self._worker_thread.start()

    def ferma(self) -> None:
        if self._worker_thread.isRunning():
            self._worker_thread.quit()
            self._worker_thread.wait(2000)


class _UpdateWorker(_ThreadedWorker):
    """Esegue il controllo aggiornamenti in un thread separato dal main thread GUI."""
    esito = pyqtSignal(object)  # EsitoAggiornamento

    def _esegui(self) -> None:
        self.esito.emit(UpdateManager.check_for_updates())
        self.finito.emit()


class _ImportWorker(_ThreadedWorker):
    """Legge e analizza i PDF/TXT delle buste paga fuori dal main thread."""
    progresso = pyqtSignal(int, str)      # indice, nome file
    file_letto = pyqtSignal(str, object)  # percorso, dati estratti dal parser
    errore = pyqtSignal(str, str)         # percorso, messaggio

    def __init__(self, parser: BustaPageParser, percorsi: List[str],
                 thread_parent: Optional[QObject] = None) -> None:
        super().__init__(thread_parent)
        self._parser = parser
        self._percorsi = list(percorsi)
        self._annullato = False

    def annulla(self) -> None:
        self._annullato = True

    def _esegui(self) -> None:
        for i, percorso in enumerate(self._percorsi):
            if self._annullato:
                break
            self.progresso.emit(i, os.path.basename(percorso))
            try:
                self.file_letto.emit(percorso, self._parser.parse(self._parser.leggi_testo(percorso)))
            except Exception as e:
                ui_logger.error(f"Errore elaborazione file {percorso}: {e}")
                self.errore.emit(percorso, str(e))
        self.finito.emit()


class CalcolatoreFeriePAR(QMainWindow):
    """Finestra principale dell'applicazione (Gestione UI e interazione utente)."""

    def __init__(self) -> None:
        super().__init__()

        self.setWindowTitle(f"Gestione Ferie/PAR - Pro v{config.APP_VERSION}")
        self.resize(1200, 760)
        self.setMinimumSize(980, 660)

        # Inizializza DataManager senza password (per retrocompatibilità)
        self.dm = DataManager()
        self.parser = BustaPageParser()
        self.calc = CalcolatoreLogica()

        self.mese_busta = config.MESI_NOMI_IT[date.today().month - 1]
        self.anno_busta = date.today().year

        self._ultimo_calc_ferie: Dict[str, float] = {}
        self._ultimo_calc_par: Dict[str, float] = {}
        self._update_worker: Optional[_UpdateWorker] = None
        self._import_worker: Optional[_ImportWorker] = None
        self._import_progress: Optional[QProgressDialog] = None
        self._import_esito: Dict[str, Any] = {}
        self._timer_update: Optional[QTimer] = None

        self._applica_stile()
        self.crea_menu_bar()

        central = QWidget()
        self.setCentralWidget(central)
        self.main_layout = QVBoxLayout(central)
        self.main_layout.setContentsMargins(16, 12, 16, 16)
        self.main_layout.setSpacing(12)

        self.crea_sezione_anagrafica()
        self.crea_sezione_risultati()

        self._registra_shortcuts()
        self._gestisci_dipendenze_mancanti()
        self._check_updates_on_startup()

        self._carica_dati_iniziali()
        self._popola_ui_da_dm()
        self.calcola()

    def closeEvent(self, event) -> None:
        """Arresta in sicurezza timer e thread di aggiornamento alla chiusura."""
        if self._timer_update is not None:
            self._timer_update.stop()
        if self._update_worker is not None:
            self._update_worker.ferma()
        if self._import_worker is not None:
            self._import_worker.annulla()
            self._import_worker.ferma()
        super().closeEvent(event)

    def _gestisci_dipendenze_mancanti(self) -> None:
        """Disabilita i pulsanti che dipendono da librerie non installate."""
        if hasattr(self, "btn_import"):
            self.btn_import.setEnabled(HAS_PYPDF)
            if not HAS_PYPDF:
                self.btn_import.setToolTip("Installa pypdf per importare PDF: pip install pypdf")

        if not HAS_PYPDF:
            ui_logger.warning("pypdf non installato. Il pulsante 'Carica Buste Paga' è disabilitato.")
        if not HAS_CRYPTOGRAPHY:
            ui_logger.warning("cryptography non installato. La crittografia è disabilitata.")

    def _check_updates_on_startup(self) -> None:
        """Controlla aggiornamenti all'avvio in background (thread separato) e mostra notifica se disponibile."""
        def avvia_worker() -> None:
            try:
                if self._update_worker is not None:
                    self._update_worker.ferma()
                self._update_worker = _UpdateWorker(self)
                self._update_worker.esito.connect(
                    self._on_update_check_finito, Qt.ConnectionType.QueuedConnection
                )
                self._update_worker.avvia()
            except Exception as e:
                ui_logger.error(f"Errore controllo aggiornamenti all'avvio: {e}")

        # Esegue il controllo dopo 2 secondi per non rallentare l'avvio
        self._timer_update = QTimer(self)
        self._timer_update.setSingleShot(True)
        self._timer_update.setInterval(2000)
        self._timer_update.timeout.connect(avvia_worker)
        self._timer_update.start()

    def _on_update_check_finito(self, esito: EsitoAggiornamento) -> None:
        """Controllo all'avvio (main thread): notifica solo se c'e' un aggiornamento, errori solo nel log."""
        if esito.errore:
            ui_logger.warning(f"Controllo aggiornamenti non riuscito: {esito.errore}")
        elif esito.disponibile:
            ui_logger.info(f"Aggiornamento disponibile: {esito.versione}")
            self._show_update_notification(esito)

    def _show_update_notification(self, esito: EsitoAggiornamento) -> None:
        """Mostra la nuova versione con il changelog della release e propone il download."""
        msg_box = QMessageBox(self)
        msg_box.setWindowTitle("Aggiornamento Disponibile")
        msg_box.setText(f"È disponibile una nuova versione: <b>{esito.versione}</b>")
        msg_box.setInformativeText(f"Versione attuale: {config.APP_VERSION}")
        if esito.changelog:
            msg_box.setDetailedText(esito.changelog)
        msg_box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        msg_box.setDefaultButton(QMessageBox.StandardButton.Yes)
        btn_yes = msg_box.button(QMessageBox.StandardButton.Yes)
        if btn_yes is not None:
            btn_yes.setText("Scarica Ora")
        btn_no = msg_box.button(QMessageBox.StandardButton.No)
        if btn_no is not None:
            btn_no.setText("Più Tardi")

        result = msg_box.exec()

        if result == QMessageBox.StandardButton.Yes:
            QDesktopServices.openUrl(QUrl(esito.url))

    def _carica_dati_iniziali(self) -> None:
        """Carica il database all'avvio. Se esiste ma non e' leggibile, blocca il salvataggio:
        scrivere i dati vuoti in memoria sopra il file lo distruggerebbe."""
        if not os.path.exists(config.FILE_DATI):
            ui_logger.info("Nessun file di dati esistente. Verrà creato un nuovo database.")
            return
        if HAS_CRYPTOGRAPHY and EncryptionManager.is_encrypted(config.FILE_DATI):
            self._richiedi_password_all_avvio()
        elif not self.dm.carica():
            self._blocca_salvataggio(
                "Il file dei dati esiste ma non è leggibile (dettagli nel log).\n\n"
                "Per non sovrascriverlo il salvataggio è disattivato. Puoi caricare un database "
                "dal menu File oppure azzerare i dati."
            )

    def _blocca_salvataggio(self, motivo: str) -> None:
        self.dm.salvataggio_bloccato = motivo
        QMessageBox.warning(self, "Salvataggio disattivato", motivo)

    def _richiedi_password_all_avvio(self) -> None:
        """Chiede la password finché è corretta o l'utente annulla (in tal caso il salvataggio resta bloccato)."""
        while True:
            password, ok = QInputDialog.getText(
                self, "Password Richiesta",
                "Il file di dati è cifrato. Inserisci la password per decifrarlo:",
                QLineEdit.EchoMode.Password
            )
            if not ok:
                break
            dm = DataManager(password)
            if dm.carica():
                self.dm = dm
                ui_logger.info("Dati decifrati e caricati correttamente.")
                return
            QMessageBox.critical(self, "Errore", "Password errata o file corrotto. Riprova.")
        self._blocca_salvataggio(
            "Il file dei dati è cifrato e non è stato aperto.\n\n"
            "Il salvataggio è disattivato per non sovrascriverlo: riavvia e inserisci la password, "
            "oppure carica un altro database dal menu File."
        )

    def imposta_password(self) -> None:
        """Attiva, cambia o (con password vuota) toglie la cifratura del database."""
        if not HAS_CRYPTOGRAPHY:
            QMessageBox.warning(self, "Password", "Libreria 'cryptography' mancante: cifratura non disponibile.")
            return
        nuova, ok = QInputDialog.getText(
            self, "Password database",
            "Nuova password (vuota = nessuna cifratura).\n"
            "Se la dimentichi i dati non sono recuperabili.",
            QLineEdit.EchoMode.Password
        )
        if not ok:
            return
        if nuova:
            conferma, ok = QInputDialog.getText(
                self, "Password database", "Ripeti la password:", QLineEdit.EchoMode.Password
            )
            if not ok:
                return
            if conferma != nuova:
                QMessageBox.warning(self, "Password", "Le password non coincidono. Nessuna modifica.")
                return
        self.dm.imposta_password(nuova)
        if self.salva_dati_su_file(interattivo=True):
            QMessageBox.information(
                self, "Password database",
                "Cifratura attivata." if nuova else "Cifratura disattivata."
            )

    def _applica_stile(self) -> None:
        """Applica il foglio di stile centralizzato definito in theme.py."""
        theme.applica_tema(self)

    def _registra_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+S"), self).activated.connect(self.azione_salva_manuale)
        QShortcut(QKeySequence("Ctrl+P"), self).activated.connect(self.stampa_report)
        QShortcut(QKeySequence("Delete"), self).activated.connect(self.rimuovi_assenza)

    def crea_menu_bar(self) -> None:
        mb = self.menuBar()
        file_menu = mb.addMenu("File")

        a_salva_db = QAction("Salva database come...", self)
        a_salva_db.triggered.connect(self.salva_database_come)
        a_carica_db = QAction("Carica database...", self)
        a_carica_db.triggered.connect(self.carica_database_da_file)
        a_nuovo_db = QAction("Nuovo database / Azzera dati", self)
        a_nuovo_db.triggered.connect(self.reset_dati)

        file_menu.addAction(a_salva_db)
        file_menu.addAction(a_carica_db)
        a_password = QAction("Imposta password database...", self)
        a_password.triggered.connect(self.imposta_password)

        file_menu.addAction(a_nuovo_db)
        file_menu.addAction(a_password)
        file_menu.addSeparator()

        a_pdf = QAction("Esporta PDF completo  (Ctrl+P)", self)
        a_pdf.triggered.connect(self.stampa_report)
        a_csv = QAction("Esporta storico CSV", self)
        a_csv.triggered.connect(self.esporta_csv)

        file_menu.addAction(a_pdf)
        file_menu.addAction(a_csv)
        file_menu.addSeparator()

        a_esci = QAction("Esci", self)
        a_esci.triggered.connect(self.close)
        file_menu.addAction(a_esci)

        help_menu = mb.addMenu("Aiuto")

        a_guida = QAction("Guida Utente", self)
        a_guida.triggered.connect(self.mostra_guida)

        a_update = QAction("Controlla Aggiornamenti", self)
        a_update.triggered.connect(self.controlla_aggiornamenti)

        a_info = QAction("Info", self)
        a_info.triggered.connect(self.mostra_info)

        help_menu.addAction(a_guida)
        help_menu.addAction(a_update)
        help_menu.addSeparator()
        help_menu.addAction(a_info)

    def controlla_aggiornamenti(self) -> None:
        """Controlla se esiste una versione più recente su GitHub (in thread separato)."""
        if self._update_worker is not None:
            self._update_worker.ferma()
        self._update_worker = _UpdateWorker(self)
        self._update_worker.esito.connect(
            self._on_update_manual_finito, Qt.ConnectionType.QueuedConnection
        )
        self._update_worker.avvia()

    def _on_update_manual_finito(self, esito: EsitoAggiornamento) -> None:
        """Risultato del controllo aggiornamenti manuale, eseguito nel main thread."""
        if esito.errore:
            QMessageBox.warning(self, "Aggiornamenti", f"Controllo non riuscito.\n\n{esito.errore}")
        elif esito.disponibile:
            self._show_update_notification(esito)
        else:
            QMessageBox.information(
                self, "Aggiornamenti",
                f"Stai già utilizzando la versione più recente ({config.APP_VERSION}).\n"
                "Nessun aggiornamento trovato."
            )

    def reset_dati(self) -> None:
        risposta = QMessageBox.warning(
            self, "Reset Generale Dati",
            "Sei sicuro di voler cancellare TUTTI i dati inseriti?\n\n"
            "Questa operazione eliminerà definitivamente il file di salvataggio.\n"
            "Azione NON reversibile.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if risposta == QMessageBox.StandardButton.Yes:
            self.dm.elimina_salvataggi()
            self.dm.reset()
            self._popola_ui_da_dm()
            self.calcola()
            QMessageBox.information(self, "Reset", "Dati azzerati con successo.")

    def _nome_database_default(self) -> str:
        """Genera un nome file leggibile per il salvataggio del database."""
        nome = (self.txt_nominativo.text().strip() or self.dm.nominativo or "dipendente").strip()
        anno = str(date.today().year)
        anni = (
            {item["data"].year() for item in self._assenze_effettive_e_programmate()}
            if hasattr(self, "tab_storico") else set()
        )
        if len(anni) == 1:
            anno = str(next(iter(anni)))
        nome_pulito = "".join(ch if ch.isalnum() else "_" for ch in nome).strip("_") or "dipendente"
        return f"FeriePAR_{nome_pulito}_{anno}.json"

    def salva_database_come(self) -> None:
        """Esporta tutto il database corrente in un file JSON scelto dall'utente."""
        self.salva_dati_su_file(interattivo=True)
        nome_default = self._nome_database_default()
        path, _ = QFileDialog.getSaveFileName(
            self, "Salva database", nome_default, "Database JSON (*.json);;Tutti i file (*)"
        )
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        success, err = self.dm.salva_su_file(path)
        if success:
            QMessageBox.information(self, "Database salvato", f"Database salvato correttamente:\n{path}")
        else:
            QMessageBox.critical(self, "Errore salvataggio database", f"Impossibile salvare il database:\n{err}")

    def carica_database_da_file(self) -> None:
        """Carica un database JSON salvato e lo rende il database corrente."""
        path, _ = QFileDialog.getOpenFileName(
            self, "Carica database", "", "Database JSON (*.json);;Tutti i file (*)"
        )
        if not path:
            return

        risposta = QMessageBox.question(
            self,
            "Carica database",
            "Il database selezionato sostituirà tutti i dati attualmente caricati.\n\n"
            "Prima di procedere, salva il database corrente se vuoi conservarlo.\n\n"
            "Vuoi continuare?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if risposta != QMessageBox.StandardButton.Yes:
            return

        success, err = self.dm.carica_da_file(path)
        if not success:
            QMessageBox.critical(self, "Errore caricamento database", f"Impossibile caricare il database:\n{err}")
            return

        self._popola_ui_da_dm()
        self.calcola()
        self.salva_dati_su_file()
        QMessageBox.information(self, "Database caricato", f"Database caricato correttamente:\n{path}")

    def crea_sezione_anagrafica(self) -> None:
        card = QFrame()
        card.setProperty("card", "true")
        vbox = QVBoxLayout(card)
        vbox.setContentsMargins(16, 12, 16, 12)
        vbox.setSpacing(10)

        self._timer_salvataggio = QTimer(self)
        self._timer_salvataggio.setSingleShot(True)
        self._timer_salvataggio.setInterval(800)
        self._timer_salvataggio.timeout.connect(self.salva_dati_su_file)

        # Riga superiore: titolo profilo, stato salvataggio e azioni globali
        hbox_top = QHBoxLayout()
        hbox_top.setSpacing(8)

        lbl_titolo = QLabel("Profilo dipendente")
        lbl_titolo.setProperty("role", "section-title")

        self.lbl_stato_salvataggio = QLabel("Salvato")
        self.lbl_stato_salvataggio.setObjectName("lbl_stato_salvataggio")
        theme.imposta_proprieta_dinamica(self.lbl_stato_salvataggio, "state", "saved")

        self.btn_calendario = QPushButton("Calendario Ferie")
        self.btn_calendario.setObjectName("btn_calendario")
        self.btn_calendario.setProperty("variant", "secondary")
        self.btn_calendario.setToolTip("Incolla l'estratto della mail aziendale.")
        self.btn_calendario.clicked.connect(self.apri_dialog_calendario)

        self.btn_import = QPushButton("Carica Buste Paga")
        self.btn_import.setProperty("variant", "secondary")
        self.btn_import.clicked.connect(self.importa_busta_paga)

        btn_stampa = QPushButton("Esporta PDF")
        btn_stampa.setObjectName("btn_stampa")
        btn_stampa.setProperty("variant", "secondary")
        btn_stampa.setToolTip("Esporta report completo in PDF (Ctrl+P)")
        btn_stampa.clicked.connect(self.stampa_report)

        btn_salva = QPushButton("Salva")
        btn_salva.setProperty("variant", "primary")
        btn_salva.setToolTip("Salva dati (Ctrl+S)")
        btn_salva.clicked.connect(self.azione_salva_manuale)

        hbox_top.addWidget(lbl_titolo)
        hbox_top.addWidget(self.lbl_stato_salvataggio)
        hbox_top.addStretch()
        hbox_top.addWidget(self.btn_calendario)
        hbox_top.addWidget(self.btn_import)
        hbox_top.addWidget(btn_stampa)
        hbox_top.addWidget(btn_salva)
        vbox.addLayout(hbox_top)

        # Riga inferiore: campi anagrafica allineati su griglia fluida
        hbox_campi = QHBoxLayout()
        hbox_campi.setSpacing(12)

        self.txt_nominativo = QLineEdit()
        self.txt_nominativo.setPlaceholderText("Inserisci Nome e Cognome")
        self.txt_nominativo.setMinimumWidth(190)
        self.txt_nominativo.setMaximumWidth(280)
        self.txt_nominativo.textChanged.connect(self._programma_salvataggio)

        self.txt_matricola = QLineEdit()
        self.txt_matricola.setPlaceholderText("Matr.")
        self.txt_matricola.setFixedWidth(90)
        self.txt_matricola.textChanged.connect(self._programma_salvataggio)

        self.date_assunzione = QDateEdit()
        self.date_assunzione.setDisplayFormat(config.DATE_FORMAT_DISPLAY)
        self.date_assunzione.setCalendarPopup(True)
        self.date_assunzione.setFixedWidth(120)
        self.date_assunzione.dateChanged.connect(self._on_data_assunzione_cambiata)

        self.check_patrono = QCheckBox("S. Patrono (+8h)")
        self.check_patrono.stateChanged.connect(self.cancella_cache_e_ricalcola)

        lbl_dip = QLabel("Dipendente:")
        lbl_dip.setProperty("role", "muted")
        lbl_mat = QLabel("Matricola:")
        lbl_mat.setProperty("role", "muted")
        lbl_ass = QLabel("Assunzione:")
        lbl_ass.setProperty("role", "muted")

        hbox_campi.addWidget(lbl_dip)
        hbox_campi.addWidget(self.txt_nominativo)
        hbox_campi.addWidget(lbl_mat)
        hbox_campi.addWidget(self.txt_matricola)
        hbox_campi.addWidget(lbl_ass)
        hbox_campi.addWidget(self.date_assunzione)
        hbox_campi.addSpacing(4)
        hbox_campi.addWidget(self.check_patrono)
        hbox_campi.addStretch()
        vbox.addLayout(hbox_campi)

        self.main_layout.addWidget(card)

    def _on_data_assunzione_cambiata(self) -> None:
        """La data scelta dall'utente sostituisce quella di default: da ora si puo' salvare."""
        self.dm.data_assunzione_impostata = True
        self.cancella_cache_e_ricalcola()

    def apri_dialog_calendario(self) -> None:
        def analizza(testo: str) -> int:
            date_trovate = self.dm.calendario.aggiorna_da_testo(testo)
            self.salva_dati_su_file()
            self.aggiorna_tabella_storico()
            self.calcola()
            return date_trovate

        dlg = CalendarioCollettivoDialog(self, self.dm.calendario.testo_mail, analizza)
        dlg.exec()

    def _crea_card_inserimento(self) -> QFrame:
        card = QFrame()
        card.setProperty("card", "true")
        vbox = QVBoxLayout(card)
        vbox.setContentsMargins(16, 12, 16, 12)
        vbox.setSpacing(10)

        lbl_titolo = QLabel("Registra assenza")
        lbl_titolo.setProperty("role", "section-title")
        vbox.addWidget(lbl_titolo)

        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)

        self.date_inizio = QDateEdit()
        self.date_inizio.setDisplayFormat(config.DATE_FORMAT_DISPLAY)
        self.date_inizio.setCalendarPopup(True)
        self.date_inizio.setDate(QDate.currentDate())

        self.date_fine = QDateEdit()
        self.date_fine.setDisplayFormat(config.DATE_FORMAT_DISPLAY)
        self.date_fine.setCalendarPopup(True)
        self.date_fine.setDate(QDate.currentDate())
        self.date_fine.setEnabled(False)

        self.check_periodo = QCheckBox("Periodo (Dal / Al)")
        self.check_periodo.stateChanged.connect(self.toggle_periodo)

        self.combo_tipo = QComboBox()
        self.combo_tipo.addItems([config.TIPO_FERIE, config.TIPO_PAR])

        self.check_giorno_intero = QCheckBox("Intera (8h)")
        self.check_giorno_intero.setChecked(True)
        self.check_giorno_intero.stateChanged.connect(self.toggle_giorno_intero)

        self.spin_ore = QDoubleSpinBox()
        self.spin_ore.setRange(0.1, 8.0)
        self.spin_ore.setDecimals(2)
        self.spin_ore.setValue(8.0)
        self.spin_ore.setSuffix(" h")
        self.spin_ore.setEnabled(False)
        self.spin_ore.setToolTip("Formato HH,MM: es. 3,30 = 3h 30m")

        btn_add = QPushButton("Inserisci")
        btn_add.setProperty("variant", "primary")
        btn_add.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add.clicked.connect(self.aggiungi_assenza)

        lbl_dal = QLabel("Dal:")
        lbl_dal.setProperty("role", "muted")
        lbl_al = QLabel("Al:")
        lbl_al.setProperty("role", "muted")
        lbl_tipo = QLabel("Tipo:")
        lbl_tipo.setProperty("role", "muted")
        lbl_ore = QLabel("Ore (HH,MM):")
        lbl_ore.setProperty("role", "muted")
        lbl_ore.setToolTip("Formato HH,MM: es. 3,30 = 3h 30m")

        grid.addWidget(lbl_dal, 0, 0)
        grid.addWidget(self.date_inizio, 0, 1)
        grid.addWidget(lbl_al, 0, 2)
        grid.addWidget(self.date_fine, 0, 3)

        grid.addWidget(self.check_periodo, 1, 0, 1, 2)
        grid.addWidget(self.check_giorno_intero, 1, 2, 1, 2)

        grid.addWidget(lbl_tipo, 2, 0)
        grid.addWidget(self.combo_tipo, 2, 1)
        grid.addWidget(lbl_ore, 2, 2)
        grid.addWidget(self.spin_ore, 2, 3)

        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        vbox.addLayout(grid)

        hbox_add = QHBoxLayout()
        lbl_hint = QLabel("Es. 3,30 = 3h 30m")
        lbl_hint.setProperty("role", "caption")
        hbox_add.addWidget(lbl_hint)
        hbox_add.addStretch()
        hbox_add.addWidget(btn_add)
        vbox.addLayout(hbox_add)

        return card

    def _crea_kpi_card(self, titolo: str) -> Tuple[QFrame, QLabel, QLabel, QProgressBar]:
        """Crea una KPI card compatta con titolo, valore grande, presunto e barra sottile."""
        card = QFrame()
        card.setProperty("kpi", "true")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)

        hbox_top = QHBoxLayout()
        hbox_top.setSpacing(6)
        lbl_t = QLabel(titolo)
        lbl_t.setProperty("role", "kpi-title")
        lbl_presunto = QLabel("Fine anno: 0 h")
        lbl_presunto.setProperty("role", "caption")
        hbox_top.addWidget(lbl_t)
        hbox_top.addStretch()
        hbox_top.addWidget(lbl_presunto)

        lbl_valore = QLabel("0 h")
        lbl_valore.setProperty("role", "kpi-value")

        bar = QProgressBar()
        bar.setTextVisible(False)
        bar.setFormat("0 h disponibili")
        theme.imposta_proprieta_dinamica(bar, "state", "ok")

        lay.addLayout(hbox_top)
        lay.addWidget(lbl_valore)
        lay.addWidget(bar)
        return card, lbl_valore, lbl_presunto, bar

    def crea_sezione_risultati(self) -> None:
        h_layout = QHBoxLayout()
        h_layout.setSpacing(12)

        # --- COLONNA SINISTRA: Inserimento + Storico ---
        col_sx = QVBoxLayout()
        col_sx.setSpacing(12)
        col_sx.addWidget(self._crea_card_inserimento())

        card_storico = QFrame()
        card_storico.setProperty("card", "true")
        card_storico.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        vbox_storico = QVBoxLayout(card_storico)
        vbox_storico.setContentsMargins(16, 12, 16, 12)
        vbox_storico.setSpacing(8)

        hbox_hdr_storico = QHBoxLayout()
        hbox_hdr_storico.setSpacing(6)
        lbl_storico = QLabel("Storico utilizzi")
        lbl_storico.setProperty("role", "section-title")

        self.combo_filtro_anno = QComboBox()
        self.combo_filtro_anno.addItem("Tutti")
        self.combo_filtro_anno.setToolTip("Filtra per anno")
        self.combo_filtro_anno.currentTextChanged.connect(self.aggiorna_tabella_storico)

        self.combo_filtro_tipo = QComboBox()
        self.combo_filtro_tipo.addItems(["Tutti", config.TIPO_FERIE, config.TIPO_PAR])
        self.combo_filtro_tipo.setToolTip("Filtra per tipo assenza")
        self.combo_filtro_tipo.currentTextChanged.connect(self.aggiorna_tabella_storico)

        hbox_hdr_storico.addWidget(lbl_storico)
        hbox_hdr_storico.addStretch()
        hbox_hdr_storico.addWidget(self.combo_filtro_anno)
        hbox_hdr_storico.addWidget(self.combo_filtro_tipo)
        vbox_storico.addLayout(hbox_hdr_storico)

        lbl_leg_storico = QLabel(
            "<span style='color:#92400e;'>&#9632;</span> Calendario &nbsp; "
            "<span style='color:#166534;'>&#9632;</span> Programmata &nbsp; "
            "<span style='color:#1d4ed8;'>&#9632;</span> Collettiva (Cal)"
        )
        lbl_leg_storico.setProperty("role", "caption")
        lbl_leg_storico.setTextFormat(Qt.TextFormat.RichText)
        vbox_storico.addWidget(lbl_leg_storico)

        self.tab_storico = QTableWidget()
        self.tab_storico.setColumnCount(3)
        self.tab_storico.setHorizontalHeaderLabels(["Data", "Tipo", "Ore"])
        self.tab_storico.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tab_storico.verticalHeader().setVisible(False)
        self.tab_storico.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tab_storico.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tab_storico.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tab_storico.setAlternatingRowColors(True)

        hbox_btn = QHBoxLayout()
        hbox_btn.setSpacing(8)
        self.lbl_riepilogo_storico = QLabel("0 righe · 0 h")
        self.lbl_riepilogo_storico.setProperty("role", "muted")

        btn_rimuovi = QPushButton("Rimuovi (Del)")
        btn_rimuovi.setObjectName("btn_rimuovi")
        btn_rimuovi.setProperty("variant", "danger")
        btn_rimuovi.clicked.connect(self.rimuovi_assenza)

        btn_csv = QPushButton("CSV")
        btn_csv.setObjectName("btn_csv")
        btn_csv.setProperty("variant", "secondary")
        btn_csv.setToolTip("Esporta storico in CSV")
        btn_csv.clicked.connect(self.esporta_csv)

        hbox_btn.addWidget(self.lbl_riepilogo_storico)
        hbox_btn.addStretch()
        hbox_btn.addWidget(btn_rimuovi)
        hbox_btn.addWidget(btn_csv)

        vbox_storico.addWidget(self.tab_storico)
        vbox_storico.addLayout(hbox_btn)
        col_sx.addWidget(card_storico)

        # --- COLONNA DESTRA: Dashboard Saldi ---
        card_saldi = QFrame()
        card_saldi.setProperty("card", "true")
        vbox_saldi = QVBoxLayout(card_saldi)
        vbox_saldi.setContentsMargins(16, 12, 16, 12)
        vbox_saldi.setSpacing(12)

        hbox_hdr = QHBoxLayout()
        hbox_hdr.setSpacing(8)
        vbox_hdr_title = QVBoxLayout()
        vbox_hdr_title.setSpacing(2)
        lbl_saldi_title = QLabel("Prospetto saldi e ore disponibili")
        lbl_saldi_title.setProperty("role", "section-title")
        lbl_fifo = QLabel("Calcolo su mesi chiusi · valori in ore decimali (3,5 h = 3h 30m)")
        lbl_fifo.setProperty("role", "muted")
        vbox_hdr_title.addWidget(lbl_saldi_title)
        vbox_hdr_title.addWidget(lbl_fifo)

        btn_edit = QPushButton("Modifica Res.AP")
        btn_edit.setObjectName("btn_edit_res")
        btn_edit.setProperty("variant", "secondary")
        btn_edit.setToolTip("Modifica manualmente i residui anno precedente")
        btn_edit.clicked.connect(self.modifica_manuale_residui)

        hbox_hdr.addLayout(vbox_hdr_title)
        hbox_hdr.addStretch()
        hbox_hdr.addWidget(btn_edit)
        vbox_saldi.addLayout(hbox_hdr)

        # KPI Cards affiancate
        hbox_kpi = QHBoxLayout()
        hbox_kpi.setSpacing(12)
        kpi_ferie, self.lbl_kpi_ferie_valore, self.lbl_kpi_ferie_presunto, self.bar_ferie = (
            self._crea_kpi_card("FERIE DISPONIBILI OGGI")
        )
        kpi_par, self.lbl_kpi_par_valore, self.lbl_kpi_par_presunto, self.bar_par = (
            self._crea_kpi_card("PAR DISPONIBILI OGGI")
        )
        hbox_kpi.addWidget(kpi_ferie)
        hbox_kpi.addWidget(kpi_par)
        vbox_saldi.addLayout(hbox_kpi)

        # Banner Toggle Futuri
        frame_futuri = QFrame()
        frame_futuri.setProperty("banner", "true")
        hbox_futuri = QHBoxLayout(frame_futuri)
        hbox_futuri.setContentsMargins(12, 8, 12, 8)
        hbox_futuri.setSpacing(8)

        self.check_includi_futuri = QCheckBox("Includi ferie/PAR futuri (calendario e non)")
        self.check_includi_futuri.setChecked(False)
        self.check_includi_futuri.setToolTip(
            "Se attivo, include nel prospetto le ferie/PAR future pianificate "
            "(a calendario e non a calendario), scalate prima su AP Restante e poi su AC Restante."
        )
        self.check_includi_futuri.stateChanged.connect(self.calcola)

        self.lbl_badge_futuri = QLabel("")
        self.lbl_badge_futuri.setObjectName("lbl_badge_futuri")
        self.lbl_badge_futuri.setVisible(False)

        self.lbl_avviso_residuo = QLabel("")
        self.lbl_avviso_residuo.setObjectName("lbl_avviso_residuo")
        self.lbl_avviso_residuo.setVisible(False)

        hbox_futuri.addWidget(self.check_includi_futuri)
        hbox_futuri.addWidget(self.lbl_badge_futuri)
        hbox_futuri.addWidget(self.lbl_avviso_residuo)
        hbox_futuri.addStretch()
        vbox_saldi.addWidget(frame_futuri)

        # Tabella tecnica 10 colonne
        self.tab_saldi = QTableWidget()
        self.tab_saldi.setObjectName("tab_saldi")
        self.tab_saldi.setColumnCount(10)
        self.tab_saldi.setHorizontalHeader(_SaldiHeaderView(Qt.Orientation.Horizontal, self.tab_saldi))
        self.tab_saldi.setItemDelegate(_SaldiBlockDelegate(self.tab_saldi))
        self.tab_saldi.setHorizontalHeaderLabels([
            "Tipo",
            "Diritto\nannuo",
            "AP\nIniziale",
            "AP\nUsato",
            "AP\nRestante",
            "AC\nMaturato",
            "AC\nUsato",
            "AC\nRestante",
            "Disponibili\noggi",
            "Presunto\nfine anno",
        ])
        header_saldi = self.tab_saldi.horizontalHeader()
        header_saldi.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        for col in range(1, 10):
            header_saldi.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)
        header_saldi.setMinimumSectionSize(62)
        header_saldi.setMinimumHeight(44)
        header_saldi.setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)

        self.tab_saldi.verticalHeader().setVisible(False)
        self.tab_saldi.verticalHeader().setDefaultSectionSize(42)
        self.tab_saldi.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tab_saldi.setFixedHeight(134)
        self.tab_saldi.setAlternatingRowColors(False)
        self.tab_saldi.setShowGrid(False)
        self.tab_saldi.setWordWrap(True)
        self.tab_saldi.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tab_saldi.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tab_saldi.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tab_saldi.setRowCount(2)
        self._imposta_cella_saldi(0, 0, config.TIPO_FERIE, evidenza="tipo")
        self._imposta_cella_saldi(1, 0, config.TIPO_PAR, evidenza="tipo")
        vbox_saldi.addWidget(self.tab_saldi)

        self.lbl_avviso = QLabel("")
        self.lbl_avviso.setObjectName("lbl_avviso")
        self.lbl_avviso.setWordWrap(True)
        self.lbl_avviso.setVisible(False)
        vbox_saldi.addWidget(self.lbl_avviso)

        # Legenda collassabile
        hbox_leg_toggle = QHBoxLayout()
        self.btn_toggle_legenda = QPushButton("Come si leggono i conti ▾")
        self.btn_toggle_legenda.setProperty("variant", "ghost")
        self.btn_toggle_legenda.clicked.connect(self._toggle_legenda)
        hbox_leg_toggle.addWidget(self.btn_toggle_legenda)
        hbox_leg_toggle.addStretch()
        vbox_saldi.addLayout(hbox_leg_toggle)

        self.box_legenda = QFrame()
        self.box_legenda.setObjectName("box_legenda")
        lay_legenda = QVBoxLayout(self.box_legenda)
        lay_legenda.setContentsMargins(12, 8, 12, 8)
        self.lbl_legenda = QLabel(
            "&bull; <b>AP:</b> <code>AP Restante</code> = AP Iniziale &minus; AP Usato<br>"
            "&bull; <b>AC:</b> <code>AC Usato</code> = Ferie/PAR a calendario AC + "
            "eventuali ore scalate su AC dopo esaurimento AP "
            "&nbsp;|&nbsp; <code>AC Restante</code> = AC Maturato &minus; AC Usato<br>"
            "&bull; <b>Totali:</b> <code>Disponibili oggi</code> = AP Restante + AC Restante "
            "&nbsp;|&nbsp; <code>Presunto fine anno</code> = AP Restante + Diritto annuo &minus; AC Usato<br>"
            "&bull; <b>Toggle futuri:</b> se attivo, include ferie/PAR futuri (a calendario e non), "
            "scalati prima su <code>AP Restante</code> e poi su <code>AC Restante</code>."
        )
        self.lbl_legenda.setObjectName("lbl_legenda")
        self.lbl_legenda.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_legenda.setWordWrap(True)
        lay_legenda.addWidget(self.lbl_legenda)
        vbox_saldi.addWidget(self.box_legenda)
        vbox_saldi.addStretch()

        h_layout.addLayout(col_sx, 34)
        h_layout.addWidget(card_saldi, 66)
        self.main_layout.addLayout(h_layout)

    def _toggle_legenda(self) -> None:
        """Espande o comprime il riquadro esplicativo sotto la tabella saldi."""
        visibile = self.box_legenda.isHidden()
        self.box_legenda.setVisible(visibile)
        self.btn_toggle_legenda.setText(
            "Come si leggono i conti ▾" if visibile else "Come si leggono i conti ▸"
        )

    def _popola_ui_da_dm(self) -> None:
        for w in (self.txt_nominativo, self.txt_matricola,
                  self.date_assunzione, self.check_patrono):
            w.blockSignals(True)

        self.txt_nominativo.setText(self.dm.nominativo)
        self.txt_matricola.setText(self.dm.matricola)
        d = QDate.fromString(self.dm.data_assunzione, config.DATE_FORMAT_INTERNAL)
        if d.isValid():
            self.date_assunzione.setDate(d)
        self.check_patrono.setChecked(self.dm.includi_patrono)

        for w in (self.txt_nominativo, self.txt_matricola,
                  self.date_assunzione, self.check_patrono):
            w.blockSignals(False)

        self._aggiorna_combo_anni()
        self.aggiorna_tabella_storico()

        if not self.dm.data_assunzione_impostata and hasattr(self, "lbl_stato_salvataggio"):
            self.lbl_stato_salvataggio.setText("Imposta la data di assunzione")
            theme.imposta_proprieta_dinamica(self.lbl_stato_salvataggio, "state", "dirty")

    def _aggiorna_combo_anni(self) -> None:
        anni = sorted(
            {item["data"].year() for item in self.dm.storico_assenze}
            | {item["data"].year() for item in self.dm.calendario.assenze_collettive_programmate()},
            reverse=True
        )
        self.combo_filtro_anno.blockSignals(True)
        self.combo_filtro_anno.clear()
        self.combo_filtro_anno.addItem("Tutti")
        for a in anni:
            self.combo_filtro_anno.addItem(str(a))
        self.combo_filtro_anno.blockSignals(False)

    def _assenze_effettive_e_programmate(self) -> List[Dict[str, Any]]:
        """Unisce storico reale e calendario collettivo, evitando doppi conteggi."""
        return self.dm.assenze_effettive_e_programmate()

    def _descrivi_assenza(self, item: Dict[str, Any]) -> Tuple[str, str, bool]:
        """Deduce (tipo_display, origine, is_cal) per una riga di storico/calendario.

        Condiviso fra la tabella storico e il report PDF per evitare di duplicare
        la stessa logica di etichettatura in due punti diversi.
        """
        origine = item.get("origine", "Storico")
        is_cal = self.dm.calendario.is_collettivo(item["data"])
        if origine == "Calendario":
            tipo_display = f"{item['tipo']} (Calendario)"
        elif origine == "Programmata":
            tipo_display = f"{item['tipo']} (Programmata)"
        elif is_cal:
            tipo_display = f"{item['tipo']} (Cal)"
        else:
            tipo_display = item["tipo"]
        return tipo_display, origine, is_cal

    def aggiorna_tabella_storico(self) -> None:
        filtro_anno = self.combo_filtro_anno.currentText()
        filtro_tipo = (
            self.combo_filtro_tipo.currentText()
            if hasattr(self, "combo_filtro_tipo") else "Tutti"
        )
        self.tab_storico.setRowCount(0)

        totale_ore = 0.0
        for item in self._assenze_effettive_e_programmate():
            if filtro_anno != "Tutti" and str(item["data"].year()) != filtro_anno:
                continue
            if filtro_tipo != "Tutti" and item.get("tipo") != filtro_tipo:
                continue

            row = self.tab_storico.rowCount()
            self.tab_storico.insertRow(row)

            tipo_display, origine, is_cal = self._descrivi_assenza(item)
            ore_val = float(item["ore"])
            totale_ore += ore_val

            it_data = QTableWidgetItem(item["data"].toString(config.DATE_FORMAT_DISPLAY))
            it_tipo = QTableWidgetItem(tipo_display)
            it_ore = QTableWidgetItem(utils.format_ore_decimali(ore_val))

            if is_cal or origine in ("Calendario", "Programmata"):
                if origine == "Calendario":
                    color = QColor("#fff3cd")
                    foreground = QColor("#92400e")
                elif origine == "Programmata":
                    color = QColor("#e8f7ee")
                    foreground = QColor("#166534")
                else:
                    color = QColor("#eff6ff")
                    foreground = QColor("#1d4ed8")

                it_data.setBackground(color)
                it_tipo.setBackground(color)
                it_ore.setBackground(color)
                font_bold = QFont(it_tipo.font())
                font_bold.setBold(True)
                it_tipo.setFont(font_bold)
                it_tipo.setForeground(foreground)

            self.tab_storico.setItem(row, 0, it_data)
            self.tab_storico.setItem(row, 1, it_tipo)
            self.tab_storico.setItem(row, 2, it_ore)

        if hasattr(self, "lbl_riepilogo_storico"):
            n_righe = self.tab_storico.rowCount()
            etichetta = "riga" if n_righe == 1 else "righe"
            self.lbl_riepilogo_storico.setText(
                f"{n_righe} {etichetta} · {utils.format_ore_decimali(totale_ore)}"
            )

    def _mappa_ore_per_data(self) -> Dict[str, float]:
        """Costruisce una mappa data ISO -> ore gia' inserite (O(n) una sola volta)."""
        mappa: Dict[str, float] = {}
        for a in self.dm.storico_assenze:
            chiave = a["data"].toString(config.DATE_FORMAT_INTERNAL)
            mappa[chiave] = mappa.get(chiave, 0.0) + a["ore"]
        return mappa

    def _verifica_limite_ore(
        self, data_target: QDate, ore_nuove: float,
        mappa_ore: Optional[Dict[str, float]] = None
    ) -> Tuple[bool, float]:
        if mappa_ore is None:
            mappa_ore = self._mappa_ore_per_data()
        ore_p = mappa_ore.get(data_target.toString(config.DATE_FORMAT_INTERNAL), 0.0)
        return (ore_p + ore_nuove <= config.MAX_ORE_GIORNALIERE + 0.001), ore_p

    def aggiungi_assenza(self) -> None:
        """Aggiunge una nuova assenza dopo aver validato i dati."""
        # Validazione nominativo
        if not self.txt_nominativo.text().strip():
            QMessageBox.warning(self, "Errore", "Inserisci il nominativo del dipendente.")
            ui_logger.warning("Tentativo di aggiungere assenza senza nominativo.")
            return

        tipo = self.combo_tipo.currentText()
        ore_input = self.spin_ore.value()
        ore = utils.hhmm_to_decimal(ore_input)

        # Validazione ore
        if ore <= 0:
            QMessageBox.warning(self, "Errore", "Le ore devono essere maggiori di 0.")
            ui_logger.warning(f"Tentativo di aggiungere assenza con ore non valide: {ore}")
            return

        if self.check_periodo.isChecked():
            start, end = self.date_inizio.date(), self.date_fine.date()

            # Validazione date
            if start > end:
                QMessageBox.warning(self, "Errore", "La data di fine deve essere successiva alla data di inizio.")
                ui_logger.warning("Data di fine precedente alla data di inizio.")
                return

            mappa_ore = self._mappa_ore_per_data()
            curr, inseriti = start, 0
            while curr <= end:
                if not utils.is_giorno_festivo(curr):
                    ok, _ = self._verifica_limite_ore(curr, ore, mappa_ore)
                    if ok:
                        self.dm.storico_assenze.append({"data": curr, "tipo": tipo, "ore": ore})
                        chiave = curr.toString(config.DATE_FORMAT_INTERNAL)
                        mappa_ore[chiave] = mappa_ore.get(chiave, 0.0) + ore
                        inseriti += 1
                        ui_logger.info(f"Aggiunta assenza: {curr.toString(config.DATE_FORMAT_DISPLAY)}, {tipo}, {ore}h")
                curr = curr.addDays(1)
            QMessageBox.information(self, "Info", f"Inseriti {inseriti} giorni lavorativi.")
        else:
            data = self.date_inizio.date()

            ok, _ = self._verifica_limite_ore(data, ore)
            if not ok:
                QMessageBox.critical(self, "Errore", f"Superamento limite giornaliero ({config.MAX_ORE_GIORNALIERE}h).")
                ui_logger.warning(f"Superamento limite ore per data {data.toString(config.DATE_FORMAT_DISPLAY)}")
                return
            self.dm.storico_assenze.append({"data": data, "tipo": tipo, "ore": ore})
            ui_logger.info(f"Aggiunta assenza: {data.toString(config.DATE_FORMAT_DISPLAY)}, {tipo}, {ore}h")

        self.dm.storico_assenze.sort(key=lambda x: x["data"])
        self._aggiorna_combo_anni()
        self.aggiorna_tabella_storico()
        self.salva_dati_su_file()
        self.calcola()

    def rimuovi_assenza(self) -> None:
        selected = sorted(
            {idx.row() for idx in self.tab_storico.selectedIndexes()}, reverse=True
        )
        if not selected:
            return
        reply = QMessageBox.question(
            self, "Conferma", "Cancellare le righe selezionate?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            for row in selected:
                i_data = self.tab_storico.item(row, 0)
                i_tipo = self.tab_storico.item(row, 1)
                if i_data and i_tipo:
                    if "(Calendario)" in i_tipo.text():
                        # Le righe generate dal calendario non si cancellano dallo storico:
                        # per rimuoverle bisogna modificare il testo del calendario collettivo.
                        continue
                    d = QDate.fromString(i_data.text(), config.DATE_FORMAT_DISPLAY)
                    t = (i_tipo.text()
                         .replace(" (Cal)", "")
                         .replace(" (Calendario)", "")
                         .replace(" (Programmata)", ""))
                    for i, a in enumerate(self.dm.storico_assenze):
                        if a["data"] == d and a["tipo"] == t:
                            del self.dm.storico_assenze[i]
                            break
            self._aggiorna_combo_anni()
            self.aggiorna_tabella_storico()
            self.salva_dati_su_file()
            self.calcola()

    def calcola(self) -> None:
        """Calcola i saldi usando la logica separata in DataManager."""
        qd = self.date_assunzione.date()
        d_ass = date(qd.year(), qd.month(), qd.day())
        today = date.today()
        includi_patrono = self.check_patrono.isChecked()
        includi_futuri = self.check_includi_futuri.isChecked()

        ui_logger.info("Avvio calcolo saldi...")

        try:
            risultati = self.dm.calcola_saldi(
                d_ass, includi_patrono, oggi=today, includi_futuri=includi_futuri
            )
            self._ultimo_calc_ferie = risultati["ferie"]
            self._ultimo_calc_par = risultati["par"]

            self._aggiorna_riga(0, self._ultimo_calc_ferie, self.bar_ferie, config.TIPO_FERIE)
            self._aggiorna_riga(1, self._ultimo_calc_par, self.bar_par, config.TIPO_PAR)
            self._aggiorna_badge_futuri(includi_futuri)
            self._aggiorna_avviso_residuo(today)

            ui_logger.info("Calcolo saldi completato.")
        except Exception as e:
            ui_logger.error(f"Errore durante il calcolo saldi: {e}")
            QMessageBox.critical(self, "Errore", f"Impossibile calcolare i saldi: {e}")

    def _aggiorna_avviso_residuo(self, oggi: date) -> None:
        """Avvisa se il Residuo AP e' stato riportato dal saldo di fine anno e non ancora confermato da una busta."""
        riportato = self.dm.residuo_ap_riportato(oggi)
        if riportato:
            self.lbl_avviso_residuo.setText(
                f"Residuo AP riportato dal saldo di fine {oggi.year - 1}: importa la busta di gennaio per confermarlo"
            )
        self.lbl_avviso_residuo.setVisible(riportato)

    def _aggiorna_badge_futuri(self, includi_futuri: bool) -> None:
        """Mostra o nasconde il badge informativo quando i futuri sono inclusi."""
        if not includi_futuri:
            self.lbl_badge_futuri.setVisible(False)
            self.lbl_badge_futuri.setText("")
            return
        fut_f = self._ultimo_calc_ferie.get("futuri_inclusi", 0.0)
        fut_p = self._ultimo_calc_par.get("futuri_inclusi", 0.0)
        self.lbl_badge_futuri.setText(
            f"FUTURI INCLUSI (calendario e non): "
            f"Ferie {utils.format_ore_decimali(fut_f)} | PAR {utils.format_ore_decimali(fut_p)}"
        )
        self.lbl_badge_futuri.setVisible(True)

    def _imposta_cella_saldi(self, row: int, col: int, testo: str,
                            evidenza: str = "normale") -> QTableWidgetItem:
        """Crea una cella dei saldi con allineamento, colori per blocco e tooltip coerenti."""
        item = QTableWidgetItem(testo)
        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        item.setToolTip(testo)

        font = QFont(item.font())
        if evidenza == "tipo":
            font.setPointSize(10)
            font.setBold(True)
            item.setFont(font)
            item.setForeground(QColor("#0f172a"))
            item.setBackground(QColor("#edf2f7"))
        elif evidenza == "saldo_ok":
            font.setPointSize(11)
            font.setBold(True)
            item.setFont(font)
            item.setForeground(QColor("#166534"))
            item.setBackground(QColor("#dcfce7"))
        elif evidenza == "saldo_ko":
            font.setPointSize(11)
            font.setBold(True)
            item.setFont(font)
            item.setForeground(QColor("#991b1b"))
            item.setBackground(QColor("#fee2e2"))
        elif evidenza == "presunto":
            font.setPointSize(10)
            font.setBold(True)
            item.setFont(font)
            item.setForeground(QColor("#334155"))
            item.setBackground(QColor("#f1f5f9"))
        elif evidenza == "attenzione":
            font.setPointSize(10)
            font.setBold(True)
            item.setFont(font)
            item.setForeground(QColor("#92400e"))
            item.setBackground(QColor("#fef3c7"))
        else:
            if col in (2, 3, 4):
                item.setBackground(QColor("#fffbeb"))
            elif col in (5, 6, 7):
                item.setBackground(QColor("#eff6ff"))
            else:
                item.setBackground(QColor("#f8fafc"))

        self.tab_saldi.setItem(row, col, item)
        return item

    def _aggiorna_riga(self, row: int, r: Dict[str, float], bar: QProgressBar, tipo: str) -> None:
        """Aggiorna la riga dei saldi, la KPI card e la progress bar con stile semantico."""
        self._imposta_cella_saldi(row, 1, utils.format_ore_decimali(r["diritto"]))

        # Blocco Anno Precedente (AP)
        self._imposta_cella_saldi(row, 2, utils.format_ore_decimali(r.get("res_ap_iniziale", r["res_ap"])))
        ap_scalato_totale = r.get("ap_scalato_totale", 0.0)
        self._imposta_cella_saldi(
            row, 3, utils.format_ore_decimali(ap_scalato_totale),
            evidenza="attenzione" if ap_scalato_totale > 0 else "normale",
        )
        if r["res_ap_netto"] == 0 and r["res_ap"] > 0:
            evidenza_ap = "attenzione"
        elif r["res_ap_netto"] < 0:
            evidenza_ap = "saldo_ko"
        else:
            evidenza_ap = "normale"
        self._imposta_cella_saldi(row, 4, utils.format_ore_decimali(r["res_ap_netto"]), evidenza=evidenza_ap)

        # Blocco Anno Corrente (AC)
        self._imposta_cella_saldi(row, 5, utils.format_ore_decimali(r["maturato"]))
        ac_usato = r.get(
            "ac_usato",
            max(0.0, r["goduto_tot"] - r.get("ap_scalato_anno_corrente", 0.0)),
        )
        self._imposta_cella_saldi(row, 6, utils.format_ore_decimali(ac_usato))
        ac_restante = r.get("ac_restante", r.get("maturato_netto", 0.0))
        evidenza_ac = "saldo_ko" if ac_restante < 0 else "normale"
        self._imposta_cella_saldi(row, 7, utils.format_ore_decimali(ac_restante), evidenza=evidenza_ac)

        # Blocco Totali
        evidenza_saldo = "saldo_ko" if r["saldo"] < 0 else "saldo_ok"
        self._imposta_cella_saldi(row, 8, utils.format_ore_decimali(r["saldo"]), evidenza=evidenza_saldo)

        presunto = r.get("presunto_fine_anno", 0.0)
        evidenza_presunto = "saldo_ko" if presunto < 0 else "presunto"
        self._imposta_cella_saldi(row, 9, utils.format_ore_decimali(presunto), evidenza=evidenza_presunto)

        totale = max(r["res_ap"] + r["diritto"], 1.0)
        saldo = max(r["saldo"], 0.0)
        percentuale = min(max(saldo / totale, 0.0), 1.0)

        stato_bar = "danger" if r["saldo"] < 0 else ("warn" if percentuale < 0.25 else "ok")
        bar.setRange(0, 1000)
        bar.setValue(int(percentuale * 1000))
        bar.setFormat(f"{utils.format_ore_decimali(r['saldo'])} disponibili")
        theme.imposta_proprieta_dinamica(bar, "state", stato_bar)

        # Aggiorna KPI card associata
        lbl_val = self.lbl_kpi_ferie_valore if tipo == config.TIPO_FERIE else self.lbl_kpi_par_valore
        lbl_pres = self.lbl_kpi_ferie_presunto if tipo == config.TIPO_FERIE else self.lbl_kpi_par_presunto
        lbl_val.setText(utils.format_ore_decimali(r["saldo"]))
        lbl_pres.setText(f"Fine anno: {utils.format_ore_decimali(presunto)}")
        theme.imposta_proprieta_dinamica(lbl_val, "state", "danger" if r["saldo"] < 0 else "ok")

        if r["saldo"] < 0:
            self.lbl_avviso.setText(
                f"Attenzione: saldo {tipo} negativo ({utils.format_ore_decimali(r['saldo'])})!"
            )
            self.lbl_avviso.setVisible(True)
        elif self._ultimo_calc_ferie.get("saldo", 0) >= 0 and self._ultimo_calc_par.get("saldo", 0) >= 0:
            self.lbl_avviso.setText("")
            self.lbl_avviso.setVisible(False)

    def importa_busta_paga(self) -> None:
        """Importa buste paga con gestione errori, logging e progress bar."""
        if not HAS_PYPDF:
            ui_logger.error("Tentativo di importare PDF senza pypdf installato.")
            QMessageBox.critical(self, "Errore", "Libreria 'pypdf' mancante.\nInstalla con: pip install pypdf")
            return

        if self._import_worker is not None:
            return

        file_paths, _ = QFileDialog.getOpenFileNames(self, "Seleziona PDF", "", "PDF Files (*.pdf);;Text Files (*.txt)")
        if not file_paths:
            return

        progress = QProgressDialog("Elaborazione file...", "Annulla", 0, len(file_paths), self)
        progress.setWindowTitle("Importazione Buste Paga")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.show()

        worker = _ImportWorker(self.parser, file_paths, self)
        progress.canceled.connect(worker.annulla)
        worker.progresso.connect(
            lambda i, nome: (progress.setValue(i),
                             progress.setLabelText(f"Elaborazione file {i + 1}/{len(file_paths)}: {nome}"))
        )
        worker.file_letto.connect(self._on_busta_letta)
        worker.errore.connect(self._on_busta_errore)
        worker.finito.connect(self._on_import_finito, Qt.ConnectionType.QueuedConnection)

        self._import_progress = progress
        self._import_esito = {"file": 0, "assenze": 0, "errori": [], "avvisi": []}
        self._import_worker = worker
        worker.avvia()

    def _on_busta_letta(self, percorso: str, dati: Dict[str, Any]) -> None:
        """Unisce nel database i dati di una busta letta dal worker (main thread)."""
        nome = os.path.basename(percorso)
        aggiunte, avvisi = self.dm.importa_dati_busta(dati)
        if dati.get("mese") and dati.get("anno"):
            self.mese_busta = dati["mese_str"]
            self.anno_busta = dati["anno"]
        self._import_esito["file"] += 1
        self._import_esito["assenze"] += aggiunte
        self._import_esito["avvisi"] += [f"{nome}: {a}" for a in avvisi]
        ui_logger.info(f"Busta {nome}: {aggiunte} nuove assenze, avvisi: {avvisi}")

    def _on_busta_errore(self, percorso: str, messaggio: str) -> None:
        self._import_esito["errori"].append(os.path.basename(percorso))

    def _on_import_finito(self) -> None:
        """Fine dell'importazione: aggiorna la UI e riassume l'esito, avvisi compresi."""
        if self._import_progress is not None:
            self._import_progress.close()
            self._import_progress = None
        if self._import_worker is not None:
            self._import_worker.ferma()
            self._import_worker = None

        esito = self._import_esito
        if esito["file"] > 0:
            self._aggiorna_combo_anni()
            self.aggiorna_tabella_storico()
            self.salva_dati_su_file()
            self.calcola()

            msg = f"Elaborati {esito['file']} file. {esito['assenze']} nuove assenze."
            if esito["avvisi"]:
                msg += "\n\nAttenzione:\n" + "\n".join(esito["avvisi"])
            if esito["errori"]:
                msg += f"\n\nErrore su: {', '.join(esito['errori'])}"
            QMessageBox.information(self, "Importazione", msg)
        elif esito["errori"]:
            QMessageBox.critical(
                self, "Errore", f"Nessun file elaborato correttamente.\nErrori su: {', '.join(esito['errori'])}"
            )

    def modifica_manuale_residui(self) -> None:
        """Modifica a mano i residui AP, intesi all'1/1 dell'anno corrente (partendo dai valori oggi in uso)."""
        qd = self.date_assunzione.date()
        res_f, res_p = self.dm.res_ap_a_inizio_anno(
            date.today().year, date(qd.year(), qd.month(), qd.day()), self.check_patrono.isChecked()
        )
        val_f, ok1 = QInputDialog.getDouble(
            self, "Modifica Ferie Res.AP", "Residuo Anno Prec. Ferie all'1/1 (HH,MM):",
            utils.decimal_to_hhmm(res_f), -1000, 3000, 2
        )
        if ok1:
            res_f = utils.hhmm_to_decimal(val_f)

        val_p, ok2 = QInputDialog.getDouble(
            self, "Modifica PAR Res.AP", "Residuo Anno Prec. PAR all'1/1 (HH,MM):",
            utils.decimal_to_hhmm(res_p), -1000, 3000, 2
        )
        if ok2:
            res_p = utils.hhmm_to_decimal(val_p)

        if ok1 or ok2:
            self.dm.res_ap_ferie, self.dm.res_ap_par = res_f, res_p
            # Valore manuale = residuo all'1/1 dell'anno corrente; qualsiasi busta di quest'anno lo puo' sostituire.
            self.dm.res_ap_periodo = (date.today().year, 0)
            self.cancella_cache_e_ricalcola()

    def toggle_periodo(self) -> None:
        self.date_fine.setEnabled(self.check_periodo.isChecked())

    def toggle_giorno_intero(self) -> None:
        checked = self.check_giorno_intero.isChecked()
        if checked:
            self.spin_ore.setValue(8.0)
        self.spin_ore.setEnabled(not checked)

    def azione_salva_manuale(self) -> None:
        if self.salva_dati_su_file(interattivo=True):
            QMessageBox.information(self, "Salvataggio", "Dati salvati correttamente.")

    def cancella_cache_e_ricalcola(self) -> None:
        self.salva_dati_su_file()
        self.calcola()

    def _programma_salvataggio(self) -> None:
        """Ritarda il salvataggio di 800ms dall'ultimo tasto: evita una scrittura
        su disco (e un PBKDF2 a 480k iterazioni se cifrato) per ogni carattere."""
        if hasattr(self, "lbl_stato_salvataggio"):
            self.lbl_stato_salvataggio.setText("Modifiche non salvate")
            theme.imposta_proprieta_dinamica(self.lbl_stato_salvataggio, "state", "dirty")
        self._timer_salvataggio.start()

    def _segnala_non_salvato(self, titolo: str, testo: str, interattivo: bool) -> None:
        """Salvataggio non eseguito per un motivo dell'utente: dialogo solo se richiesto, altrimenti solo etichetta."""
        ui_logger.warning(f"Salvataggio non eseguito: {testo}")
        if hasattr(self, "lbl_stato_salvataggio"):
            self.lbl_stato_salvataggio.setText("Non salvato")
            theme.imposta_proprieta_dinamica(self.lbl_stato_salvataggio, "state", "dirty")
        if interattivo:
            QMessageBox.warning(self, titolo, testo)

    def salva_dati_su_file(self, interattivo: bool = False) -> bool:
        """Salva i dati su file con validazione e logging.

        Con interattivo=False (default: autosalvataggio e salvataggi impliciti) i problemi di
        validazione non aprono dialoghi, ma segnano lo stato "Non salvato".
        """
        if self.dm.salvataggio_bloccato:
            self._segnala_non_salvato("Salvataggio disattivato", self.dm.salvataggio_bloccato, interattivo)
            return False

        nominativo = self.txt_nominativo.text().strip()
        if not nominativo:
            self._segnala_non_salvato("Errore", "Inserisci il nominativo del dipendente.", interattivo)
            return False

        if not self.dm.data_assunzione_impostata:
            self._segnala_non_salvato(
                "Data di assunzione",
                "Imposta la data di assunzione: quella mostrata è solo un valore provvisorio.",
                interattivo,
            )
            return False

        success, err = self.dm.salva(
            nominativo=nominativo,
            matricola=self.txt_matricola.text(),
            data_assunzione_str=self.date_assunzione.date().toString(config.DATE_FORMAT_INTERNAL),
            includi_patrono=self.check_patrono.isChecked()
        )
        if not success:
            ui_logger.error(f"Errore salvataggio dati: {err}")
            QMessageBox.critical(self, "Errore salvataggio", f"Impossibile salvare:\n{err}")
            return False

        if hasattr(self, "lbl_stato_salvataggio"):
            self.lbl_stato_salvataggio.setText("Salvato")
            theme.imposta_proprieta_dinamica(self.lbl_stato_salvataggio, "state", "saved")
        ui_logger.info("Dati salvati correttamente.")
        return True

    def esporta_csv(self) -> None:
        nome = f"Storico_{self.dm.nominativo or 'dipendente'}.csv".replace(" ", "_")
        path, _ = QFileDialog.getSaveFileName(self, "Salva CSV", nome, "CSV (*.csv)")
        if path and self.dm.esporta_csv(path):
            QMessageBox.information(self, "Esportazione CSV", f"File salvato:\n{path}")
        elif path:
            QMessageBox.critical(self, "Errore", "Impossibile salvare il CSV.")

    def stampa_report(self) -> None:
        if not self.txt_nominativo.text().strip():
            QMessageBox.warning(self, "Dati mancanti", "Inserisci il nome del dipendente.")
            return

        nome_default = f"Riepilogo_completo_{self.mese_busta}_{self.anno_busta}.pdf"
        file_path, _ = QFileDialog.getSaveFileName(self, "Salva Report PDF", nome_default, "PDF Files (*.pdf)")
        if not file_path:
            return

        righe_storico = []
        for item in self._assenze_effettive_e_programmate():
            tipo_display, origine, _ = self._descrivi_assenza(item)
            righe_storico.append((
                item["data"].toString(config.DATE_FORMAT_DISPLAY),
                tipo_display,
                utils.format_ore_decimali(float(item["ore"])),
                origine,
            ))

        html_doc = report.build_report_html(
            app_version=config.APP_VERSION,
            dipendente=self.txt_nominativo.text(),
            matricola=self.txt_matricola.text(),
            data_assunzione_display=self.date_assunzione.text(),
            risultato_ferie=self._ultimo_calc_ferie,
            risultato_par=self._ultimo_calc_par,
            righe_storico=righe_storico,
            includi_futuri=self.check_includi_futuri.isChecked(),
        )

        printer = QPrinter(QPrinter.PrinterMode.ScreenResolution)
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(file_path)
        doc = QTextDocument()
        doc.setHtml(html_doc)
        doc.print_(printer)
        QMessageBox.information(self, "Esportazione PDF", f"PDF salvato:\n{file_path}")

    def mostra_info(self) -> None:
        """Visualizza le informazioni sull'autore e sulla versione come richiesto."""
        QMessageBox.about(
            self,
            "Informazioni",
            "<b>Gestione Ferie/PAR</b><br>"
            f"Versione: {config.APP_VERSION}<br>"
            "Autore: <b>Enrico Martini</b><br><br>"
            "Software per il calcolo e la gestione delle ferie e permessi.<br>"
            "Programma redatto per i dipendenti Breton."
        )

    def mostra_guida(self) -> None:
        """Mostra la guida utente completa con tutte le funzionalità del programma."""
        dlg = QDialog(self)
        dlg.setWindowTitle("Guida Utente - Gestione Ferie/PAR")
        dlg.resize(700, 600)
        lay = QVBoxLayout(dlg)
        tb = QTextBrowser()
        tb.setHtml(report.build_guida_html(config.APP_VERSION))
        tb.setOpenExternalLinks(True)  # Permette di aprire link esterni
        lay.addWidget(tb)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(dlg.accept)
        lay.addWidget(bb)
        dlg.exec()
