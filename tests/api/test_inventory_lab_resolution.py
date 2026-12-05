from pathlib import Path

import pytest

from netlab.lab import _main as lab_cli_main
from netlab.lab import resolve_lab_for_inventory
from scripts import apply_with_rollback


def _make_labs(tmp_path: Path) -> Path:
    labs_dir = tmp_path / "labs"
    for name in ("sample", "branch"):
        d = labs_dir / name
        d.mkdir(parents=True)
        (d / "hosts.yml").write_text("---\nall:\n  children: {}\n", encoding="utf-8")
    return labs_dir


def test_inventory_netlab_lab_and_override(tmp_path: Path) -> None:
    labs_dir = _make_labs(tmp_path)
    ext_inv = tmp_path / "devices.yml"
    ext_inv.write_text(
        "---\nall:\n  vars:\n    netlab_lab: branch\n  children: {}\n",
        encoding="utf-8",
    )

    assert resolve_lab_for_inventory(ext_inv, labs_dir=labs_dir) == "branch"
    assert resolve_lab_for_inventory(ext_inv, lab="sample", labs_dir=labs_dir) == "sample"
    assert (
        resolve_lab_for_inventory(labs_dir / "branch" / "hosts.yml", labs_dir=labs_dir) == "branch"
    )


def test_external_inventory_without_netlab_lab_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    labs_dir = _make_labs(tmp_path)
    ext_inv = tmp_path / "devices.yml"
    ext_inv.write_text("---\nall:\n  children: {}\n", encoding="utf-8")

    with pytest.raises(ValueError, match="netlab_lab"):
        resolve_lab_for_inventory(ext_inv, labs_dir=labs_dir)

    rc = apply_with_rollback.main(["--inventory", str(ext_inv)])
    assert rc == 1
    assert "netlab_lab" in capsys.readouterr().err


def test_unknown_lab_in_inventory_or_cli_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    labs_dir = _make_labs(tmp_path)
    ext_inv = tmp_path / "devices.yml"
    ext_inv.write_text(
        "---\nall:\n  vars:\n    netlab_lab: missing\n  children: {}\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="does not exist"):
        resolve_lab_for_inventory(ext_inv, labs_dir=labs_dir)
    with pytest.raises(ValueError, match="does not exist"):
        resolve_lab_for_inventory(ext_inv, lab="../labs/sample", labs_dir=labs_dir)

    rc = lab_cli_main(["--inventory", "inventory/devices.example.yml"])
    assert rc == 0
    assert capsys.readouterr().out.strip() == "sample"
