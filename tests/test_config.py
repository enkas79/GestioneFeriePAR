"""
Test per il modulo config.py (modalità portatile e risoluzione risorse).
"""

import pathlib
import sys
from unittest.mock import patch

import config


class TestPortableMode:
    """Test per is_portable_mode e _get_base_dir."""

    def test_default_non_portatile(self, tmp_path):
        """Senza marker, cartella data, flag o env var la modalità è standard."""
        assert config.is_portable_mode(app_dir=tmp_path, argv=["main.py"], env={}) is False

    def test_marker_portable_txt(self, tmp_path):
        """La presenza di portable.txt attiva la modalità portatile."""
        (tmp_path / "portable.txt").write_text("portable", encoding="utf-8")
        assert config.is_portable_mode(app_dir=tmp_path, argv=["main.py"], env={}) is True
        assert config._get_base_dir(app_dir=tmp_path, portable=True) == tmp_path / "data"

    def test_marker_dot_portable(self, tmp_path):
        """La presenza di .portable attiva la modalità portatile."""
        (tmp_path / ".portable").write_text("", encoding="utf-8")
        assert config.is_portable_mode(app_dir=tmp_path, argv=["main.py"], env={}) is True

    def test_cartella_data_esistente(self, tmp_path):
        """La presenza della sottocartella data/ attiva la modalità portatile."""
        (tmp_path / "data").mkdir()
        assert config.is_portable_mode(app_dir=tmp_path, argv=["main.py"], env={}) is True

    def test_flag_cli_portable(self, tmp_path):
        """Il flag --portable attiva la modalità portatile."""
        assert config.is_portable_mode(app_dir=tmp_path, argv=["main.py", "--portable"], env={}) is True

    def test_env_fepar_portable(self, tmp_path):
        """La variabile d'ambiente FEPAR_PORTABLE attiva la modalità portatile."""
        for val in ("1", "true", "YES"):
            assert config.is_portable_mode(
                app_dir=tmp_path,
                argv=["main.py"],
                env={"FEPAR_PORTABLE": val},
            ) is True
        assert config.is_portable_mode(
            app_dir=tmp_path,
            argv=["main.py"],
            env={"FEPAR_PORTABLE": "0"},
        ) is False


class TestResourceBase:
    """Test per _resource_base e _get_app_dir."""

    def test_resource_base_frozen_meipass(self, tmp_path):
        """In modalità frozen risolve _resource_base da sys._MEIPASS e _get_app_dir dall'exe."""
        exe_dir = tmp_path / "app"
        meipass_dir = exe_dir / "_internal"
        exe_dir.mkdir()
        meipass_dir.mkdir()
        fake_exe = exe_dir / "GestioneFeriePAR.exe"
        fake_exe.write_text("", encoding="utf-8")

        with (
            patch.object(sys, "frozen", True, create=True),
            patch.object(sys, "executable", str(fake_exe)),
            patch.object(sys, "_MEIPASS", str(meipass_dir), create=True),
        ):
            assert config._get_app_dir() == pathlib.Path(fake_exe).resolve().parent
            assert config._resource_base() == str(meipass_dir)
