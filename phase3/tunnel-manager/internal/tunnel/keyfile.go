package tunnel

import (
	"errors"
	"fmt"
	"io/fs"
	"os"
	"strings"

	"golang.zx2c4.com/wireguard/wgctrl/wgtypes"
)

// KeyFile is the box's private key as the controller writes it
// (controller/tunnel_key_file.py): one base64 key, present only while the
// feature is on.
type KeyFile struct {
	path string
}

func NewKeyFile(path string) (KeyFile, error) {
	if path == "" {
		return KeyFile{}, errors.New("the key file needs a path")
	}

	return KeyFile{path: path}, nil
}

// Read returns the key, or false when there is no file.
func (k KeyFile) Read() (wgtypes.Key, bool, error) {
	raw, err := os.ReadFile(k.path)
	if errors.Is(err, fs.ErrNotExist) {
		return wgtypes.Key{}, false, nil
	}

	if err != nil {
		return wgtypes.Key{}, false, fmt.Errorf("read %s: %w", k.path, err)
	}

	key, err := wgtypes.ParseKey(strings.TrimSpace(string(raw)))
	if err != nil {
		return wgtypes.Key{}, false, fmt.Errorf("%s doesn't hold a key: %w", k.path, err)
	}

	return key, true, nil
}
