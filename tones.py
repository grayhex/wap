"""Bounded ringtone conversion. MIDI note selection uses the source tempo map."""

import ctypes
import io
import math
import struct
import tempfile
import wave
from array import array
from pathlib import Path

import mido
from werkzeug.exceptions import BadRequest

from uploads import run_video

FORMATS = ("mid", "mmf", "rtttl", "imy", "amr", "mp3")


def parse(raw):
    if len(raw) > 512000 or raw[:4] != b"MThd":
        raise BadRequest("Выберите MIDI до 500 КБ")
    try:
        song = mido.MidiFile(file=io.BytesIO(raw), charset="latin1")
        if song.type == 2 or not 0 < song.ticks_per_beat or len(song.tracks) > 128:
            raise ValueError
        return song
    except (
        struct.error,
        OverflowError,
        OSError,
        ValueError,
        IndexError,
        EOFError,
        KeyError,
    ) as exc:
        raise BadRequest("Неверный MIDI") from exc


def notes(song, track, start, duration, speed, poly, *, percussion=True):
    events = []
    for i, t in enumerate(song.tracks):
        tick = 0
        for msg in t:
            tick += msg.time
            if msg.type == "set_tempo" or (
                track in (-1, i)
                and msg.type in ("note_on", "note_off")
                and (percussion or msg.channel != 9)
            ):
                events.append((tick, i, msg))
    tempo, prev, sec = 500000, 0, 0
    playing = {}
    out = []
    end = math.inf if duration is None else start + duration * speed
    for tick, i, m in sorted(events, key=lambda x: x[0]):
        sec += mido.tick2second(tick - prev, song.ticks_per_beat, tempo)
        prev = tick
        if sec > end:
            break
        if m.type == "set_tempo":
            tempo = m.tempo
            continue
        key = (i, m.channel, m.note)
        if key in playing:
            at, velocity = playing.pop(key)
            if sec > max(start, at):
                out.append(
                    (
                        (max(start, at) - start) / speed,
                        (sec - start) / speed,
                        m.note,
                        velocity,
                    )
                )
        if m.type == "note_on" and m.velocity:
            playing[key] = (sec, m.velocity)
    for (_, _, pitch), (at, v) in playing.items():
        if duration is not None and end > at:
            out.append(((max(start, at) - start) / speed, duration, pitch, v))
    accepted = []
    active = {}
    for a, b, p, v in sorted(out, key=lambda x: (x[0], -x[2])):
        active = {k: stop for k, stop in active.items() if stop > a}
        if len(active) < poly and p not in active:
            accepted.append((a, b, p, v))
            active[p] = b
    if not accepted:
        raise BadRequest("В этом отрезке нет нот. Проверьте дорожку и начало")
    return accepted


def midi(seq):
    song = mido.MidiFile(ticks_per_beat=500)
    track = song.add_track()
    events = []
    for a, b, p, v in seq:
        events.extend(
            [(round(a * 1000), p, v), (max(round(a * 1000) + 1, round(b * 1000)), p, 0)]
        )
    prev = 0
    for tick, p, v in sorted(events):
        track.append(
            mido.Message(
                "note_on" if v else "note_off", note=p, velocity=v, time=tick - prev
            )
        )
        prev = tick
    buf = io.BytesIO()
    song.save(file=buf)
    return buf.getvalue()


