package main

import (
	"context"
	"errors"
	"fmt"
	"os"
	"strings"
	"time"

	"go.mau.fi/whatsmeow"
	waLog "go.mau.fi/whatsmeow/util/log"
)

const (
	// PairPhoneEnv opts into phone-number (8-character code) pairing instead of QR.
	PairPhoneEnv = "WHATSAPP_PAIR_PHONE"
	// PairCodeFile holds the current pairing code (relative to cwd, like qr.txt).
	PairCodeFile = "pair-code.txt"
	// QRFile holds the current QR payload in QR mode.
	QRFile = "qr.txt"

	pairTimeout     = 3 * time.Minute
	pairDisplayName = "Chrome (Linux)" // must be "Browser (OS)" with values WhatsApp accepts
)

// normalizePairPhone validates the WHATSAPP_PAIR_PHONE value: E.164 digits only
// (country code + number, no '+', no spaces), 8 to 15 digits, not starting with 0.
// Surrounding whitespace is trimmed; anything else is rejected rather than "fixed".
func normalizePairPhone(raw string) (string, error) {
	phone := strings.TrimSpace(raw)
	if phone == "" {
		return "", errors.New("empty phone number")
	}
	if strings.HasPrefix(phone, "+") {
		return "", errors.New("phone number must not start with '+'; use digits only, e.g. 5543999999999")
	}
	for _, r := range phone {
		if r < '0' || r > '9' {
			return "", fmt.Errorf("phone number must contain digits only (found %q)", r)
		}
	}
	if len(phone) < 8 || len(phone) > 15 {
		return "", fmt.Errorf("phone number must have 8 to 15 digits (got %d)", len(phone))
	}
	if phone[0] == '0' {
		return "", errors.New("phone number must start with the country code, not 0")
	}
	return phone, nil
}

func removePairingFiles() {
	_ = os.Remove(PairCodeFile)
	_ = os.Remove(QRFile)
}

// pairWithPhoneCode links a new device via the "Link with phone number" flow.
// Per whatsmeow's PairPhone docs: connect normally, wait for the first QR channel
// item (connection ready), then request the code. QR codes are ignored.
func pairWithPhoneCode(client *whatsmeow.Client, phone string, logger waLog.Logger) error {
	ctx, cancel := context.WithTimeout(context.Background(), pairTimeout)
	defer cancel()
	removePairingFiles()       // stale files; also guarantees WriteFile creates pair-code.txt with 0600
	defer removePairingFiles() // success, timeout or error: the code is single-use anyway

	// Background ctx (as in QR mode): cancelling the channel's ctx after success
	// must not race with the emitter and disconnect a freshly paired client.
	qrChan, err := client.GetQRChannel(context.Background())
	if err != nil {
		return fmt.Errorf("get QR channel: %w", err)
	}
	if err := client.Connect(); err != nil {
		return fmt.Errorf("connect: %w", err)
	}

	requested := false
	for {
		select {
		case <-ctx.Done():
			client.Disconnect()
			return errors.New("timeout waiting for pairing code to be entered on the phone")
		case evt, ok := <-qrChan:
			if !ok {
				return errors.New("pairing channel closed before success")
			}
			switch evt.Event {
			case whatsmeow.QRChannelEventCode:
				if requested {
					continue
				}
				requested = true
				code, err := client.PairPhone(ctx, phone, true, whatsmeow.PairClientChrome, pairDisplayName)
				if err != nil {
					client.Disconnect()
					return fmt.Errorf("request pairing code: %w", err)
				}
				if err := os.WriteFile(PairCodeFile, []byte(code+"\n"), 0600); err != nil {
					logger.Warnf("Failed to write %s: %v", PairCodeFile, err)
				}
				fmt.Printf("\nPAIRING CODE: %s  (WhatsApp > Linked devices > Link a device > Link with phone number instead; single use, expires in ~2 min)\n", code)
			case whatsmeow.QRChannelSuccess.Event:
				return nil
			case whatsmeow.QRChannelEventPasskeyRequest, whatsmeow.QRChannelEventPasskeyResponse:
				logger.Infof("Pairing: %s", evt.Event)
			default:
				if evt.Error != nil {
					return fmt.Errorf("pairing failed (%s): %w", evt.Event, evt.Error)
				}
				return fmt.Errorf("pairing failed: %s", evt.Event)
			}
		}
	}
}
