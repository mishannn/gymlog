// Package assets embeds the server's templates, static styles and catalog data.
package assets

import "embed"

//go:embed assets
var FS embed.FS

// Bytes returns the embedded file contents or nil when the file is missing.
func Bytes(path string) []byte {
	b, err := FS.ReadFile(path)
	if err != nil {
		return nil
	}
	return b
}
