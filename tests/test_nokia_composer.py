import io
import unittest

import mido


def midi(*events, tempo=480000):
    song = mido.MidiFile()
    track = song.add_track()
    track.append(mido.MetaMessage("set_tempo", tempo=tempo))
    for pitch, ticks, gap in events:
        track.append(mido.Message("note_on", note=pitch, time=gap))
        track.append(mido.Message("note_on", note=pitch, velocity=0, time=ticks))
    raw = io.BytesIO()
    song.save(file=raw)
    return raw.getvalue()


class NokiaComposer(unittest.TestCase):
    def test_manual_example(self):
        import nokia_composer as composer

        # Nokia 3310 user guide p. 67, first line.
        symbols = (
            composer.Symbol(16, 81, True),
            composer.Symbol(16, 74),
            composer.Symbol(16, 78),
            composer.Symbol(16, 69),
            composer.Symbol(16, 74),
            composer.Symbol(16, 78),
            composer.Symbol(8, 81),
            composer.Symbol(1),
            composer.Symbol(8),
        )
        self.assertEqual(
            list(composer.keypresses(symbols)),
            list(
                zip(
                    [
                        "16.a2",
                        "16d2",
                        "16#f2",
                        "16a1",
                        "16d2",
                        "16#f2",
                        "8a2",
                        "1-",
                        "8-",
                    ],
                    ["(6)88*", "2", "4#", "6**", "2*", "4#", "69", "0999", "0888"],
                    strict=True,
                )
            ),
        )

    def test_midi_timing_pitch_and_rest(self):
        import nokia_composer as composer

        self.assertEqual(
            composer.convert(midi((76, 240, 0), (79, 480, 0), (85, 360, 480))).pairs,
            (("8e2", "38*"), ("4g2", "59"), ("4-", "0"), ("8.#c3", "(1)8#*")),
        )

    def test_tempo_change_preserves_elapsed_time(self):
        import nokia_composer as composer

        song = mido.MidiFile(file=io.BytesIO(midi((60, 480, 0), (61, 480, 0))))
        song.tracks[0].insert(3, mido.MetaMessage("set_tempo", tempo=960000))
        raw = io.BytesIO()
        song.save(file=raw)
        score = composer.convert(raw.getvalue())
        self.assertEqual(score.bpm, 125)
        self.assertEqual(score.pairs, (("4c1", "1"), ("2#c1", "19#")))

    def test_limit_with_pauses_and_transposition(self):
        import nokia_composer as composer

        score = composer.convert(midi(*[(48, 480, 480)] * 70))
        self.assertTrue(score.shortened)
        self.assertTrue(score.transposed)
        self.assertLessEqual(len(score.pairs), composer.LIMIT)
        self.assertEqual(score.notes, 25)
        self.assertEqual(score.pairs[-1][0], "4c1")
