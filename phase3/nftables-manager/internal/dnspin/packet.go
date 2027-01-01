package dnspin

import (
	"encoding/binary"
	"errors"
	"net"
	"syscall"
)

const (
	ipv4Version       = 4
	ipv4MinHeaderLen  = 20
	udpHeaderLen      = 8
	tcpMinHeaderLen   = 20
	headerWordLen     = 4 // IPv4 and TCP header lengths are counted in 32-bit words
	lowerFourBits     = 15
	ipv4TotalLenAt    = 2
	ipv4ProtocolAt    = 9
	ipv4DestinationAt = 16
	tcpClientPortAt   = 2
	tcpSequenceAt     = 4
	tcpHeaderLenAt    = 12
)

// ipv4Packet is one queued DNS reply packet.
type ipv4Packet struct {
	device   string
	protocol byte
	payload  []byte
}

func newIPv4Packet(raw []byte) (ipv4Packet, error) {
	if len(raw) < ipv4MinHeaderLen || raw[0]>>4 != ipv4Version {
		return ipv4Packet{}, errors.New("not an IPv4 packet")
	}

	headerLen := int(raw[0]&lowerFourBits) * headerWordLen
	totalLen := int(binary.BigEndian.Uint16(raw[ipv4TotalLenAt:]))
	if headerLen < ipv4MinHeaderLen || totalLen < headerLen || len(raw) < totalLen {
		return ipv4Packet{}, errors.New("truncated IPv4 packet")
	}

	return ipv4Packet{
		device:   net.IP(raw[ipv4DestinationAt:ipv4MinHeaderLen]).String(),
		protocol: raw[ipv4ProtocolAt],
		payload:  raw[headerLen:totalLen],
	}, nil
}

func (p ipv4Packet) isTCP() bool { return p.protocol == syscall.IPPROTO_TCP }

// udpMessage is the DNS message a UDP packet carries.
func (p ipv4Packet) udpMessage() ([]byte, error) {
	if p.protocol != syscall.IPPROTO_UDP {
		return nil, errors.New("neither UDP nor TCP")
	}
	if len(p.payload) < udpHeaderLen {
		return nil, errors.New("truncated UDP header")
	}

	return p.payload[udpHeaderLen:], nil
}

// tcpSegment is the part of a DNS-over-TCP connection a TCP packet carries.
type tcpSegment struct {
	connection connection
	sequence   uint32
	data       []byte
}

func (p ipv4Packet) tcpSegment() (tcpSegment, error) {
	if len(p.payload) < tcpMinHeaderLen {
		return tcpSegment{}, errors.New("truncated TCP header")
	}

	headerLen := int(p.payload[tcpHeaderLenAt]>>4) * headerWordLen
	if headerLen < tcpMinHeaderLen || len(p.payload) < headerLen {
		return tcpSegment{}, errors.New("truncated TCP header")
	}

	return tcpSegment{
		connection: connection{device: p.device, port: binary.BigEndian.Uint16(p.payload[tcpClientPortAt:])},
		sequence:   binary.BigEndian.Uint32(p.payload[tcpSequenceAt:]),
		data:       p.payload[headerLen:],
	}, nil
}
