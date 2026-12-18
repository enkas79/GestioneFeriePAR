"""
Dialoghi secondari della UI, separati dalla finestra principale (ui.py)
per isolarne il ciclo di vita e semplificarne il testing.
"""

from typing import Callable

from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
)

import config
import theme
from models import CalendarManager


class CalendarioCollettivoDialog(QDialog):
    """Dialogo "Imposta Giorni Collettivi": permette di incollare il testo della mail
    aziendale e di farlo analizzare per estrarre le date di chiusura collettiva."""

    def __init__(self, parent, testo_iniziale: str, on_analizza: Callable[[str], int]):
        """
        Args:
            parent: finestra proprietaria del dialogo.
            testo_iniziale: testo mail già salvato in precedenza (se presente).
            on_analizza: callback invocata con il testo incollato dall'utente;
                deve analizzarlo, salvarlo, e restituire il numero di date trovate.
        """
        super().__init__(parent)
        self._on_analizza = on_analizza

        self.setWindowTitle("Imposta Giorni Collettivi")
        self.resize(650, 460)
        theme.applica_tema(self)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(12)

        lbl_titolo = QLabel("Calendario chiusure aziendali")
        lbl_titolo.setProperty("role", "section-title")
        lay.addWidget(lbl_titolo)

        lbl_desc = QLabel(
            "Incolla qui il testo della mail aziendale. "
            "Il sistema riconosce automaticamente date singole, intervalli e tipi FERIE / PAR."
        )
        lbl_desc.setProperty("role", "muted")
        lbl_desc.setWordWrap(True)
        lay.addWidget(lbl_desc)

        self.txt_edit = QTextEdit()
        self.txt_edit.setPlaceholderText(
            "Esempio:\nFerie collettive dal 10 al 14 agosto 2026\nPAR collettivi il 24 dicembre 2026"
        )
        self.txt_edit.setPlainText(testo_iniziale)
        lay.addWidget(self.txt_edit)

        hbox_btn = QHBoxLayout()
        hbox_btn.setSpacing(8)
        hbox_btn.addStretch()

        btn_annulla = QPushButton("Annulla")
        btn_annulla.setProperty("variant", "secondary")
        btn_annulla.clicked.connect(self.reject)

        btn_salva = QPushButton("Analizza e Salva Date")
        btn_salva.setProperty("variant", "primary")
        btn_salva.clicked.connect(self._on_salva)

        hbox_btn.addWidget(btn_annulla)
        hbox_btn.addWidget(btn_salva)
        lay.addLayout(hbox_btn)

    def _on_salva(self) -> None:
        testo = self.txt_edit.toPlainText()

        # Anteprima: il parser lavora su testo libero, quindi l'utente conferma le date prima del salvataggio.
        anteprima = CalendarManager()
        anteprima.aggiorna_da_testo(testo)
        trovate = anteprima.assenze_collettive_programmate()

        box = QMessageBox(self)
        box.setWindowTitle("Conferma date riconosciute")
        if trovate:
            box.setText(f"Riconosciute {len(trovate)} date lavorative. Controlla l'elenco e conferma.")
            box.setDetailedText("\n".join(
                f"{r['data'].toString(config.DATE_FORMAT_DISPLAY)}  {r['tipo']}" for r in trovate
            ))
        else:
            box.setText("Nessuna data riconosciuta: il calendario collettivo verra' svuotato.")
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        if box.exec() != QMessageBox.StandardButton.Yes:
            return

        date_trovate = self._on_analizza(testo)
        QMessageBox.information(
            self, "Analisi Completata",
            f"Aggiunte {date_trovate} date valide al Calendario Collettivo.\n"
            "Le date del calendario vengono scalate automaticamente dai saldi come giornate intere da 8h."
        )
        self.accept()
