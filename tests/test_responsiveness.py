"""Regressions for packet loss, delayed tuning replies and UI feedback."""
from collections import deque
from pathlib import Path
import struct
import os
import runpy
from unittest.mock import patch
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from civ import Civ, encode_frequency
from radio import Channel, HEADER


class Socket:
    def __init__(self):
        self.incoming = deque()
        self.sent = []

    def getsockname(self):
        return "192.0.2.10", 40000

    def send(self, data):
        self.sent.append(data)

    def recv(self, _):
        if not self.incoming:
            raise BlockingIOError
        return self.incoming.popleft()


class PacketRecovery(unittest.TestCase):
    def setUp(self):
        self.socket = Socket()
        self.channel = Channel(self.socket, 40000)
        self.channel.remote = 7

    def packet(self, seq, payload=b"payload"):
        self.socket.incoming.append(HEADER.pack(16 + len(payload), 0, seq, 7, self.channel.local) + payload)

    def test_lost_first_login_reply_is_requested_and_delivered_once(self):
        self.packet(1)
        self.channel.receive()
        self.channel.tick(1)
        requests = [HEADER.unpack_from(p) for p in self.socket.sent if HEADER.unpack_from(p)[1] == 1]
        self.assertEqual(requests[0][2], 0)
        self.packet(0, b"login")
        self.assertEqual(self.channel.receive()[1][16:], b"login")
        self.packet(0, b"login")
        self.assertIsNone(self.channel.receive())
        self.assertFalse(self.channel.missing)

    def test_tracked_transmission_starts_at_reference_sequence_one(self):
        self.channel.send(0, body=b"first", tracked=True)
        self.channel.send(0, body=b"second", tracked=True)
        self.assertEqual([HEADER.unpack_from(p)[2] for p in self.socket.sent], [1, 2])

    def test_audio_channel_does_not_insert_empty_tracked_packets(self):
        self.channel.idle_enabled = False
        self.channel.remote = 7
        self.channel.ready = True
        for i in range(80):
            now = i * 0.01
            with patch("radio.time.monotonic", return_value=now):
                self.channel.tick(now)
                if i % 2 == 0:
                    self.channel.send(0, body=b"pcm", tracked=True)
        tracked = [p for p in self.socket.sent if HEADER.unpack_from(p)[1] == 0]
        self.assertEqual(len(tracked), 40)
        self.assertTrue(all(p[16:] == b"pcm" for p in tracked))
        self.assertEqual(
            [HEADER.unpack_from(p)[2] for p in tracked], list(range(1, 41))
        )
        self.assertTrue(any(HEADER.unpack_from(p)[1] == 7 for p in self.socket.sent))

    def test_civ_idle_timer_restarts_when_a_real_payload_is_sent(self):
        self.channel.remote = 7
        self.channel.ready = True
        with patch("radio.time.monotonic", return_value=10):
            self.channel.send(0, body=b"civ", tracked=True)
        self.channel.tick(10.09)
        self.assertFalse(
            any(
                len(p) == 16 and HEADER.unpack_from(p)[1] == 0 for p in self.socket.sent
            )
        )
        self.channel.tick(10.11)
        self.assertTrue(
            any(
                len(p) == 16 and HEADER.unpack_from(p)[1] == 0 for p in self.socket.sent
            )
        )

    def test_ping_sequence_advances_only_for_the_matching_reply(self):
        self.channel.remote = 7
        self.channel.ready = True
        self.channel.idle_enabled = False
        self.channel.tick(1)
        first = next(p for p in self.socket.sent if HEADER.unpack_from(p)[1] == 7)
        self.assertEqual(HEADER.unpack_from(first)[2], 0)
        self.socket.incoming.append(
            HEADER.pack(21, 7, 0, 7, self.channel.local) + b"\x01" + first[17:]
        )
        self.channel.receive()
        self.assertEqual(self.channel.ping_seq, 1)
        self.channel.tick(1.6)
        last = self.socket.sent[-1]
        self.assertEqual(HEADER.unpack_from(last)[1:3], (7, 1))
        self.socket.incoming.append(
            HEADER.pack(21, 7, 0, 7, self.channel.local) + b"\x01" + first[17:]
        )
        self.channel.receive()
        self.assertEqual(self.channel.ping_seq, 1)

    def repair_request(self, first, last):
        self.socket.incoming.append(
            HEADER.pack(20, 1, 0, 7, self.channel.local)
            + struct.pack("<HH", first, last)
        )
        self.channel.receive()

    def fill_history(self, first, count):
        self.channel.seq = first
        for i in range(count):
            self.channel.send(0, body=bytes((i,)), tracked=True)
        self.socket.sent.clear()

    def test_radio_range_repair_includes_all_middle_packets(self):
        self.fill_history(1978, 5)
        self.repair_request(1978, 1982)
        self.assertEqual(
            [HEADER.unpack_from(p)[2] for p in self.socket.sent],
            list(range(1978, 1983)),
        )
        self.assertEqual(
            [p[16:] for p in self.socket.sent], [bytes((i,)) for i in range(5)]
        )

    def test_range_repair_wraps_through_sequence_zero(self):
        self.fill_history(65534, 4)
        self.repair_request(65534, 1)
        self.assertEqual(
            [HEADER.unpack_from(p)[2] for p in self.socket.sent], [65534, 65535, 0, 1]
        )

    def test_overlap_does_not_replay_the_same_packet_twice(self):
        self.fill_history(1, 4)
        self.socket.incoming.append(
            HEADER.pack(24, 1, 0, 7, self.channel.local)
            + struct.pack("<HHHH", 1, 3, 2, 4)
        )
        self.channel.receive()
        self.assertEqual(
            [HEADER.unpack_from(p)[2] for p in self.socket.sent], [1, 2, 3, 4]
        )

    def test_unretained_command_in_range_gets_an_idle_not_a_command_replay(self):
        self.fill_history(1, 3)
        self.channel.history.pop(2)
        self.repair_request(1, 3)
        self.assertEqual(
            [HEADER.unpack_from(p)[2] for p in self.socket.sent], [1, 2, 3]
        )
        self.assertEqual(len(self.socket.sent[1]), 16)

    def test_oversized_range_is_ignored_instead_of_amplified(self):
        self.fill_history(1, 3)
        self.repair_request(0, 65534)
        self.assertEqual(self.socket.sent, [])

    def test_untracked_zero_idle_cannot_hide_login_sequence_zero(self):
        self.packet(0, b"")
        self.channel.receive()
        self.packet(0, b"login")
        self.assertEqual(self.channel.receive()[1][16:], b"login")

    def test_missing_packets_are_repaired_across_sequence_wrap(self):
        self.packet(65534)
        self.channel.receive()
        self.packet(1)
        self.channel.receive()
        self.assertEqual(set(self.channel.missing), {65535, 0})
        self.channel.tick(1)
        request = next(p for p in self.socket.sent if HEADER.unpack_from(p)[1] == 1)
        self.assertEqual(set(v[0] for v in struct.iter_unpack("<H", request[16:])), {65535, 0})
        for seq in (65535, 0):
            self.packet(seq)
            self.assertIsNotNone(self.channel.receive())
        self.assertFalse(self.channel.missing)

    def test_placeholder_idle_cannot_hide_a_delayed_control_response(self):
        self.packet(1, b"")
        self.channel.receive()
        self.packet(1, b"login")
        self.assertEqual(self.channel.receive()[1][16:], b"login")

    def test_audio_uses_its_own_sequence_after_outer_sequence_restarts(self):
        self.channel.track_data = False
        self.packet(55, b"audio0")
        self.packet(0, b"audio1")
        self.packet(1, b"audio2")
        self.assertEqual([p[1][16:] for p in self.channel.drain()], [b"audio0", b"audio1", b"audio2"])
        self.assertFalse(self.channel.missing)

    def test_burst_is_drained_and_missing_history_gets_idle_reply(self):
        for seq in range(40):
            self.packet(seq)
        self.assertEqual(len(list(self.channel.drain())), 40)
        self.socket.incoming.append(HEADER.pack(16, 1, 999, 7, self.channel.local))
        self.assertIsNone(self.channel.receive())
        self.assertEqual(HEADER.unpack_from(self.socket.sent[-1])[1:3], (0, 999))

    def test_packet_drain_yields_to_deadlines_during_slow_processing(self):
        for seq in range(40):
            self.packet(seq)
        with patch("radio.time.monotonic", side_effect=[0, 0, .004]):
            first = list(self.channel.drain(budget=.003))
        self.assertEqual(len(first), 1)
        self.assertEqual(len(list(self.channel.drain())), 39)


