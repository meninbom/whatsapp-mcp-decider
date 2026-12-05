package main

import "testing"

func TestNormalizePairPhone(t *testing.T) {
	cases := []struct {
		name, in, want string
		wantErr        bool
	}{
		{"br mobile 13 digits", "5543999999999", "5543999999999", false},
		{"min 8 digits", "12345678", "12345678", false},
		{"max 15 digits", "123456789012345", "123456789012345", false},
		{"surrounding whitespace trimmed", "  5543999999999\n", "5543999999999", false},
		{"empty", "", "", true},
		{"only spaces", "   ", "", true},
		{"plus prefix", "+5543999999999", "", true},
		{"too short 7", "1234567", "", true},
		{"too long 16", "1234567890123456", "", true},
		{"inner space", "55 43999999999", "", true},
		{"dashes", "55-43-99999-9999", "", true},
		{"parentheses", "55(43)999999999", "", true},
		{"letters", "55439999abcd", "", true},
		{"leading zero", "05543999999999", "", true},
		{"non-ascii digits", "５５４３９９９９９９９９", "", true},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			got, err := normalizePairPhone(c.in)
			if (err != nil) != c.wantErr {
				t.Fatalf("normalizePairPhone(%q) err = %v, wantErr %v", c.in, err, c.wantErr)
			}
			if got != c.want {
				t.Fatalf("normalizePairPhone(%q) = %q, want %q", c.in, got, c.want)
			}
		})
	}
}
