import subprocess
import threading
import unittest
import wave
from pathlib import Path
from unittest.mock import Mock, patch

from macos_audio import play_tone
from notifications import Sounds


class QuitAudio(unittest.TestCase):
    def test_notification_uses_private_wav_and_never_opens_portaudio(self):
        paths = []

        def start(args, **kwargs):
            self.assertEqual(args[0], "/usr/bin/afplay")
            path = Path(args[1])
            paths.append(path)
            self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
            with wave.open(str(path)) as source:
                self.assertEqual(
                    (
                        source.getnchannels(),
                        source.getsampwidth(),
                        source.getframerate(),
                    ),
                    (1, 2, 48000),
                )
                self.assertEqual(source.readframes(100), bytes(200))
            process = Mock()
            process.poll.return_value = 0
            return process

        with patch("macos_audio.subprocess.Popen", side_effect=start), patch(
            "macos_audio._audio"
        ) as audio:
            play_tone(bytes(200))
        audio.assert_not_called()
        self.assertFalse(paths[0].exists())

    def test_closed_notification_does_not_start_player(self):
        stop = threading.Event()
        stop.set()
        with patch("macos_audio.subprocess.Popen") as start:
            play_tone(bytes(200), stop=stop)
        start.assert_not_called()

    def test_quit_cancels_and_reaps_a_stuck_player(self):
        stop = threading.Event()
        process = Mock()
        process.poll.return_value = None
        process.wait.side_effect = [subprocess.TimeoutExpired("afplay", 0.3), 0]

        def start(*args, **kwargs):
            stop.set()
            return process

        with patch("macos_audio.subprocess.Popen", side_effect=start), patch(
            "macos_audio._audio"
        ) as audio:
            play_tone(bytes(200), stop=stop)
        process.terminate.assert_called_once()
        process.kill.assert_called_once()
        self.assertEqual(process.wait.call_count, 2)
        audio.assert_not_called()

    def test_sounds_close_waits_for_cancelled_mac_notification_worker(self):
        entered = threading.Event()
        observed = []

        def play(pcm, rate=48000, stop=None):
            entered.set()
            observed.append(stop.wait(2))

        with patch("notifications.is_macos", return_value=True), patch(
            "macos_audio.play_tone", side_effect=play
        ):
            sounds = Sounds(lambda: True)
            sounds.events.put("qso")
            self.assertTrue(entered.wait(1))
            sounds.close()
            self.assertFalse(sounds.thread.is_alive())
        self.assertEqual(observed, [True])