class Tuning(unittest.TestCase):
    def test_tuning_preempts_polls_retries_loss_and_coalesces_new_target(self):
        class Stream:
            ready = True
            def __init__(self):
                self.sent = []
            def send(self, *_, **kwargs):
                self.sent.append(kwargs["body"][9:-1])
        stream = Stream()
        targets = deque((7_091_000,))
        civ = Civ(stream, 0xb6, lambda _: None, lambda *_: None,
                  lambda: targets.popleft() if targets else None)
        civ.open = True
        civ.tick(1)
        self.assertEqual(stream.sent[-1], b"\x05" + encode_frequency(7_091_000))
        civ.tick(1.01)
        self.assertEqual(len(stream.sent), 1)
        civ.tick(1.03)
        self.assertEqual(stream.sent[-1], b"\x03")
        targets.append(7_093_000)
        civ.tick(1.06)
        self.assertEqual(stream.sent[-1], b"\x05" + encode_frequency(7_093_000))
        civ.tick(1.09)
        civ.tick(1.27)
        self.assertEqual(stream.sent[-1], b"\x05" + encode_frequency(7_093_000))
        frame = bytes.fromhex("fefee0b603") + encode_frequency(7_093_000) + b"\xfd"
        packet = bytes(16) + b"\xc1" + struct.pack("<H", len(frame)) + bytes(2) + frame
        civ.receive(packet)
        self.assertIsNone(civ.tune_target)


