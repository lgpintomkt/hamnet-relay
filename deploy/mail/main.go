// A single outbound B2F transaction. Only the local Unix socket is dialled.
package main

import (
    "bufio"
    "encoding/json"
    "errors"
    "fmt"
    "io"
    "log"
    "net"
    "os"
    "strings"
    "time"

    "github.com/la5nta/wl2k-go/fbb"
)

type request struct {
    Host, From, To, Subject, Body, MID string
}

type mailbox struct {
    msg *fbb.Message
    done, deferred, rejected bool
}

func (b *mailbox) Prepare() error { return nil }
func (b *mailbox) GetInboundAnswer(fbb.Proposal) fbb.ProposalAnswer { return fbb.Defer }
func (b *mailbox) ProcessInbound(...*fbb.Message) error { return errors.New("send only") }
func (b *mailbox) GetOutbound(fw ...fbb.Address) []*fbb.Message {
    if b.done || b.deferred { return nil }
    if len(fw) > 0 {
        matched := false
        for _, a := range fw {
            if a.EqualString(b.msg.To()[0].Addr) { matched = true }
        }
        if !matched { return nil }
    }
    return []*fbb.Message{b.msg}
}
func (b *mailbox) SetSent(mid string, rejected bool) {
    if mid == b.msg.MID() { b.done, b.rejected = true, rejected }
}
func (b *mailbox) SetDeferred(mid string) {
    if mid == b.msg.MID() { b.deferred = true }
}

// Preserve any B2F greeting coalesced with the last Telnet prompt.
type buffered struct {
    net.Conn
    reader *bufio.Reader
}
func (c buffered) Read(p []byte) (int, error) { return c.reader.Read(p) }

func login(c net.Conn, call string) (net.Conn, error) {
    r := bufio.NewReader(c)
    for i := 0; i < 32; i++ {
        ch, err := r.Peek(1)
        if err != nil { return nil, err }
        if ch[0] == '\n' { r.Discard(1); continue }
        if ch[0] == '[' || ch[0] == ';' { return buffered{c, r}, nil }
        line, err := r.ReadSlice('\r')
        if err != nil { return nil, err }
        prompt := strings.ToLower(strings.TrimSpace(string(line)))
        switch {
        case strings.HasPrefix(prompt, "callsign"):
            if _, err := io.WriteString(c, call+"\r"); err != nil { return nil, err }
        case strings.HasPrefix(prompt, "password"):
            // Standard public Telnet service string. Never send account passwords here.
            _, err := io.WriteString(c, "CMSTelnet\r")
            return buffered{c, r}, err
        }
    }
    return nil, errors.New("no B2F greeting")
}

func send(c net.Conn, q request) error {
    c.SetDeadline(time.Now().Add(20*time.Second))
    conn, err := login(c, q.From)
    if err != nil { return errors.New("gateway greeting failed") }
    msg := fbb.NewMessage(fbb.Private, q.From)
    msg.Header.Set(fbb.HEADER_MID, q.MID)
    msg.AddTo(q.To)
    msg.SetSubject(q.Subject)
    if err := msg.SetBody(q.Body); err != nil { return errors.New("message encoding failed") }
    if err := msg.Validate(); err != nil { return errors.New("invalid Winlink message") }
    box := &mailbox{msg: msg}
    s := fbb.NewSession(q.From, "WL2K", "", box)
    s.SetLogger(log.New(io.Discard, "", 0))
    s.SetUserAgent(fbb.UserAgent{Name: "HAMNETRelay", Version: "1.0"})
    s.SetSecureLoginHandleFunc(func(a fbb.Address) (string, error) {
        pw, e := os.ReadFile("/credentials/password")
        value := strings.TrimRight(string(pw), "\r\n")
        if e != nil || value == "" || !a.EqualString(q.From) {
            return "", errors.New("secure login required")
        }
        return value, nil
    })
    conn.SetDeadline(time.Now().Add(75*time.Second))
    _, err = s.Exchange(conn)
    if box.done {
        if box.rejected { fmt.Println("already known or rejected") } else { fmt.Println("accepted") }
        return nil
    }
    if err != nil && (fbb.IsLoginFailure(err) || strings.Contains(err.Error(), "secure login required")) {
        return errors.New("check Winlink secure login")
    }
    return errors.New("B2F transfer not acknowledged")
}

func main() {
    var q request
    if json.NewDecoder(os.Stdin).Decode(&q) != nil { log.Fatal("invalid notification") }
    addr := net.ParseIP(q.Host).To4()
    if q.Host == "cms" {
        addr = net.IP("CMS!")
    } else if addr == nil || addr[0] != 44 || addr[1] < 128 || addr[1] > 191 {
        log.Fatal("invalid HAMNET destination")
    }
    c, err := net.DialTimeout("unix", "/link/gateway.sock", 5*time.Second)
    if err != nil { log.Fatal("gateway socket unavailable") }
    defer c.Close()
    if _, err := c.Write(addr); err != nil { log.Fatal("gateway selection failed") }
    if err := send(c, q); err != nil { log.Fatal(err) }
}