def melody(seq, fmt):
    imy = fmt == "imy"
    symbols = []

    def emit(length, pitch=None):
        while length >= 0.03:
            d = min((1, 2, 4, 8, 16, 32), key=lambda d: abs(2 / d - length))
            length -= 2 / d
            if imy:
                d = d.bit_length() - 1  # iMelody uses 0..5 for whole through 32nd notes
            if pitch is None:
                symbols.append("r" + str(d) if imy else str(d) + "p")
            else:
                name = [
                    "c",
                    "c#",
                    "d",
                    "d#",
                    "e",
                    "f",
                    "f#",
                    "g",
                    "g#",
                    "a",
                    "a#",
                    "b",
                ][pitch % 12]
                octave = max(4, min(7, pitch // 12 - 1))
                symbols.append(
                    f"*{octave}" + ("#" if "#" in name else "") + name[0] + str(d)
                    if imy
                    else f"{d}{name}{octave}"
                )

    prev = 0
    for a, b, p, _ in seq:
        emit(a - prev)
        emit(max(0.04, b - a), p)
        prev = b
    if imy:
        return (
            "BEGIN:IMELODY\r\nVERSION:1.2\r\nFORMAT:CLASS1.0\r\nBEAT:120\r\nMELODY:"
            + "".join(symbols)
            + "\r\nEND:IMELODY\r\n"
        ).encode()
    return ("GPRSclub:d=4,o=5,b=120:" + ",".join(symbols)).encode()


def synth(seq):
    # Small wavetable synthesizer for phone previews, no resident SoundFont.
    samples = array("i", [0]) * int(max(b for a, b, p, v in seq) * 8000 + 1)
    for a, b, p, v in seq:
        start, stop = int(a * 8000), int(b * 8000)
        step = 440 * 2 ** ((p - 69) / 12) * math.tau / 8000
        if step >= math.pi:
            step /= 2
        for n in range(stop - start):
            samples[start + n] += int(
                45 * v * math.sin(n * step) * min(1, n / 32, (stop - start - n) / 100)
            )
    return array("h", (max(-32767, min(32767, x)) for x in samples)).tobytes()


def amr(pcm):
    lib = ctypes.CDLL("libopencore-amrnb.so.0")
    lib.Encoder_Interface_init.restype = ctypes.c_void_p
    lib.Encoder_Interface_Encode.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_void_p,
        ctypes.c_int,
    ]
    lib.Encoder_Interface_exit.argtypes = [ctypes.c_void_p]
    state = lib.Encoder_Interface_init(0)
    if not state:
        raise BadRequest("Не удалось открыть AMR")
    try:
        out = bytearray(b"#!AMR\n")
        buf = ctypes.create_string_buffer(64)
        for i in range(0, len(pcm), 320):
            frame = pcm[i : i + 320].ljust(320, b"\0")
            size = lib.Encoder_Interface_Encode(state, 7, frame, buf, 0)
            out.extend(buf.raw[:size])
        return bytes(out)
    finally:
        lib.Encoder_Interface_exit(state)


def convert(raw, ext, fmt, start, duration, speed, track, poly, preview):
    if fmt not in FORMATS:
        raise BadRequest()
    if fmt == "mmf" and duration > 15:
        raise BadRequest("Для MMF выберите до 15 секунд")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder, "in")
        if ext in ("mid", "midi"):
            seq = notes(
                parse(raw),
                track,
                start,
                duration,
                speed,
                1 if fmt in ("imy", "rtttl") else poly,
            )
            if not preview and fmt == "mid":
                return midi(seq)
            if not preview and fmt in ("rtttl", "imy"):
                return melody(seq, fmt)
            pcm = synth(seq)
        else:
            if fmt not in ("mp3", "amr", "mmf"):
                raise BadRequest("Для нотных форматов нужен MIDI")
            if ext not in ("wav", "mp3", "amr", "mmf"):
                raise BadRequest("Ожидается MIDI, WAV, AMR, MMF или MP3")
            path.write_bytes(raw)
            pcm = run_video(
                "ffmpeg",
                [
                    "-protocol_whitelist",
                    "file",
                    "-threads",
                    "1",
                    "-ss",
                    str(start),
                    "-f",
                    ext,
                    "-i",
                    str(path),
                    "-af",
                    f"atempo={speed}",
                    "-t",
                    str(duration),
                    "-ac",
                    "1",
                    "-ar",
                    "8000",
                    "-f",
                    "s16le",
                    "pipe:1",
                ],
                12,
            )
        if not pcm:
            raise BadRequest("Пустой фрагмент")
        if preview:
            buf = io.BytesIO()
            with wave.open(buf, "wb") as w:
                w.setparams((1, 2, 8000, 0, "NONE", ""))
                w.writeframes(pcm)
            return buf.getvalue()
        if fmt == "amr":
            return amr(pcm)
        path.write_bytes(pcm)
        dest = Path(folder, "out." + fmt)
        run_video(
            "ffmpeg",
            [
                "-protocol_whitelist",
                "file",
                "-f",
                "s16le",
                "-ar",
                "8000",
                "-ac",
                "1",
                "-i",
                str(path),
                "-threads",
                "1",
                str(dest),
            ],
            10,
        )
        return dest.read_bytes()