class InterfaceRecovery(unittest.TestCase):
    def test_requested_frequency_stays_visible_until_radio_acknowledges(self):
        module = runpy.run_path(str(Path(__file__).resolve().parents[1] / "app/icomzero"))
        receiver = module["Receiver"]()
        receiver.thread = type("Running", (), {"is_alive": lambda self: True})()
        receiver.frequency = 7_090_000
        receiver.step = 1000  # Exercise tuning independently of saved user settings.
        receiver.tune(steps=1)
        self.assertEqual(receiver.displayed_frequency(), 7_091_000)
        receiver.frequency_changed(7_090_000)
        self.assertEqual(receiver.displayed_frequency(), 7_091_000)
        receiver.frequency_changed(7_091_000)
        self.assertIsNone(receiver.target)

    def test_cardputer_pauses_player_and_reopens_after_voice(self):
        module = runpy.run_path(str(Path(__file__).resolve().parents[1] / "app/icomzero"))
        players = []

        class Player:
            def __init__(self, *args, **kwargs):
                players.append(self)
                self.stdin = open(os.devnull, "wb")
                self.exited = self.terminated = False

            def poll(self):
                return 0 if self.exited else None

            def terminate(self):
                self.terminated = True

            def wait(self, timeout=None):
                return 0

        def listen(*args, **kwargs):
            play, voice = args[6], kwargs["voice_control"]
            play(bytes(960))
            voice.press()
            self.assertFalse(voice.pause_playback())
            self.assertTrue(players[0].terminated and players[0].stdin.closed)
            players[0].exited = True
            self.assertTrue(voice.pause_playback())
            play(bytes(960))
            self.assertEqual(len(players), 1)
            voice.release()
            play(bytes(960))
            args[4].set()

        with patch.dict(module["Receiver"].run.__globals__, {
            "listen": listen, "runtime_target": lambda: "cardputer",
        }), patch("subprocess.Popen", Player):
            receiver = module["Receiver"]()
            receiver.voice_enabled = True
            receiver.run(("192.0.2.1", 50001, "user", "password"))
        self.assertEqual(receiver.status, "Disconnected")
        self.assertEqual(len(players), 2)
        self.assertEqual(receiver.written, 1920)

    def test_transient_session_failure_reconnects_on_one_start(self):
        module = runpy.run_path(str(Path(__file__).resolve().parents[1] / "app/icomzero"))
        attempts, statuses, captured = [], [], []
        read, write = os.pipe()
        class Player:
            def __init__(self, *_, **__):
                self.stdin = os.fdopen(write, "wb", buffering=0)
            def poll(self):
                return None
            def wait(self, timeout=None):
                return 0
        def listen(*args, **kwargs):
            attempts.append(True)
            if len(attempts) == 1:
                raise module["ConnectionLost"]("lost handshake")
            args[6](bytes((1, 2)) * 100)
            args[4].set()
        try:
            with patch.dict(module["Receiver"].run.__globals__, {"listen": listen}), patch("subprocess.Popen", Player), patch("radio.connection_diagnostic"):
                receiver = module["Receiver"](statuses.append)
                receiver.muted = True
                receiver.audio_observer = captured.append
                receiver.start(("192.0.2.1", 50001, "user", "password"))
                receiver.thread.join(2)
            self.assertFalse(receiver.busy())
            self.assertEqual(len(attempts), 2)
            self.assertIn("Retrying radio setup (1)", statuses)
            self.assertEqual(receiver.written, 200)
            self.assertEqual(captured, [bytes((1, 2)) * 100])
            self.assertEqual(os.read(read, 200), bytes(200))
            self.assertEqual(receiver.status, "Disconnected")
        finally:
            os.close(read)


