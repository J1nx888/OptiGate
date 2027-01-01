package dnspin

import (
	"context"
	"encoding/binary"
	"errors"
	"reflect"
	"syscall"
	"testing"

	"golang.org/x/net/dns/dnsmessage"
)

const (
	resolverPort = 5354
	clientPort   = 51000
	testQueue    = 134
)

// message builds a DNS response whose answers `build` adds.
func message(t *testing.T, rcode dnsmessage.RCode, build func(b *dnsmessage.Builder)) []byte {
	t.Helper()
	name := dnsmessage.MustNewName("www.example.com.")
	b := dnsmessage.NewBuilder(nil, dnsmessage.Header{ID: 7, Response: true, RCode: rcode})
	b.EnableCompression()
	if err := b.StartQuestions(); err != nil {
		t.Fatal(err)
	}
	if err := b.Question(dnsmessage.Question{Name: name, Type: dnsmessage.TypeA, Class: dnsmessage.ClassINET}); err != nil {
		t.Fatal(err)
	}
	if err := b.StartAnswers(); err != nil {
		t.Fatal(err)
	}
	if build != nil {
		build(&b)
	}
	msg, err := b.Finish()
	if err != nil {
		t.Fatal(err)
	}
	return msg
}

// answer is a DNS response with one A record for each of `ips`.
func answer(t *testing.T, ips ...[4]byte) []byte {
	t.Helper()
	return message(t, dnsmessage.RCodeSuccess, func(b *dnsmessage.Builder) {
		for _, ip := range ips {
			must(t, b.AResource(hdr(dnsmessage.TypeA), dnsmessage.AResource{A: ip}))
		}
	})
}

// ipPacket builds an IPv4 packet from Technitium to `device`.
func ipPacket(protocol byte, transport []byte) []byte {
	packet := make([]byte, ipv4MinHeaderLen, ipv4MinHeaderLen+len(transport))
	packet[0] = ipv4Version<<4 | ipv4MinHeaderLen/headerWordLen
	binary.BigEndian.PutUint16(packet[ipv4TotalLenAt:], uint16(cap(packet)))
	packet[ipv4ProtocolAt] = protocol
	copy(packet[ipv4DestinationAt:], device[:])
	return append(packet, transport...)
}

func udpPacket(msg []byte) []byte {
	header := make([]byte, udpHeaderLen)
	binary.BigEndian.PutUint16(header, resolverPort)
	binary.BigEndian.PutUint16(header[2:], clientPort)
	binary.BigEndian.PutUint16(header[4:], uint16(udpHeaderLen+len(msg)))
	return ipPacket(syscall.IPPROTO_UDP, append(header, msg...))
}

// tcpPacket's header carries one option word, as real ones do.
func tcpPacket(port uint16, sequence uint32, data []byte) []byte {
	header := make([]byte, tcpMinHeaderLen+headerWordLen)
	binary.BigEndian.PutUint16(header, resolverPort)
	binary.BigEndian.PutUint16(header[tcpClientPortAt:], port)
	binary.BigEndian.PutUint32(header[tcpSequenceAt:], sequence)
	header[tcpHeaderLenAt] = byte(len(header)/headerWordLen) << 4
	return ipPacket(syscall.IPPROTO_TCP, append(header, data...))
}

// pinLog is a Pinner that remembers what it was asked to pin.
type pinLog struct{ pinned []string }

func (p *pinLog) pin(_ context.Context, device string, addrs []string) error {
	for _, addr := range addrs {
		p.pinned = append(p.pinned, device+" "+addr)
	}
	return nil
}

func hdr(t dnsmessage.Type) dnsmessage.ResourceHeader {
	return dnsmessage.ResourceHeader{Name: dnsmessage.MustNewName("www.example.com."), Type: t, Class: dnsmessage.ClassINET, TTL: 300}
}

var device = [4]byte{192, 168, 1, 30}

func TestAddresses_ARecordsAfterACNAME(t *testing.T) {
	msg := message(t, dnsmessage.RCodeSuccess, func(b *dnsmessage.Builder) {
		must(t, b.CNAMEResource(hdr(dnsmessage.TypeCNAME), dnsmessage.CNAMEResource{CNAME: dnsmessage.MustNewName("edge.example.net.")}))
		must(t, b.AResource(hdr(dnsmessage.TypeA), dnsmessage.AResource{A: [4]byte{104, 18, 34, 202}}))
		must(t, b.AResource(hdr(dnsmessage.TypeA), dnsmessage.AResource{A: [4]byte{172, 64, 153, 54}}))
		must(t, b.AResource(hdr(dnsmessage.TypeA), dnsmessage.AResource{A: [4]byte{104, 18, 34, 202}})) // duplicate
	})
	addrs, err := Addresses(msg)
	if err != nil {
		t.Fatalf("Addresses: %v", err)
	}
	if !reflect.DeepEqual(addrs, []string{"104.18.34.202", "172.64.153.54"}) {
		t.Fatalf("got %v", addrs)
	}
}

func TestAddresses_HTTPSRecordHints(t *testing.T) {
	msg := message(t, dnsmessage.RCodeSuccess, func(b *dnsmessage.Builder) {
		must(t, b.HTTPSResource(hdr(dnsmessage.TypeHTTPS), dnsmessage.HTTPSResource{SVCBResource: dnsmessage.SVCBResource{
			Priority: 1, Target: dnsmessage.MustNewName("."),
			Params: []dnsmessage.SVCParam{
				{Key: dnsmessage.SVCParamALPN, Value: []byte{2, 'h', '2'}},
				{Key: dnsmessage.SVCParamIPv4Hint, Value: []byte{104, 18, 34, 202, 172, 64, 153, 54}},
			},
		}}))
	})
	addrs, err := Addresses(msg)
	if err != nil {
		t.Fatalf("Addresses: %v", err)
	}
	if !reflect.DeepEqual(addrs, []string{"104.18.34.202", "172.64.153.54"}) {
		t.Fatalf("hints = %v", addrs)
	}
}

