from timr.cli import main


def test_cli_start_stop_list(root, capsys):
    assert main(["--root", str(root), "start", "-u", "Thad", "THF/SSACT",
                 "reviewed", "the", "lease"]) == 0
    assert "Thad started Thad.md:1: THF/SSACT - reviewed the lease" in capsys.readouterr().out
    assert main(["--root", str(root), "stop", "-u", "Thad"]) == 0
    assert "Thad stopped Thad.md:1" in capsys.readouterr().out
    assert main(["--root", str(root), "list", "-u", "Thad"]) == 0
    out = capsys.readouterr().out
    assert "THF/SSACT" in out and "TOTAL" in out and "--- Thad ---" in out


def test_cli_user_before_or_after_command(root, capsys):
    assert main(["--root", str(root), "-u", "Noah", "start", "SC", "safety"]) == 0
    assert "Noah started Noah.md:1" in capsys.readouterr().out
    assert main(["--root", str(root), "stop", "--user", "Noah"]) == 0
    capsys.readouterr()
    assert main(["--root", str(root), "status", "-u", "Noah"]) == 0
    assert "no timer running for Noah" in capsys.readouterr().out


def test_cli_status_while_running(root, capsys):
    assert main(["--root", str(root), "start", "-u", "Thad", "THF", "work"]) == 0
    capsys.readouterr()
    assert main(["--root", str(root), "status", "-u", "Thad"]) == 0
    assert "Thad running Thad.md:1: THF - work" in capsys.readouterr().out


def test_cli_backdated_and_bill(root, capsys):
    assert main(["--root", str(root), "add", "-u", "Thad", "THF", "manual entry",
                 "--start", "2020-01-01 09:00", "--end", "2020-01-01 10:00"]) == 0
    capsys.readouterr()
    assert main(["--root", str(root), "bill", "-u", "Thad", "Thad.md:1"]) == 0
    assert "billed" in capsys.readouterr().out
    assert main(["--root", str(root), "people"]) == 0
    assert capsys.readouterr().out.split() == ["Noah", "Thad"]


def test_cli_lint_and_errors(root, capsys):
    (root / "Thad.md").write_text("@2026-12-02 09:00-99:00 THF - broken\n", encoding="utf-8")
    assert main(["--root", str(root), "lint"]) == 1
    assert "Thad.md:1 bad-time" in capsys.readouterr().out
    assert main(["--root", str(root), "bill", "-u", "Thad", "Thad.md:99"]) == 1
    assert "no line 99" in capsys.readouterr().err
