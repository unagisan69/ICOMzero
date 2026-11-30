import struct
import unittest
from collections import deque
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
        return self.incoming.popleft()


class IcomKeepalive(unittest.TestCase):
    def setUp(self):
        self.sock = Socket()
        self.channel = Channel(self.sock, 40000)
        self.channel.remote = 7

    def packet(self, flag=0, declared=0, seq=23, sender=7, receiver=None):
        return HEADER.pack(
            declared,
            7,
            seq,
            sender,
            self.channel.local if receiver is None else receiver,
        ) + struct.pack("<BI", flag, 123456)

    def test_zero_length_radio_ping_is_answered_with_its_sequence_and_timestamp(self):
        self.sock.incoming.append(self.packet())
        self.assertIsNotNone(self.channel.receive())
        response = self.sock.sent[-1]
        self.assertEqual(HEADER.unpack_from(response)[1:3], (7, 23))
        self.assertEqual(response[16:], struct.pack("<BI", 1, 123456))

    def test_zero_length_reply_advances_our_ping_sequence(self):
        self.sock.incoming.append(self.packet(flag=1, seq=0))
        self.channel.receive()
        self.assertEqual(self.channel.ping_seq, 1)
        self.assertFalse(self.sock.sent)

    def test_explicit_length_ping_still_works(self):
        self.sock.incoming.append(self.packet(declared=21))
        self.channel.receive()
        self.assertEqual(len(self.sock.sent), 1)

    def test_bad_lengths_and_foreign_sessions_are_not_answered(self):
        for packet in (
            self.packet(declared=20),
            self.packet()[:-1],
            self.packet() + b"X",
            self.packet(sender=8),
            self.packet(receiver=123),
        ):
            self.sock.incoming.append(packet)
            self.assertIsNone(self.channel.receive())
        self.assertFalse(self.sock.sent)
