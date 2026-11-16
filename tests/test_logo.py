from jobfinder import cli, logo


def test_the_small_logo_is_three_lines_that_fit_a_terminal():
    assert len(logo.LOGO_SMALL_LINES) == 3
    assert max(len(line) for line in logo.LOGO_SMALL_LINES) <= 40
    assert all(line == line.rstrip() for line in logo.LOGO_SMALL_LINES)


def test_the_small_logo_text_is_its_lines_joined():
    assert "\n".join(logo.LOGO_SMALL_LINES) == logo.LOGO_SMALL


def test_every_letter_is_a_rectangle_of_pixels():
    font = logo._FONT_SMALL

    assert set(font) == set(logo.WORD)
    for letter, rows in font.items():
        assert len(rows) == 5, letter
        assert len({len(row) for row in rows}) == 1, letter
        assert set("".join(rows)) <= {"#", "."}, letter


def test_the_logo_is_made_of_half_blocks_only():
    assert set("".join(logo.LOGO_SMALL_LINES)) <= set(" ▀▄█")


def test_the_command_without_subcommand_shows_the_help(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["jobfinder"])

    cli.main()

    assert "usage: jobfinder" in capsys.readouterr().out
