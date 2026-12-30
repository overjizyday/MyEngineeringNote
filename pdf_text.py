"""Recover selectable PDF words without guessing Korean vocabulary."""
import pymupdf as fitz


def _has_word_gap(left, right):
    """A visible gap inside a MuPDF word, excluding tight styled runs."""
    x0, y0, x1, y1 = left[:4]
    a0, b0, a1, b1 = right[:4]
    height = min(y1 - y0, b1 - b0)
    overlap = min(y1, b1) - max(y0, b0)
    # Word fragments on a horizontal baseline. Use a relative threshold
    # because PDF font sizes vary; leave overlapping/near-touching spans intact.
    return height > 0 and overlap >= height * .5 and a0 - x1 >= height * .12


def _same_visual_row(left, right):
    """Keep separately positioned pieces of the same horizontal row together."""
    x0, y0, x1, y1 = left[:4]
    a0, b0, a1, b1 = right[:4]
    height = min(y1 - y0, b1 - b0)
    overlap = min(y1, b1) - max(y0, b0)
    # A separate text block on the same baseline (e.g. a table cell) is
    # not a visible line break. Require forward horizontal progression.
    return height > 0 and overlap >= height * .6 and a0 >= x1 - height * .2


def selectable_word_runs(page):
    """Return (bbox, text, visual line number) in the PDF's normal reading order.

    Some slide generators position each Korean word separately, without an
    explicit space. MuPDF merges these runs into a single 'word'. Preserving
    source spans exposes the hidden boundaries; only split an otherwise
    merged word if the original glyph boxes show meaningful separation.
    """
    normal = page.get_text('words')
    if not normal:
        return []
    # The ordinary extraction preserves logical line identifiers. Assign
    # these before recovering spaces: preserve-spans may split a single line.
    numbered = []
    line = 0
    for i, word in enumerate(normal):
        if i:
            previous = normal[i-1]
            if word[5:7] != previous[5:7] and not _same_visual_row(previous, word):
                line += 1
        numbered.append((word, line))
    fallback = [(word[:4], word[4], line) for word, line in numbered]
    spans = page.get_text('words', flags=fitz.TEXTFLAGS_WORDS | fitz.TEXT_PRESERVE_SPANS)
    result = []
    index = 0
    for word, line in numbered:
        fragments = []
        text = ''
        while len(text) < len(word[4]) and index < len(spans):
            fragment = spans[index]
            text += fragment[4]
            fragments.append(fragment)
            index += 1
            if not word[4].startswith(text):
                break
        # Don't change extraction order or drop text if the PDF's two passes
        # use different word boundaries (e.g. unusual font/reading direction).
        if text != word[4]:
            return fallback
        part = fragments[0]
        box = fitz.Rect(part[:4])
        value = part[4]
        for prev, current in zip(fragments, fragments[1:]):
            if _has_word_gap(prev, current):
                result.append((tuple(box), value, line))
                box = fitz.Rect(current[:4])
                value = current[4]
            else:
                box |= fitz.Rect(current[:4])
                value += current[4]
        result.append((tuple(box), value, line))
    if index != len(spans):
        return fallback
    return result


def selectable_words(page):
    """Compatibility wrapper returning just (bbox, text) pairs."""
    return [(rect, text) for rect, text, _line in selectable_word_runs(page)]
