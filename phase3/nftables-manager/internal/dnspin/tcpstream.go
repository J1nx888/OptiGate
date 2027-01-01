package dnspin

import (
	"encoding/binary"
	"time"
)

const (
	// lengthPrefixLen is the message length before each DNS message on TCP
	// (RFC 1035, section 4.2.2).
	lengthPrefixLen = 2
	// maxPartialReplies bounds the memory unfinished replies can hold.
	maxPartialReplies = 256
)

// connection is a device's end of one DNS-over-TCP connection.
type connection struct {
	device string
	port   uint16
}

// partialReply is the start of a DNS message whose rest is still to come.
type partialReply struct {
	data         []byte
	nextSequence uint32
	updated      time.Time
}

// tcpReplies puts DNS messages sent over TCP back together. A message's
// last segment completes it here before that segment is released, so the
// device can't read an answer the box hasn't.
//
// Only unfinished messages are kept: the resolver sends in order, so any
// other segment starts at a message's length prefix.
type tcpReplies struct {
	partial map[connection]partialReply
	now     func() time.Time
}

func newTCPReplies() *tcpReplies {
	return &tcpReplies{partial: map[connection]partialReply{}, now: time.Now}
}

// add takes the next segment and returns the messages it completes.
func (r *tcpReplies) add(segment tcpSegment) [][]byte {
	if len(segment.data) == 0 {
		return nil
	}

	data := segment.data
	end := segment.sequence + uint32(len(data))
	if known, ok := r.partial[segment.connection]; ok {
		if int32(end-known.nextSequence) <= 0 {
			return nil // sent again
		}
		if already := int32(known.nextSequence - segment.sequence); already >= 0 {
			data = append(known.data, data[already:]...)
		}
	}
	delete(r.partial, segment.connection)

	messages, rest := splitMessages(data)
	if len(rest) > 0 {
		r.keep(segment.connection, rest, end)
	}

	return messages
}

func (r *tcpReplies) keep(conn connection, data []byte, nextSequence uint32) {
	if len(r.partial) >= maxPartialReplies {
		r.dropOldest()
	}

	r.partial[conn] = partialReply{
		data:         append([]byte(nil), data...),
		nextSequence: nextSequence,
		updated:      r.now(),
	}
}

func (r *tcpReplies) dropOldest() {
	var oldest connection
	var oldestUpdate time.Time
	for conn, reply := range r.partial {
		if oldestUpdate.IsZero() || reply.updated.Before(oldestUpdate) {
			oldest, oldestUpdate = conn, reply.updated
		}
	}

	delete(r.partial, oldest)
}

// splitMessages separates the complete messages in `data` from the start
// of an unfinished one.
func splitMessages(data []byte) (messages [][]byte, rest []byte) {
	for len(data) >= lengthPrefixLen {
		end := lengthPrefixLen + int(binary.BigEndian.Uint16(data))
		if len(data) < end {
			break
		}
		messages = append(messages, data[lengthPrefixLen:end])
		data = data[end:]
	}

	return messages, data
}