// An SVCB record's hints count too; HTTPSResource refused the record, so
// they were skipped (internal #463).
func TestAddresses_SVCBRecordHints(t *testing.T) {
	msg := message(t, dnsmessage.RCodeSuccess, func(b *dnsmessage.Builder) {
		must(t, b.SVCBResource(hdr(dnsmessage.TypeSVCB), dnsmessage.SVCBResource{
			Priority: 1, Target: dnsmessage.MustNewName("."),
			Params: []dnsmessage.SVCParam{
				{Key: dnsmessage.SVCParamIPv4Hint, Value: []byte{104, 18, 34, 202}},
			},
		}))
		must(t, b.AResource(hdr(dnsmessage.TypeA), dnsmessage.AResource{A: [4]byte{172, 64, 153, 54}}))
	})
	addrs, err := Addresses(msg)
	if err != nil {
		t.Fatalf("Addresses: %v", err)
	}
	if !reflect.DeepEqual(addrs, []string{"104.18.34.202", "172.64.153.54"}) {
		t.Fatalf("hints = %v", addrs)
	}
}

func TestAddresses_NoAddressesForAFailedLookup(t *testing.T) {
	addrs, err := Addresses(message(t, dnsmessage.RCodeNameError, nil))
	if err != nil || len(addrs) != 0 {
		t.Fatalf("NXDOMAIN: %v %v", addrs, err)
	}
}

func TestHandle_CountsAnUnreadablePacket(t *testing.T) {
	good := udpPacket(answer(t, [4]byte{93, 184, 215, 14}))
	icmp := append([]byte(nil), good...)
	icmp[ipv4ProtocolAt] = syscall.IPPROTO_ICMP
	v6 := append([]byte(nil), good...)
	v6[0] = 6 << 4
	badTCPHeader := tcpPacket(clientPort, 1, nil)
	badTCPHeader[ipv4MinHeaderLen+tcpHeaderLenAt] = 15 << 4
	for name, packet := range map[string][]byte{
		"empty":                nil,
		"neither UDP nor TCP":  icmp,
		"ipv6":                 v6,
		"short IPv4 header":    good[:10],
		"cut off":              good[:len(good)-1],
		"no UDP header":        ipPacket(syscall.IPPROTO_UDP, nil),
		"no DNS":               udpPacket(nil),
		"no TCP header":        ipPacket(syscall.IPPROTO_TCP, nil),
		"TCP header too short": badTCPHeader,
	} {
		t.Run(name, func(t *testing.T) {
			pins := &pinLog{}
			l := NewLearner(testQueue, pins.pin)
			l.handle(context.Background(), packet)
			if s := l.Stats(); s.Replies != 1 || s.Failures != 1 || len(pins.pinned) != 0 {
				t.Fatalf("stats = %+v, pinned %v", s, pins.pinned)
			}
		})
	}
}

func TestHandle_PinsAndCounts(t *testing.T) {
	msg := answer(t, [4]byte{93, 184, 215, 14})
	for name, packet := range map[string][]byte{
		"udp": udpPacket(msg),
		"tcp": tcpPacket(clientPort, 1, framed(msg)),
	} {
		t.Run(name, func(t *testing.T) {
			pins := &pinLog{}
			l := NewLearner(testQueue, pins.pin)
			l.handle(context.Background(), packet)
			if want := []string{"192.168.1.30 93.184.215.14"}; !reflect.DeepEqual(pins.pinned, want) {
				t.Fatalf("pinned %v, want %v", pins.pinned, want)
			}
			if s := l.Stats(); s.Replies != 1 || s.Addresses != 1 || s.Failures != 0 || s.Alive {
				t.Fatalf("stats = %+v", s)
			}
		})
	}
}

// The device can read the answer once its last segment arrives, so that
// segment is the one that must pin.
func TestHandle_PinsASplitTCPReplyAtItsLastSegment(t *testing.T) {
	const cut = 20
	pins := &pinLog{}
	l := NewLearner(testQueue, pins.pin)
	stream := framed(answer(t, [4]byte{93, 184, 215, 14}))

	l.handle(context.Background(), tcpPacket(clientPort, 1, stream[:cut]))
	if len(pins.pinned) != 0 {
		t.Fatalf("pinned %v from half a reply", pins.pinned)
	}
	l.handle(context.Background(), tcpPacket(clientPort, 1+cut, stream[cut:]))
	if want := []string{"192.168.1.30 93.184.215.14"}; !reflect.DeepEqual(pins.pinned, want) {
		t.Fatalf("pinned %v, want %v", pins.pinned, want)
	}
}

// Handshakes and acknowledgements are queued too: neither a reply nor a
// failure.
func TestHandle_IgnoresATCPPacketWithoutData(t *testing.T) {
	l := NewLearner(testQueue, (&pinLog{}).pin)
	l.handle(context.Background(), tcpPacket(clientPort, 1, nil))
	if s := l.Stats(); s != (Stats{}) {
		t.Fatalf("stats = %+v", s)
	}
}

func TestHandle_CountsAFailedPin(t *testing.T) {
	l := NewLearner(testQueue, func(context.Context, string, []string) error { return errors.New("nft failed") })
	l.handle(context.Background(), udpPacket(answer(t, [4]byte{93, 184, 215, 14})))
	if s := l.Stats(); s.Failures != 1 || s.Addresses != 0 {
		t.Fatalf("stats = %+v", s)
	}
}

func must(t *testing.T, err error) {
	t.Helper()
	if err != nil {
		t.Fatal(err)
	}
}