class ConnectionFailureDetails(unittest.TestCase):
    def test_final_error_preserves_reason_and_private_diagnostic(self):
        import tempfile
        import json

        module = runpy.run_path(
            str(Path(__file__).resolve().parents[1] / "app/icomzero")
        )

        def unavailable(*args, **kwargs):
            raise module["ConnectionLost"]("Audio channel handshake timed out")

        with tempfile.TemporaryDirectory() as root, patch.dict(
            os.environ, {"XDG_CONFIG_HOME": root}
        ), patch.dict(module["Receiver"].run.__globals__, {"listen": unavailable}):
            receiver = module["Receiver"]()
            receiver.stop.wait = lambda _: False
            receiver.run(("192.0.2.1", 50001, "alice", "secret"))
            self.assertEqual(
                receiver.status, "Connection failed: Audio channel handshake timed out"
            )
            path = Path(root) / "icomzero/connection-diagnostics.jsonl"
            records = [json.loads(line) for line in path.read_text().splitlines()]
            self.assertEqual(len(records), 16)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertNotIn("secret", path.read_text())


class StartupRecovery(unittest.TestCase):
    def module(self):
        return runpy.run_path(str(Path(__file__).resolve().parents[1]/"app/icomzero"))

    def test_one_start_recovers_after_more_than_four_failed_handshakes(self):
        import tempfile
        module=self.module();clock=[0.];attempts=[];statuses=[]
        def delayed(*args,**kwargs):
            attempts.append(True);args[5]("Finding radio")
            if len(attempts)<=5:
                clock[0]+=10
                raise module["ConnectionLost"]("Radio discovery timed out (no reply)")
            args[7](7074000);args[11]("mode",1);args[6](bytes(960));args[4].set()
        def wait(delay):clock[0]+=delay;return False
        with tempfile.TemporaryDirectory() as root,patch.dict(os.environ,{"XDG_CONFIG_HOME":root}),patch.dict(module["Receiver"].run.__globals__,{"listen":delayed}),patch("time.monotonic",side_effect=lambda:clock[0]):
            receiver=module["Receiver"](statuses.append);receiver.play_audio=False;receiver.stop.wait=wait
            receiver.run(("192.0.2.1",50001,"user","secret"))
        self.assertEqual(len(attempts),6)
        self.assertIn("Finding radio · retry 5",statuses)
        self.assertEqual(receiver.packets,1)

    def test_startup_budget_expires_without_a_fresh_manual_attempt(self):
        import tempfile
        module=self.module();clock=[0.];attempts=[]
        def unavailable(*args,**kwargs):
            attempts.append(True);clock[0]=min(clock[0]+10,kwargs["connect_deadline"])
            raise module["ConnectionLost"]("Radio discovery timed out (no reply)")
        def wait(delay):clock[0]+=delay;return False
        with tempfile.TemporaryDirectory() as root,patch.dict(os.environ,{"XDG_CONFIG_HOME":root}),patch.dict(module["Receiver"].run.__globals__,{"listen":unavailable}),patch("time.monotonic",side_effect=lambda:clock[0]):
            receiver=module["Receiver"]();receiver.stop.wait=wait
            receiver.run(("192.0.2.1",50001,"user","secret"))
        self.assertEqual(clock[0],90)
        self.assertLess(len(attempts),16)
        self.assertEqual(receiver.status,"Connection failed: Radio discovery timed out (no reply)")

    def test_unexpected_worker_error_is_visible_without_secret_details(self):
        import tempfile
        module=self.module()
        def broken(*args,**kwargs):raise TypeError("private-login-value")
        with tempfile.TemporaryDirectory() as root,patch.dict(os.environ,{"XDG_CONFIG_HOME":root}),patch.dict(module["Receiver"].run.__globals__,{"listen":broken}):
            receiver=module["Receiver"]();receiver.run(("192.0.2.1",50001,"user","secret"))
            log=(Path(root)/"icomzero/connection-diagnostics.jsonl").read_text()
        self.assertEqual(receiver.status,"Connection error (TypeError)")
        self.assertNotIn("private-login-value",log)
        self.assertNotIn("secret",log)

    def test_reconnection_after_ready_does_not_reuse_the_startup_deadline(self):
        import tempfile
        module=self.module();deadlines=[]
        def restarted(*args,**kwargs):
            deadlines.append(kwargs["connect_deadline"])
            if len(deadlines)==1:
                args[7](7074000);args[11]("mode",1);args[6](bytes(960))
                raise module["ConnectionLost"]("temporary socket error")
        with tempfile.TemporaryDirectory() as root,patch.dict(os.environ,{"XDG_CONFIG_HOME":root}),patch.dict(module["Receiver"].run.__globals__,{"listen":restarted}):
            receiver=module["Receiver"]();receiver.play_audio=False;receiver.stop.wait=lambda _:False
            receiver.run(("192.0.2.1",50001,"user","secret"))
        self.assertIsNotNone(deadlines[0]);self.assertIsNone(deadlines[1])


