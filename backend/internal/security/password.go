package security

import (
	"crypto/rand"
	"crypto/subtle"
	"encoding/base64"
	"encoding/hex"
	"fmt"
	"strconv"
	"strings"

	"golang.org/x/crypto/argon2"
	"golang.org/x/crypto/scrypt"
	"golang.org/x/text/unicode/norm"
)

func HashPassword(password string) string {
	salt := make([]byte, 16)
	_, _ = rand.Read(salt)
	key := argon2.IDKey([]byte(password), salt, 2, 19456, 1, 32)
	return fmt.Sprintf("$argon2id$v=19$m=19456,t=2,p=1$%s$%s",
		base64.RawStdEncoding.EncodeToString(salt),
		base64.RawStdEncoding.EncodeToString(key))
}

func decodeB64Any(s string) ([]byte, error) {
	if b, err := base64.RawStdEncoding.DecodeString(s); err == nil {
		return b, nil
	}
	return base64.StdEncoding.DecodeString(s)
}

func VerifyArgon2(password, stored string) (bool, bool) {
	parts := strings.Split(stored, "$")
	if len(parts) < 6 || parts[1] != "argon2id" {
		return false, false
	}
	var m uint32 = 65536
	var ti uint32 = 3
	var p uint8 = 4
	for _, kv := range strings.Split(parts[3], ",") {
		k, v, ok := strings.Cut(kv, "=")
		if !ok {
			continue
		}
		n, err := strconv.ParseUint(v, 10, 32)
		if err != nil {
			return false, false
		}
		switch k {
		case "m":
			m = uint32(n)
		case "t":
			ti = uint32(n)
		case "p":
			p = uint8(n)
		}
	}
	salt, err := decodeB64Any(parts[4])
	if err != nil {
		return false, false
	}
	expected, err := decodeB64Any(parts[5])
	if err != nil || len(expected) == 0 {
		return false, false
	}
	key := argon2.IDKey([]byte(password), salt, ti, m, p, uint32(len(expected)))
	valid := subtle.ConstantTimeCompare(key, expected) == 1
	needsRehash := valid && (m != 19456 || ti != 2 || p != 1 || len(key) != 32)
	return valid, needsRehash
}

func VerifyLegacyScrypt(password, stored string) bool {
	salt, expected, ok := strings.Cut(stored, ":")
	if !ok {
		return false
	}
	key, err := scrypt.Key([]byte(norm.NFKC.String(password)), []byte(salt), 16384, 16, 1, 64)
	if err != nil {
		return false
	}
	return subtle.ConstantTimeCompare([]byte(hex.EncodeToString(key)), []byte(expected)) == 1
}

func VerifyPassword(password string, stored *string) (bool, bool) {
	if stored == nil || *stored == "" {
		return false, false
	}
	s := *stored
	if strings.HasPrefix(s, "$argon2") {
		return VerifyArgon2(password, s)
	}
	valid := VerifyLegacyScrypt(password, s)
	return valid, valid
}
