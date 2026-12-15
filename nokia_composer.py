"""Render MIDI as Nokia Composer tokens and keystrokes.

The 3210, 3310 and 3330 manuals specify a quarter note on an empty score.
Duration and octave carry over. A held pitch key creates a dotted note.
"""

from dataclasses import dataclass
from functools import lru_cache

import mido
from werkzeug.exceptions import BadRequest

import tones

MODELS = ("Nokia 3210", "Nokia 3310", "Nokia 3330")
LIMIT = 50  # Conservative common budget, including rests.
LOW, HIGH = 60, 95  # Octaves 1–3 of the Composer (C4–B6 in MIDI notation).
PITCHES = ("c", "#c", "d", "#d", "e", "f", "#f", "g", "#g", "a", "#a", "b")
KEYS = dict(zip("cdefgab", "1234567", strict=True))
DURATIONS = (1, 2, 4, 8, 16, 32)
# Nokia Smart Messaging tempo table, restricted to musical speeds.
TEMPOS = (
    25,
    28,
    31,
    35,
    40,
    45,
    50,
    56,
    63,
    70,
    80,
    90,
    100,
    112,
    125,
    140,
    160,
    180,
    200,
    225,
    250,
    285,
    320,
    355,
    400,
)


@dataclass(frozen=True)
class Symbol:
    duration: int
    pitch: int | None = None
    dotted: bool = False


@dataclass(frozen=True)
class Score:
    bpm: int
    pairs: tuple[tuple[str, str], ...]
    notes: int
    shortened: bool
    transposed: bool


def keypresses(symbols):
    previous_duration, previous_octave = 4, 1
    for symbol in symbols:
        duration, pitch, dotted = symbol.duration, symbol.pitch, symbol.dotted
        steps = DURATIONS.index(duration) - DURATIONS.index(previous_duration)
        adjust = "8" * max(0, steps) + "9" * max(0, -steps)
        previous_duration = duration
        if pitch is None:
            yield f"{duration}-", "0" + adjust
            continue
        name = PITCHES[pitch % 12]
        octave = (pitch - LOW) // 12 + 1
        key = KEYS[name[-1]]
        if dotted:
            key = f"({key})"
        sharp = "#" if name.startswith("#") else ""
        keys = key + adjust + sharp + "*" * ((octave - previous_octave) % 3)
        previous_octave = octave
        yield f"{duration}{'.' if dotted else ''}{name}{octave}", keys


def initial_bpm(song):
    tempo = 500000
    for track in song.tracks:
        for msg in track:
            if msg.time:
                break
            if msg.type == "set_tempo" and msg.tempo > 0:
                tempo = msg.tempo
    return min(TEMPOS, key=lambda bpm: abs(bpm - mido.tempo2bpm(tempo)))


def convert(raw):
    song = tones.parse(raw)
    melody = tones.notes(song, -1, 0, None, 1, 1, percussion=False)
    bpm = initial_bpm(song)
    # Work in 1/64 notes, including dotted 1/32 notes. Use the actual wall-clock
    # timeline to preserve changes of speed within the single Composer tempo.
    units_per_second = bpm * 16 / 60
    lengths = [
        (64 // duration * (3 if dotted else 2) // 2, duration, dotted)
        for duration in DURATIONS
        for dotted in (False, True)
    ]
    timed = []
    position = 0
    for start, end, pitch, _ in melody:
        gap = round(start * units_per_second) - position
        # A pause uses the six undotted durations. Absorb sub-grid gaps.
        for duration in DURATIONS:
            length = 64 // duration
            count = min(max(0, gap // length), LIMIT - len(timed))
            timed.extend(Symbol(duration) for _ in range(count))
            position += count * length
            gap -= count * length
        if len(timed) >= LIMIT:
            break
        target = round(end * units_per_second) - position
        length, duration, dotted = min(
            lengths, key=lambda value: abs(value[0] - target)
        )
        timed.append(Symbol(duration, pitch, dotted))
        position += length
    else:
        return finish(bpm, timed, False)
    return finish(bpm, timed, True)


def finish(bpm, symbols, shortened):
    while symbols and symbols[-1].pitch is None:
        symbols.pop()
    pitches = [s.pitch for s in symbols if s.pitch is not None]
    if not pitches:
        raise BadRequest("В пределах лимита Composer нет нот.")
    shift = min(
        range(-72, 97, 12),
        key=lambda step: (
            sum(not LOW <= pitch + step <= HIGH for pitch in pitches),
            abs(step),
        ),
    )
    transposed = False
    adjusted = []
    for symbol in symbols:
        pitch = symbol.pitch
        if pitch is not None:
            pitch += shift
            while pitch < LOW:
                pitch += 12
            while pitch > HIGH:
                pitch -= 12
            transposed |= pitch != symbol.pitch
        adjusted.append(Symbol(symbol.duration, pitch, symbol.dotted))
    return Score(bpm, tuple(keypresses(adjusted)), len(pitches), shortened, transposed)


@lru_cache(maxsize=256)
def load(path):
    # The portal stores immutable files under their content hash.
    try:
        with path.open("rb") as source:
            return convert(source.read(512001)), ""
    except BadRequest as exc:
        return None, exc.description
