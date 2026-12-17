"""Tests for edi2zotero.cli: settings from flags and config file."""

from __future__ import annotations

from edi2zotero import cli
from edi2zotero import core


def test_missing_scope_is_reported(capsys):
    rc = cli.main(["--library-id", "1", "--library-type", "group", "--api-key", "k"])
    assert rc == 2
    assert "--scope" in capsys.readouterr().err


def test_missing_config_file(capsys, tmp_path):
    assert cli.main(["--config", str(tmp_path / "nope.ini")]) == 2
    assert "Could not read config file" in capsys.readouterr().err


def test_flags_override_config_and_build_config(monkeypatch, tmp_path):
    p = tmp_path / "c.ini"
    p.write_text("[Zotero]\nlibrary_id = 9\nlibrary_type = group\napi_key = x\n"
                 "[EDI]\nscope = knb-lter-xyz\ncollection_key = CFG\nprotect_note_prefix = Source DB\n")
    seen = {}

    def fake_run(cfg, progress_callback=print):
        seen["cfg"] = cfg
        return core.Plan()

    monkeypatch.setattr(cli, "run", fake_run)
    assert cli.main(["--config", str(p), "--library-id", "77", "--collection-name", "EDI", "--live"]) == 0
    cfg = seen["cfg"]
    assert cfg.library_id == "77" and cfg.scope == "knb-lter-xyz"
    assert cfg.collection_name == "EDI" and cfg.collection_key is None  # a CLI name beats a config key
    assert cfg.protect_note_prefix == "Source DB"
    assert cfg.dry_run is False


def test_errors_in_plan_give_exit_code_1(monkeypatch):
    monkeypatch.setattr(cli, "run", lambda cfg, progress_callback=print: core.Plan(actions=[core.Action("error")]))
    args = ["--library-id", "1", "--library-type", "group", "--api-key", "k", "--scope", "edi"]
    assert cli.main(args) == 1