if __name__ == "__main__":
    unittest.main()

class AddressChangeRecovery(unittest.TestCase):
    def test_dhcp_address_change_socket_error_reconnects(self):
        import tempfile
        import errno
        module=runpy.run_path(str(Path(__file__).resolve().parents[1]/'app/icomzero'))
        attempts=[]
        def moved(*args,**kwargs):
            attempts.append(True)
            if len(attempts)==1:raise OSError(errno.EADDRNOTAVAIL,'Cannot assign requested address')
        with tempfile.TemporaryDirectory() as root,patch.dict(os.environ,{'XDG_CONFIG_HOME':root}),patch.dict(module['Receiver'].run.__globals__,{'listen':moved}):
            receiver=module['Receiver']();receiver.stop.wait=lambda _:False
            receiver.run(('192.0.2.1',50001,'test','secret'))
            self.assertEqual(len(attempts),2)
            self.assertEqual(receiver.session_revision,2)
            self.assertIn('Cannot assign requested address',(Path(root)/'icomzero/connection-diagnostics.jsonl').read_text())

    def test_pacer_disconnect_keeps_underlying_network_reason(self):
        from ft8tx import Pacer,Job
        job=Job(bytes(960),1500.5,14074000)
        p=Pacer(lambda:job,lambda value:None,lambda pcm:None,lambda dial:True,lambda:False,lambda status:None)
        p.job=job
        p.close('Radio connection lost: Cannot assign requested address')
        self.assertTrue(job.done.is_set())
        self.assertIn('Cannot assign requested address',job.error)

    def test_reconnect_forces_rx_and_preserves_latched_rf_fault(self):
        import tempfile
        import errno
        module=runpy.run_path(str(Path(__file__).resolve().parents[1]/'app/icomzero'))
        attempts=[];recovery=[]
        receiver=module['Receiver']();receiver.tx_enabled=True
        def moved(*args,**kwargs):
            attempts.append(True)
            if len(attempts)==1:
                receiver.radio_state={'tx_fault':'SWR too high'}
                raise OSError(errno.ENETUNREACH,'Network unreachable')
            recovery.extend(args[10]())
        with tempfile.TemporaryDirectory() as root,patch.dict(os.environ,{'XDG_CONFIG_HOME':root}),patch.dict(module['Receiver'].run.__globals__,{'listen':moved}):
            receiver.stop.wait=lambda _:False
            receiver.run(('192.0.2.1',50001,'test','secret'))
        self.assertIn(('force_rx',None),recovery)
        self.assertIn(('tx_fault','SWR too high'),recovery)
        self.assertEqual(receiver.radio_state['tx_fault'],'SWR too high')


