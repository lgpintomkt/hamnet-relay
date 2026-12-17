// Queue one locally generated alert with the same mailbox library as Pat.
// Only the unmodified Pat executable opens a Winlink session.
package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"regexp"

	"github.com/la5nta/wl2k-go/fbb"
	"github.com/la5nta/wl2k-go/mailbox"
)

func main() {
	var q struct{ Login, From, To, Subject, Body, MID string }
	call := regexp.MustCompile("^[A-Z0-9][A-Z0-9-]{2,23}$")
	if json.NewDecoder(os.Stdin).Decode(&q) != nil || !call.MatchString(q.From) ||
		!call.MatchString(q.To) || !regexp.MustCompile("^[A-Z2-7]{12}$").MatchString(q.MID) {
		os.Exit(2)
	}
	if q.Login == "" {
		q.Login = q.From
	}
	if !call.MatchString(q.Login) {
		os.Exit(2)
	}
	msg := fbb.NewMessage(fbb.Private, q.Login)
	msg.SetFrom(q.From)
	msg.Header.Set(fbb.HEADER_MID, q.MID)
	msg.AddTo(q.To)
	msg.SetSubject(q.Subject)
	if msg.SetBody(q.Body) != nil || msg.Validate() != nil {
		os.Exit(3)
	}
	box := mailbox.NewDirHandler(filepath.Join("mail", q.Login), true)
	if box.Prepare() != nil || box.AddOut(msg) != nil {
		os.Exit(4)
	}
	queued, err := box.Outbox()
	if err != nil || len(queued) != 1 || queued[0].MID() != q.MID ||
		!queued[0].From().EqualString(q.From) || queued[0].Mbo() != q.Login ||
		queued[0].Validate() != nil || len(queued[0].To()) != 1 ||
		!queued[0].To()[0].EqualString(q.To) {
		os.Exit(5)
	}
}
