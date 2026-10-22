package dnspin

import (
	"context"
	"encoding/binary"
	"errors"
	"reflect"
	"testing"

	"golang.org/x/net/dns/dnsmessage"
)

// reply builds an IPv4/UDP packet from AdGuard (192.168.1.200:5354) to
// `device`, carrying a DNS response built by `build`.
func reply(t *testing.T, device [4]byte, rcode dnsmessage.RCode, build func(b *dnsmessage.Builder)) []byte {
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
	packet := make([]byte, 28+len(msg))
	packet[0] = 0x45
	binary.BigEndian.PutUint16(packet[2:], uint16(len(packet)))
	packet[8] = 64
	packet[9] = 17 // UDP
	copy(packet[12:16], []byte{192, 168, 1, 250})
	copy(packet[16:20], device[:])
	binary.BigEndian.PutUint16(packet[20:], 5354)
	binary.BigEndian.PutUint16(packet[22:], 51000)
	binary.BigEndian.PutUint16(packet[24:], uint16(8+len(msg)))
	copy(packet[28:], msg)
	return packet
}

func hdr(t dnsmessage.Type) dnsmessage.ResourceHeader {
	return dnsmessage.ResourceHeader{Name: dnsmessage.MustNewName("www.example.com."), Type: t, Class: dnsmessage.ClassINET, TTL: 300}
}

var device = [4]byte{192, 168, 1, 30}

func TestAddresses_ARecordsAfterACNAME(t *testing.T) {
	packet := reply(t, device, dnsmessage.RCodeSuccess, func(b *dnsmessage.Builder) {
		must(t, b.CNAMEResource(hdr(dnsmessage.TypeCNAME), dnsmessage.CNAMEResource{CNAME: dnsmessage.MustNewName("edge.example.net.")}))
		must(t, b.AResource(hdr(dnsmessage.TypeA), dnsmessage.AResource{A: [4]byte{104, 18, 34, 202}}))
		must(t, b.AResource(hdr(dnsmessage.TypeA), dnsmessage.AResource{A: [4]byte{172, 64, 153, 54}}))
		must(t, b.AResource(hdr(dnsmessage.TypeA), dnsmessage.AResource{A: [4]byte{104, 18, 34, 202}})) // duplicate
	})
	dev, addrs, err := Addresses(packet)
	if err != nil {
		t.Fatalf("Addresses: %v", err)
	}
	if dev != "192.168.1.30" || !reflect.DeepEqual(addrs, []string{"104.18.34.202", "172.64.153.54"}) {
		t.Fatalf("got %s %v", dev, addrs)
	}
}

func TestAddresses_HTTPSRecordHints(t *testing.T) {
	packet := reply(t, device, dnsmessage.RCodeSuccess, func(b *dnsmessage.Builder) {
		must(t, b.HTTPSResource(hdr(dnsmessage.TypeHTTPS), dnsmessage.HTTPSResource{SVCBResource: dnsmessage.SVCBResource{
			Priority: 1, Target: dnsmessage.MustNewName("."),
			Params: []dnsmessage.SVCParam{
				{Key: dnsmessage.SVCParamALPN, Value: []byte{2, 'h', '2'}},
				{Key: dnsmessage.SVCParamIPv4Hint, Value: []byte{104, 18, 34, 202, 172, 64, 153, 54}},
			},
		}}))
	})
	_, addrs, err := Addresses(packet)
	if err != nil {
		t.Fatalf("Addresses: %v", err)
	}
	if !reflect.DeepEqual(addrs, []string{"104.18.34.202", "172.64.153.54"}) {
		t.Fatalf("hints = %v", addrs)
	}
}

func TestAddresses_NoAddressesForAFailedLookup(t *testing.T) {
	_, addrs, err := Addresses(reply(t, device, dnsmessage.RCodeNameError, nil))
	if err != nil || len(addrs) != 0 {
		t.Fatalf("NXDOMAIN: %v %v", addrs, err)
	}
}

func TestAddresses_RejectsNonDNSPackets(t *testing.T) {
	good := reply(t, device, dnsmessage.RCodeSuccess, nil)
	tcp := append([]byte(nil), good...)
	tcp[9] = 6
	v6 := append([]byte(nil), good...)
	v6[0] = 0x60
	for name, packet := range map[string][]byte{"tcp": tcp, "ipv6": v6, "short": good[:10], "no dns": good[:28]} {
		if _, _, err := Addresses(packet); err == nil {
			t.Errorf("%s: expected an error", name)
		}
	}
}

func TestHandle_PinsAndCounts(t *testing.T) {
	var gotDevice string
	var gotAddrs []string
	l := &Learner{Pin: func(_ context.Context, d string, a []string) error {
		gotDevice, gotAddrs = d, a
		return nil
	}}
	packet := reply(t, device, dnsmessage.RCodeSuccess, func(b *dnsmessage.Builder) {
		must(t, b.AResource(hdr(dnsmessage.TypeA), dnsmessage.AResource{A: [4]byte{93, 184, 215, 14}}))
	})
	l.handle(context.Background(), packet)
	l.handle(context.Background(), []byte{1, 2, 3})
	if gotDevice != "192.168.1.30" || !reflect.DeepEqual(gotAddrs, []string{"93.184.215.14"}) {
		t.Fatalf("pinned %s %v", gotDevice, gotAddrs)
	}
	if s := l.Stats(); s.Replies != 2 || s.Addresses != 1 || s.Failures != 1 || s.Alive {
		t.Fatalf("stats = %+v", s)
	}
}

func TestHandle_CountsAFailedPin(t *testing.T) {
	l := &Learner{Pin: func(context.Context, string, []string) error { return errors.New("nft failed") }}
	l.handle(context.Background(), reply(t, device, dnsmessage.RCodeSuccess, func(b *dnsmessage.Builder) {
		must(t, b.AResource(hdr(dnsmessage.TypeA), dnsmessage.AResource{A: [4]byte{93, 184, 215, 14}}))
	}))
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
