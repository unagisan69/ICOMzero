import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from radio import send_voice_frame
from voice import Control, Pacer, Microphone, capture_device, physical_key_held
from meters import Protection
from models import DEFAULT_PROFILE
from civ import Civ
import test_ft8_setup


class Mic:
    def __init__(self, rate=48000):
        self.rate, self.error = rate, ""
        self.available, self.stopped = True, False

    def ready(self):
        return self.available

    def take(self, now):
        return None if self.stopped else struct.pack("<h", 1000) * (self.rate // 100)

    def stop(self):
        self.stopped = True


class VoiceSession(unittest.TestCase):
    def make(self, frame_ms=10):
        self.control = Control()
        self.mic = Mic()
        self.state = SimpleNamespace(
            ready=False, keyed=False, off=True, restored=True, eligible=True, fault=None
        )
        self.ptt, self.packet, self.prepare, self.restore, self.fault = (
            Mock() for _ in range(5)
        )
        self.pacer = Pacer(
            self.control,
            self.prepare,
            self.restore,
            self.ptt,
            self.packet,
            lambda: self.state.ready,
            lambda: self.state.keyed,
            lambda: self.state.off,
            lambda: self.state.restored,
            lambda: self.state.eligible,
            lambda: self.state.fault,
            self.fault,
            microphone=lambda _: self.mic,
            frame_ms=frame_ms,
        )
        return self.pacer

    def start(self):
        p = self.make()
        self.control.press(0)
        p.tick(0)
        self.state.ready = True
        p.tick(0.01)
        self.state.keyed, self.state.off = True, False
        p.tick(0.02)
        return p

    def test_player_must_exit_before_microphone_starts(self):
        p = self.make()
        p.microphone = Mock(return_value=self.mic)
        self.control.pause_playback = Mock(side_effect=[False, True])
        self.control.press(0)
        p.tick(0)
        p.microphone.assert_not_called()
        self.ptt.assert_not_called()
        p.tick(0.01)
        p.microphone.assert_called_once_with(48000)

    def test_cancel_while_player_exits_never_opens_capture(self):
        p = self.make()
        self.control.pause_playback = Mock(return_value=False)
        p.microphone = Mock()
        self.control.press(0)
        p.tick(0)
        self.control.cancel()
        p.tick(0.01)
        self.assertEqual(p.phase, "idle")
        p.microphone.assert_not_called()
        self.ptt.assert_not_called()

    def test_icom_voice_pacing_jitter_and_tail(self):
        p = self.make(frame_ms=20)
        pcm = struct.pack("<h", 1000) * 960
        self.mic.take = Mock(side_effect=[pcm, pcm, pcm, None])
        p.packet = lambda frame: send_voice_frame(self.packet, frame)
        self.state.ready = self.state.keyed = True
        self.control.press(0)
        p.tick(0)
        parts = [c.args[0] for c in self.packet.call_args_list]
        self.assertEqual(list(map(len, parts)), [1364, 556])
        self.assertEqual(b"".join(parts), struct.pack("<h", 500) * 960)
        p.tick(0.015)
        self.assertEqual(self.packet.call_count, 2)
        p.tick(0.070)  # 50 ms late, within the Icom jitter allowance
        p.tick(0.071)
        self.assertEqual(self.packet.call_count, 4)
        self.control.release()
        p.tick(0.072)
        p.tick(0.085)
        self.assertEqual(self.packet.call_count, 6)
        p.tick(0.11)
        self.assertEqual(p.phase, "draining")
        p.tick(0.27)
        self.ptt.assert_called_with(False)
        self.assertEqual(p.phase, "stopping")

    def test_microphone_and_settings_and_ptt_each_gate_audio(self):
        p = self.make()
        self.mic.available = False
        self.control.press(0)
        p.tick(0)
        self.prepare.assert_not_called()
        self.ptt.assert_not_called()
        self.mic.available = True
        p.tick(0.01)
        self.prepare.assert_called_once()
        self.ptt.assert_not_called()
        self.state.ready = True
        p.tick(0.02)
        self.ptt.assert_called_once_with(True)
        self.packet.assert_not_called()
        self.state.keyed = True
        p.tick(0.03)
        self.packet.assert_called_once()

    def test_missing_microphone_never_keys_and_fresh_press_is_required(self):
        p = self.make()
        self.mic.error = "Connect a USB microphone before using PTT"
        self.control.press(0)
        p.tick(0)
        self.assertFalse(self.control.wanted)
        self.assertNotIn(((True,), {}), self.ptt.call_args_list)
        self.packet.assert_not_called()
        self.assertTrue(self.mic.stopped)
        p.tick(0.1)
        self.mic.error = ""
        self.control.heartbeat(0.2)
        p.tick(0.2)
        self.assertEqual(p.phase, "idle")
        self.assertIn("USB microphone", self.control.status)

    def test_release_and_unplug_stop_capture_and_audio_immediately(self):
        for action in ("release", "unplug", "fault", "rx"):
            with self.subTest(action=action):
                p = self.start()
                count = self.packet.call_count
                if action == "release":
                    self.control.release()
                elif action == "unplug":
                    self.mic.error = "Microphone disconnected"
                elif action == "fault":
                    self.state.fault = "SWR too high"
                else:
                    self.state.keyed = False
                p.tick(0.04)
                if action == "release":
                    self.assertEqual(p.phase, "draining")
                    p.tick(0.05)
                    p.tick(0.21)
                self.assertEqual(self.packet.call_count, count)
                self.ptt.assert_called_with(False)
                self.restore.assert_called_once()
                self.assertTrue(self.mic.stopped)
                self.assertFalse(self.control.wanted)

    def test_unconfirmed_release_blocks_rekey_and_keeps_requesting_rx(self):
        p = self.start()
        self.control.release()
        p.tick(0.03)
        self.assertFalse(self.control.press(0.04))
        p.tick(0.04)
        p.tick(0.2)
        p.tick(0.3)
        self.ptt.assert_called_with(False)
        p.tick(2.3)
        self.fault.assert_called_with("Voice PTT-off not confirmed")
        self.state.off, self.state.restored = True, False
        p.tick(2.5)
        self.fault.assert_called_with("Voice receive settings not restored")
        self.state.restored = True
        p.tick(2.6)
        self.assertEqual(p.phase, "idle")

    def test_ui_lease_and_maximum_tx_time_are_deadmen(self):
        p = self.start()
        p.tick(1.1)
        self.ptt.assert_called_with(False)
        self.assertFalse(self.control.wanted)
        p = self.start()
        self.control.heartbeat(181)
        p.tick(181)
        self.ptt.assert_called_with(False)
        self.assertFalse(self.control.wanted)

    def test_stalled_transport_never_bursts_accumulated_microphone_audio(self):
        p = self.start()
        before = self.packet.call_count
        self.control.heartbeat(0.3)
        p.tick(0.3)
        self.assertEqual(self.packet.call_count, before)
        self.assertIn("stalled", self.control.status)

    def test_packets_fit_mtu_and_microphone_gain_is_applied(self):
        p = self.start()
        for i in range(3, 203):
            now = i / 1000
            self.control.heartbeat(now)
            p.tick(now)
        self.assertLessEqual(self.packet.call_count, 20)
        for args in self.packet.call_args_list:
            self.assertEqual(args.args[0], struct.pack("<h", 500) * 480)
            self.assertLess(len(args.args[0]) + 24, 1200)

    def test_no_audio_if_ptt_confirmation_never_arrives(self):
        p = self.make()
        self.control.press(0)
        self.state.ready = True
        p.tick(0)
        self.control.heartbeat(1.01)
        p.tick(1.01)
        self.ptt.assert_called_with(False)
        self.packet.assert_not_called()
        self.assertIn("PTT not confirmed", self.control.status)

    def test_unsupported_radio_mode_cannot_open_mic_or_key(self):
        p = self.make()
        self.state.eligible = False
        self.control.press(0)
        p.tick(0)
        self.prepare.assert_not_called()
        self.ptt.assert_not_called()

    def test_radio_becoming_busy_during_microphone_setup_never_keys(self):
        p = self.make()
        self.control.press(0)
        p.tick(0)
        self.state.ready, self.state.eligible = True, False
        p.tick(0.01)
        self.assertNotIn(((True,), {}), self.ptt.call_args_list)
        self.packet.assert_not_called()

    def test_close_always_unkeys_and_closes_capture(self):
        p = self.start()
        p.close()
        self.ptt.assert_called_with(False)
        self.assertTrue(self.mic.stopped)
        self.assertFalse(self.control.wanted)

    def test_emergency_cancel_bypasses_normal_audio_drain(self):
        p = self.start()
        self.control.cancel()
        p.tick(0.03)
        self.assertEqual(p.phase, "stopping")
        self.ptt.assert_called_with(False)
        p = self.start()
        self.control.release()
        p.tick(0.03)
        self.assertEqual(p.phase, "draining")
        self.control.cancel()
        p.tick(0.04)
        self.assertEqual(p.phase, "stopping")
        self.ptt.assert_called_with(False)


class DevicesAndProtection(unittest.TestCase):
    def test_capture_uses_short_periods_and_reassembles_partial_pipe_reads(self):
        data = bytearray(bytes(range(240)) * 12 + bytes(7))
        process = Mock()

        def read(size):
            count = min(size, 17, len(data))
            result = bytes(data[:count])
            del data[:count]
            return result

        process.stdout.read.side_effect = read
        process.poll.return_value = 0
        calls = [0]

        def clock():
            calls[0] += 1
            return 0 if calls[0] == 1 else 1

        with patch("voice.threading.Thread.start"), patch(
            "voice.capture_device", return_value="plughw:1,0"
        ), patch("voice.subprocess.Popen", return_value=process) as spawn, patch(
            "voice.time.monotonic", side_effect=clock
        ):
            mic = Microphone(48000)
            mic.run()
        self.assertEqual([len(pcm) for _, pcm in mic.frames], [960, 960, 960])
        self.assertIn("--period-time=10000", spawn.call_args.args[0])
        self.assertIn("--buffer-time=100000", spawn.call_args.args[0])
        self.assertEqual(spawn.call_args.kwargs["bufsize"], 0)

    def test_es8389_uses_named_pipewire_input_and_20ms_frames(self):
        listing = SimpleNamespace(returncode=0, stdout=(
            "card 0: USB [USB audio], device 0: Capture\n"
            "card 1: ES8389Audio [ES8389-Audio], device 0: ES8389 HiFi\n"
        ))
        process = Mock()
        process.stdout.read.side_effect = [bytes(960), bytes(960), b""]
        process.poll.return_value = 0
        with patch("voice.target", return_value="cardputer"), patch(
            "voice.subprocess.run", return_value=listing
        ), patch("voice.threading.Thread.start"), patch(
            "voice.subprocess.Popen", return_value=process
        ) as spawn, patch("voice.time.monotonic", side_effect=[0, 1, 1]):
            self.assertEqual(capture_device("desktop", ""), "plughw:CARD=USB,DEV=0")
            mic = Microphone(48000, frame_ms=20)
            mic.run()
        self.assertEqual(spawn.call_args.args[0][3], "pulse")
        self.assertEqual(spawn.call_args.kwargs["env"]["PULSE_SOURCE"],
                         "alsa_input.platform-sound.stereo-fallback")
        self.assertEqual([len(frame) for _, frame in mic.frames], [1920])

    def test_desktop_prefers_usb_but_accepts_internal_hardware(self):
        result = SimpleNamespace(
            returncode=0, stdout="card 0: Internal [Codec], device 0: Capture\n"
        )
        with patch("voice.subprocess.run", return_value=result), patch(
            "voice.Path.exists", return_value=False
        ):
            self.assertEqual(
                capture_device("desktop", ""), "plughw:CARD=Internal,DEV=0"
            )
            self.assertEqual(capture_device("cardputer"), "plughw:0,0")
            result.stdout += "card 2: USB [USB Audio], device 1: USB Capture\n"
            self.assertEqual(capture_device("desktop", ""), "plughw:CARD=USB,DEV=1")
            self.assertEqual(
                capture_device("desktop", "plughw:CARD=Internal,DEV=0"),
                "plughw:CARD=Internal,DEV=0",
            )

    def test_physical_key_state_is_fail_closed(self):
        def pressed(fd, op, data, mutate):
            data[25 // 8] |= 1 << (25 % 8)

        with patch("voice.fcntl.ioctl", side_effect=pressed):
            self.assertTrue(physical_key_held(5, 25))
        with patch("voice.fcntl.ioctl", side_effect=OSError):
            self.assertFalse(physical_key_held(5, 25))

    def test_voice_allows_normal_alc_but_redline_and_swr_still_stop(self):
        g = Protection(DEFAULT_PROFILE)
        g.begin(voice=True, now=10)
        g.update("alc", 40, 10.1)
        g.update("swr", 0, 10.1)
        self.assertIsNone(g.check(10.7))
        g.update("alc", 255, 10.8)
        self.assertIn("ALC", g.check(10.8))
        g.clear()
        g.begin(voice=True, now=20)
        g.update("swr", 81, 20.1)
        self.assertIn("SWR", g.check(20.1))


class IcomVoiceSettings(unittest.TestCase):
    response = test_ft8_setup.DigitalSetup.response
    ticks = test_ft8_setup.DigitalSetup.ticks

    def setUp(self):
        test_ft8_setup.DigitalSetup.setUp(self)
        self.civ.voice_enabled = True
        self.civ.tx_source = bytes.fromhex(DEFAULT_PROFILE["tx_source"])
        self.response(self.civ.tx_source + b"\x00")
        self.response(b"\x1a\x06\x01\x01")

    def test_voice_preserves_lsb_and_restores_data_source_after_rx(self):
        self.civ.prepare_voice()
        self.response(self.civ.tx_source + b"\x00")
        self.response(b"\x1a\x06\x01\x01")
        for prefix in self.civ.tx_controls.values():
            self.response(prefix + b"\x00")
        self.ticks(10)
        self.assertIn(self.civ.tx_source + b"\x05", self.channel.sent)
        self.assertIn(b"\x1a\x06\x00\x00", self.channel.sent)
        self.assertNotIn(b"\x06\x01\x01", self.channel.sent)
        self.response(self.civ.tx_source + b"\x05")
        self.response(b"\x1a\x06\x00\x00")
        self.assertTrue(self.civ.tx_ready(14074000))
        self.civ.ptt_state = True
        self.civ.release_voice()
        self.channel.sent.clear()
        self.ticks(11)
        self.assertNotIn(self.civ.tx_source + b"\x00", self.channel.sent)
        self.civ.ptt_state = False
        self.civ.protection.trip("SWR fault")
        self.civ.tick(12)
        self.response(b"\x1c\x00\x00")
        self.ticks(12.03)
        self.assertIn(self.civ.tx_source + b"\x00", self.channel.sent)
        self.assertFalse(self.civ.voice_restored())
        self.response(self.civ.tx_source + b"\x00")
        self.response(b"\x1a\x06\x01\x01")
        self.civ.ptt_pending = False
        self.ticks(13)
        self.assertTrue(self.civ.voice_restored())


class KeyboardAndKenwood(unittest.TestCase):
    def ui(self):
        from desktop_ui import DesktopApp

        ui = DesktopApp.__new__(DesktopApp)
        control = Control()
        rx = SimpleNamespace(
            voice=control,
            busy=lambda: True,
            radio_state={"profile": DEFAULT_PROFILE, "mode": 1},
            press_voice=lambda: control.press(),
        )
        ui.sessions = SimpleNamespace(mode="radio", rx=rx)
        ui.ptt_inputs = set()
        ui.current = lambda: "radio"
        ui.mic_level = Mock()
        ui.mic_level.get.return_value = 50
        return ui, control

    def test_pointer_and_keyboard_holds_release_independently(self):
        ui, control = self.ui()
        ui.voice_press("keyboard")
        ui.voice_press("pointer")
        ui.voice_release("keyboard")
        self.assertTrue(control.wanted)
        ui.voice_release("pointer")
        self.assertFalse(control.wanted)

    def test_ft8_view_and_focus_loss_never_leave_voice_held(self):
        ui, control = self.ui()
        ui.sessions.mode = "ft8"
        with self.assertRaises(ValueError):
            ui.voice_press("keyboard")
        self.assertFalse(control.wanted)
        ui.sessions.mode = "radio"
        ui.voice_press("keyboard")
        ui.focus_path = lambda: ""
        ui.releases, ui.held = {}, {1: "ptt"}
        ui.root = Mock()
        ui.closing = False
        ui.check_focus()
        self.assertFalse(control.wanted)
        self.assertFalse(ui.ptt_inputs)

    def test_kenwood_voice_keeps_lsb_and_restores_sources(self):
        from kenwood import Cat

        sent = []
        cat = Cat(
            sent.append,
            "user",
            "password",
            False,
            lambda _: None,
            lambda *_: None,
            lambda *_: None,
            voice_enabled=True,
        )
        cat.authenticated, cat.frequency, cat.mode = True, 7100000, 0
        cat.prepare_voice()
        for c in ("MS000", "MS101", "TB0", "RT0", "XT0"):
            cat.receive(c)
        cat.tx_poll()
        self.assertIn("MS003", sent)
        self.assertFalse(any(c.startswith("OM0") for c in sent))
        for c in ("MS003", "MS103"):
            cat.receive(c)
        self.assertTrue(cat.tx_ready(7100000))
        cat.release_voice()
        cat.tx_poll()
        self.assertIn("MS000", sent)
        self.assertIn("MS101", sent)
        self.assertFalse(cat.voice_restored())
        for c in ("MS000", "MS101"):
            cat.receive(c)
        cat.tx_poll()
        self.assertTrue(cat.voice_restored())
