package main

import (
	crand "crypto/rand"
	"crypto/subtle"
	"encoding/hex"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"strings"
)

// BridgeTokenHeader is the header every REST client must send.
const BridgeTokenHeader = "X-Bridge-Token"

// DefaultBridgeTokenFile is where the token is persisted when WHATSAPP_BRIDGE_TOKEN is not set.
const DefaultBridgeTokenFile = "store/bridge-token"

// loadOrCreateBridgeToken returns the shared secret for the REST API.
// Order: env WHATSAPP_BRIDGE_TOKEN, then the token file, else a new random
// token written to the file with 0600 permissions.
func loadOrCreateBridgeToken(path string) (string, error) {
	if t := strings.TrimSpace(os.Getenv("WHATSAPP_BRIDGE_TOKEN")); t != "" {
		return t, nil
	}
	if b, err := os.ReadFile(path); err == nil {
		if t := strings.TrimSpace(string(b)); t != "" {
			return t, nil
		}
	}
	buf := make([]byte, 32)
	if _, err := crand.Read(buf); err != nil {
		return "", fmt.Errorf("generating bridge token: %w", err)
	}
	t := hex.EncodeToString(buf)
	if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
		return "", err
	}
	if err := os.WriteFile(path, []byte(t+"\n"), 0600); err != nil {
		return "", fmt.Errorf("writing bridge token: %w", err)
	}
	return t, nil
}

// requireBridgeToken rejects requests without the right X-Bridge-Token
// (constant-time comparison). An empty expected token rejects everything.
func requireBridgeToken(token string, next http.HandlerFunc) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		got := r.Header.Get(BridgeTokenHeader)
		if token == "" || subtle.ConstantTimeCompare([]byte(got), []byte(token)) != 1 {
			http.Error(w, "Unauthorized", http.StatusUnauthorized)
			return
		}
		next(w, r)
	}
}
