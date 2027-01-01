package dnspin

import (
	"encoding/binary"
	"math"
	"reflect"
	"testing"
	"time"
)

var client = connection{device: "192.168.1.30", port: clientPort}

// framed is DNS messages as TCP carries them, each after its length.
func framed(messages ...[]byte) []byte {
	var stream []byte
	for _, msg := range messages {
		stream = binary.BigEndian.AppendUint16(stream, uint16(len(msg)))
		stream = append(stream, msg...)
	}
	return stream
}

func asStrings(messages [][]byte) []string {
	var out []string
	for _, msg := range messages {
		out = append(out, string(msg))
	}
	return out
}

func TestTCPReplies_PutsMessagesBackTogether(t *testing.T) {
	const start = 1000
	one, two := []byte("first message"), []byte("second")
	stream := framed(one, two)
	type part struct{ from, to int }
	everyByte := make([]part, len(stream))
	for i := range stream {
		everyByte[i] = part{i, i + 1}
	}

	for name, tc := range map[string]struct {
		start uint32
		parts []part
	}{
		"both in one segment":         {start, []part{{0, len(stream)}}},
		"split inside a message":      {start, []part{{0, 5}, {5, len(stream)}}},
		"split inside a length":       {start, []part{{0, 1}, {1, len(stream)}}},
		"split between messages":      {start, []part{{0, 15}, {15, len(stream)}}},
		"byte by byte":                {start, everyByte},
		"a segment sent twice":        {start, []part{{0, 5}, {0, 5}, {5, len(stream)}}},
		"an overlapping resend":       {start, []part{{0, 5}, {0, len(stream)}}},
		"sequence numbers wrap round": {math.MaxUint32 - 3, []part{{0, 5}, {5, len(stream)}}},
	} {
		t.Run(name, func(t *testing.T) {
			replies := newTCPReplies()
			var got [][]byte
			for _, p := range tc.parts {
				got = append(got, replies.add(tcpSegment{
					connection: client, sequence: tc.start + uint32(p.from), data: stream[p.from:p.to],
				})...)
			}
			if want := asStrings([][]byte{one, two}); !reflect.DeepEqual(asStrings(got), want) {
				t.Fatalf("messages = %q, want %q", got, want)
			}
			if len(replies.partial) != 0 {
				t.Fatalf("kept %v after the last message", replies.partial)
			}
		})
	}
}

func TestTCPReplies_KeepsConnectionsApart(t *testing.T) {
	const cut = 4
	otherPort := connection{device: client.device, port: client.port + 1}
	otherDevice := connection{device: "192.168.1.31", port: client.port}
	replies := newTCPReplies()
	streams := map[connection][]byte{
		client:      framed([]byte("for client")),
		otherPort:   framed([]byte("for other port")),
		otherDevice: framed([]byte("for other device")),
	}
	for conn, stream := range streams {
		replies.add(tcpSegment{connection: conn, sequence: 1, data: stream[:cut]})
	}
	for conn, stream := range streams {
		got := replies.add(tcpSegment{connection: conn, sequence: 1 + cut, data: stream[cut:]})
		if want := []string{string(stream[lengthPrefixLen:])}; !reflect.DeepEqual(asStrings(got), want) {
			t.Errorf("%v: got %q, want %q", conn, got, want)
		}
	}
}

// A full queue lets segments past the reader (FailOpen).
func TestTCPReplies_StartsAfreshAfterAMissedSegment(t *testing.T) {
	const afterTheGap = 500
	replies := newTCPReplies()
	replies.add(tcpSegment{connection: client, sequence: 1, data: framed([]byte("never finished"))[:5]})
	got := replies.add(tcpSegment{connection: client, sequence: afterTheGap, data: framed([]byte("next"))})
	if want := []string{"next"}; !reflect.DeepEqual(asStrings(got), want) {
		t.Fatalf("got %q, want %q", got, want)
	}
}

func TestTCPReplies_DropsTheOldestUnfinishedReplyWhenFull(t *testing.T) {
	const cut = 3
	clock := time.Unix(0, 0)
	replies := newTCPReplies()
	replies.now = func() time.Time {
		clock = clock.Add(time.Second)
		return clock
	}
	stream := framed([]byte("reply"))
	for port := uint16(0); port <= maxPartialReplies; port++ {
		replies.add(tcpSegment{connection: connection{port: port}, sequence: 1, data: stream[:cut]})
	}
	if len(replies.partial) != maxPartialReplies {
		t.Fatalf("kept %d unfinished replies, want %d", len(replies.partial), maxPartialReplies)
	}
	if _, kept := replies.partial[connection{port: 0}]; kept {
		t.Fatal("the oldest unfinished reply was kept")
	}
}
