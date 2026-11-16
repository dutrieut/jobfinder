"""The jobfinder logo: a pixel font drawn with half-block characters.

Each character cell holds two pixels, one above the other (" ", "▀", "▄", "█"),
so a letter 7 pixels high takes 4 lines and one 5 pixels high takes 3.
"""

WORD = "JOBFINDER"
TAGLINE = "watch the job boards, keep what fits"

# 3x5 pixels (4 wide for the N, to tell it from an H): the header of the TUI
_FONT_SMALL = {
    "J": ["..#", "..#", "..#", "#.#", "##."],
    "O": ["###", "#.#", "#.#", "#.#", "###"],
    "B": ["##.", "#.#", "##.", "#.#", "##."],
    "F": ["###", "#..", "##.", "#..", "#.."],
    "I": ["###", ".#.", ".#.", ".#.", "###"],
    "N": ["#..#", "##.#", "#.##", "#..#", "#..#"],
    "D": ["##.", "#.#", "#.#", "#.#", "##."],
    "E": ["###", "#..", "##.", "#..", "###"],
    "R": ["##.", "#.#", "##.", "#.#", "#.#"],
}
_HALF_BLOCKS = {(0, 0): " ", (1, 0): "▀", (0, 1): "▄", (1, 1): "█"}


def _draw(font: dict[str, list[str]]) -> list[str]:
    """The word in the font, two pixel rows per line of text."""
    pixels = [
        " ".join(font[letter][row] for letter in WORD) for row in range(len(font["J"]))
    ]
    if len(pixels) % 2:
        pixels.append("." * len(pixels[0]))
    return [
        "".join(
            _HALF_BLOCKS[(top == "#", bottom == "#")]
            for top, bottom in zip(upper, lower, strict=True)
        ).rstrip()
        for upper, lower in zip(pixels[::2], pixels[1::2], strict=True)
    ]


LOGO_SMALL_LINES = _draw(_FONT_SMALL)  # 3 lines, 36 columns
LOGO_SMALL = "\n".join(LOGO_SMALL_LINES)
