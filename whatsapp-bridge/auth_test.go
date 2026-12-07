package main

import (
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
)

func TestRequireBridgeToken(t *testing.T) {
	ok := func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(http.StatusOK) }
	cases := []struct {
		name, expected, sent string
		want                 int
	}{
		{"correct token", "s3cret", "s3cret", http.StatusOK},
		{"missing header", "s3cret", "", http.StatusUnauthorized},
		{"wrong token", "s3cret", "nope", http.StatusUnauthorized},
		{"prefix of token", "s3cret", "s3c", http.StatusUnauthorized},
		{"empty expected rejects all", "", "", http.StatusUnauthorized},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			req := httptest.NewRequest(http.MethodPost, "/api/send", nil)
			if c.sent != "" {
				req.Header.Set(BridgeTokenHeader, c.sent)
			}
			rec := httptest.NewRecorder()
			requireBridgeToken(c.expected, ok)(rec, req)
			if rec.Code != c.want {
				t.Fatalf("got %d, want %d", rec.Code, c.want)
			}
		})
	}
}

func TestLoadOrCreateBridgeToken(t *testing.T) {
	t.Setenv("WHATSAPP_BRIDGE_TOKEN", "")
	path := filepath.Join(t.TempDir(), "store", "bridge-token")

	first, err := loadOrCreateBridgeToken(path)
	if err != nil || len(first) != 64 {
		t.Fatalf("generated token %q, err %v", first, err)
	}
	info, err := os.Stat(path)
	if err != nil {
		t.Fatal(err)
	}
	if perm := info.Mode().Perm(); perm&0o077 != 0 && os.PathSeparator == '/' {
		t.Fatalf("token file too permissive: %v", perm)
	}
	second, _ := loadOrCreateBridgeToken(path)
	if second != first {
		t.Fatalf("token not reused: %q != %q", second, first)
	}

	t.Setenv("WHATSAPP_BRIDGE_TOKEN", "from-env")
	if got, _ := loadOrCreateBridgeToken(path); got != "from-env" {
		t.Fatalf("env token ignored, got %q", got)
	}
}