class DisconnectRelease(unittest.TestCase):
    def test_release_repeats_identical_transaction_until_control_closes(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from radio import linger_disconnect

        now = [0.0]
        control = SimpleNamespace(closed=False, sock=Mock(), send=Mock())
        audio = SimpleNamespace(closed=False, send=Mock())

        def select(delay):
            now[0] += delay
            if now[0] >= 0.51:
                control.closed = True
            return []

        selector = SimpleNamespace(select=select)
        with patch("radio.time.monotonic", side_effect=lambda: now[0]):
            linger_disconnect(
                selector, [audio, control], control, b"same-token-removal"
            )
        self.assertGreaterEqual(control.sock.send.call_count, 3)
        self.assertTrue(
            all(
                c.args == (b"same-token-removal",)
                for c in control.sock.send.call_args_list
            )
        )
        self.assertLess(now[0], 1)

    def test_reconnection_waits_through_more_than_three_failed_attempts(self):
        import tempfile

        module = runpy.run_path(
            str(Path(__file__).resolve().parents[1] / "app/icomzero")
        )
        attempts = []

        def recovering(*args, **kwargs):
            attempts.append(1)
            if len(attempts) == 1:
                args[7](7074000)
                args[11]("mode", 1)
                args[6](bytes(960))
            if len(attempts) < 6:
                raise module["ConnectionLost"]("temporary network interruption")

        with tempfile.TemporaryDirectory() as root, patch.dict(
            os.environ, {"XDG_CONFIG_HOME": root}
        ), patch.dict(module["Receiver"].run.__globals__, {"listen": recovering}):
            rx = module["Receiver"]()
            rx.play_audio = False
            rx.stop.wait = lambda _: False
            rx.run(("192.0.2.1", 50001, "user", "secret"))
        self.assertEqual(len(attempts), 6)
        self.assertEqual(rx.status, "Disconnected")
