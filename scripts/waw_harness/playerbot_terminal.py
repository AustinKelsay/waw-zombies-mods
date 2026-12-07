"""Conservative GAME OVER title detection for the observer, not the Player.

The 3px grid below is a luminance-stroke exemplar of the stock title in the
retained 1280x720 #225 client frame 1134. Compare local foreground/background
contrast independently across both words, rather than matching scenery or
depending on the round count or a pilot's description. Unknown render layouts
are not recognized. This is not general OCR or a standalone death witness.
"""
from __future__ import annotations

import math

_TITLE = (
    ".....#####.......#......##.......##...#######.........#####....##......##.#######..#######...",
    "...##...........###.....###......##...##.............##...###...##.....#..##.......##...###..",
    "...#............#.#.....###.....###...##............##.....###..##....##..##.......##....##..",
    "..##............#.##....#.##....###...##...........##.......##..##....#...##.......##....##..",
    "..##...........#..##....#.##...#.##...######.......##.......##...##..##...######...##...##...",
    "..##.....##....#...##...#..##..#..#...###..........##.......##...##..#....###......######....",
    "..##.....##...#######...#..##.#...#...##...........##.......##....#..#....##.......##..##....",
    "..##.....##..##....##...#...###...#...##............##......##....###.....##.......##...##...",
    "...##....##..##.....##..#...##....#...##.............##...###.....###.....##.......##...##...",
    ".....#####...#......##..#....#....#...#######.........#####........#......#######..##....###.",
)


def game_over_title(image):
    if image.width * 9 != image.height * 16 or image.width < 640:
        return False
    for left, right in ((0, 46), (50, 93)):
        values, expected = [], []
        for row, pattern in enumerate(_TITLE):
            for col in range(left, right):
                x = round((502 + col*3)*image.width/1280)
                y = round((331 + row*3)*image.height/720)
                values.append(sum(image.pixel(x, y)[:3])/3)
                expected.append(pattern[col] == "#")
        mean = sum(values)/len(values)
        target = sum(expected)/len(expected)
        contrast = (sum(v for v, on in zip(values, expected) if on)/sum(expected)
                    - sum(v for v, on in zip(values, expected) if not on)/(len(expected)-sum(expected)))
        norm = math.sqrt(sum((v-mean)**2 for v in values)*sum((on-target)**2 for on in expected))
        correlation = sum((v-mean)*(on-target) for v, on in zip(values, expected))/norm if norm else 0
        if contrast < 20 or correlation < .60:
            return False
    return True
