"""
Configurazione globale per pytest: PyQt6 reale (piattaforma offscreen) e dati isolati in cartella temporanea.
"""

import os
import sys
from datetime import date

# Deve essere impostato prima di creare qualsiasi QApplication (CI/Linux senza display)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402
from PyQt6.QtCore import QDate  # noqa: E402

import config  # noqa: E402


@pytest.fixture(autouse=True)
def dati_isolati(tmp_path, monkeypatch):
    """Nessun test deve leggere o scrivere il database reale dell'utente."""
    monkeypatch.setattr(config, "FILE_DATI", str(tmp_path / "dati_ferie_par.json"))
    monkeypatch.setattr(config, "FILE_BACKUP", str(tmp_path / "dati_ferie_par.bak"))


@pytest.fixture
def sample_date():
    """Restituisce una data di esempio."""
    return date(2023, 6, 15)


@pytest.fixture
def sample_assunzione():
    """Restituisce una data di assunzione di esempio."""
    return date(2018, 1, 1)


@pytest.fixture
def sample_ore_zucchetti():
    """Restituisce esempi di stringhe ore da Zucchetti."""
    return [
        "8,00",   # 8 ore
        "3,30",   # 3.5 ore
        "4,50",   # 4.833... ore
        "0,50",   # 0.833... ore
    ]


@pytest.fixture
def sample_assenze():
    """Restituisce un esempio di storico assenze."""
    return [
        {"data": QDate(2023, 1, 10), "tipo": "FERIE", "ore": 8.0},
        {"data": QDate(2023, 1, 15), "tipo": "PAR", "ore": 4.0},
        {"data": QDate(2023, 2, 20), "tipo": "FERIE", "ore": 8.0},
    ]
