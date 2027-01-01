// Package netrange lists the IPv4 destinations that are never the public
// internet: the home network and other private ranges, loopback,
// link-local, shared address space, multicast and reserved.
package netrange

import "strings"

var nonPublicIPv4 = []string{
	"0.0.0.0/8",
	"10.0.0.0/8",
	"100.64.0.0/10",
	"127.0.0.0/8",
	"169.254.0.0/16",
	"172.16.0.0/12",
	"192.168.0.0/16",
	"224.0.0.0/3",
}

// NonPublicIPv4 returns the ranges as CIDR strings, in a new slice.
func NonPublicIPv4() []string {
	return append([]string(nil), nonPublicIPv4...)
}

// NonPublicIPv4Set is the ranges as an nft anonymous set,
// "{ 0.0.0.0/8, 10.0.0.0/8, ... }".
func NonPublicIPv4Set() string {
	return "{ " + strings.Join(nonPublicIPv4, ", ") + " }"
}
