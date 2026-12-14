"""Offline unit tests; no Whisper model or media files required."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import sys

from transcribe import Cue, atomic_write, build_jobs, main, make_cue, render, timestamp


class TranscriptTests(unittest.TestCase):
    def test_timestamp_and_rounding(self):
        self.assertEqual(timestamp(3_661_234), '01:01:01.234')
        self.assertEqual(timestamp(100 * 3_600_000, ','), '100:00:00,000')
        cue = make_cue(SimpleNamespace(start=59.9996, end=60.0, text=' hi '))
        self.assertEqual(cue, Cue(60_000, 60_001, 'hi'))
        self.assertIsNone(make_cue(SimpleNamespace(text='  ')))

    def test_outputs(self):
        cues = [Cue(1234, 4567, 'Hello & <world> --> café.'), Cue(5000, 6000, 'Bye.')]
        self.assertEqual(render(cues, 'txt'), 'Hello & <world> --> café.\nBye.\n')
        self.assertEqual(render(cues, 'timed'), '[00:00:01] Hello & <world> --> café.\n[00:00:05] Bye.\n')
        self.assertEqual(render(cues, 'srt'), '1\n00:00:01,234 --> 00:00:04,567\nHello & <world> --> café.\n\n2\n00:00:05,000 --> 00:00:06,000\nBye.\n\n')
        self.assertEqual(render(cues, 'vtt'), 'WEBVTT\n\n1\n00:00:01.234 --> 00:00:04.567\nHello &amp; &lt;world&gt; --&gt; café.\n\n2\n00:00:05.000 --> 00:00:06.000\nBye.\n\n')
        self.assertEqual(render([], 'vtt'), 'WEBVTT\n\n')
        self.assertEqual(render([], 'srt'), '')
        self.assertIn('hello\nworld', render([Cue(0, 1000, 'hello world')], 'srt', 5))

    def test_jobs_and_atomic_output(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / '[A recording].webm'
            path.touch()
            old = path.with_suffix('.txt')
            atomic_write(old, 'old', False)
            with self.assertRaises(FileExistsError):
                atomic_write(old, 'new', False)
            self.assertEqual(old.read_text(), 'old')
            jobs, errors = build_jobs([path], ['txt', 'srt'], False)
            self.assertEqual(list(jobs[0][1]), ['srt'])
            self.assertFalse(errors)
            atomic_write(old, 'new', True)
            self.assertEqual(old.read_text(), 'new')
            second = path.with_suffix('.mp4')
            second.touch()
            jobs, errors = build_jobs([path, second], ['vtt'], False)
            self.assertEqual(len(jobs), 1)
            self.assertEqual(len(errors), 1)
            self.assertFalse(list(Path(directory).glob('*.tmp')))

    def test_main_with_mock_model(self):
        class FakeModel:
            def __init__(self, *args, **kwargs):
                pass

            def transcribe(self, path, **kwargs):
                if path.endswith('bad.webm'):
                    raise RuntimeError('test decoding failure')
                return iter([SimpleNamespace(start=0, end=1.25, text='Hello')]), SimpleNamespace(language='en', duration=1.25)

        with TemporaryDirectory() as directory, patch.dict(sys.modules, {'faster_whisper': SimpleNamespace(WhisperModel=FakeModel)}):
            bad = Path(directory) / 'bad.webm'
            good = Path(directory) / '[Good video].mp4'
            bad.touch()
            good.touch()
            self.assertEqual(main([str(bad), str(good), '--quiet']), 1)
            self.assertFalse(bad.with_suffix('.srt').exists())
            for suffix in ('.txt', '.timed.txt', '.srt', '.vtt'):
                self.assertTrue(good.with_suffix(suffix).exists())
            self.assertEqual(main([str(good), '--quiet']), 0)


if __name__ == '__main__':
    unittest.main()
