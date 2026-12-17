package main

import (
    "bufio"
    "io"
    "net"
    "testing"
    "time"

    "github.com/la5nta/wl2k-go/fbb"
)

func TestTelnet(t *testing.T) {
    a, b := net.Pipe()
    defer a.Close()
    defer b.Close()
    a.SetDeadline(time.Now().Add(3*time.Second))
    go func() {
        rd := bufio.NewReader(b)
        for _, pair := range [][2]string{{"Callsign :", "CT1ABC"}, {"Password :", "CMSTelnet"}} {
            io.WriteString(b, pair[0]+"\r")
            if line, _ := rd.ReadString('\r'); line != pair[1]+"\r" { return }
        }
        io.WriteString(b, "[WL2K-1.0-B2F$]\r")
    }()
    c, err := login(a, "CT1ABC")
    if err != nil { t.Fatal(err) }
    if line, _ := bufio.NewReader(c).ReadString('\r'); line != "[WL2K-1.0-B2F$]\r" { t.Fatal(line) }
}

func TestSendOnly(t *testing.T) {
    b := &mailbox{msg: fbb.NewMessage(fbb.Private, "CT1ABC")}
    b.msg.AddTo("CR7CKE")
    if b.GetInboundAnswer(fbb.Proposal{}) != fbb.Defer || len(b.GetOutbound()) != 1 { t.Fatal("mail policy") }
    b.SetSent(b.msg.MID(), false)
    if len(b.GetOutbound()) != 0 { t.Fatal("sent again") }
}

// Exercise the real protocol against a local, simulated post office during the image build.
type receiver struct {
    mailbox
    got string
}
func (r *receiver) GetOutbound(...fbb.Address) []*fbb.Message { return nil }
func (r *receiver) GetInboundAnswer(fbb.Proposal) fbb.ProposalAnswer { return fbb.Accept }
func (r *receiver) ProcessInbound(messages ...*fbb.Message) error {
    for _, m := range messages { r.got = m.MID() }
    return nil
}

func TestTransfer(t *testing.T) {
    a, b := net.Pipe()
    defer a.Close()
    defer b.Close()
    b.SetDeadline(time.Now().Add(5*time.Second))
    rx := &receiver{}
    gateway := fbb.NewSession("CR7CKE", "CT1ABC", "IM59", rx)
    gateway.IsMaster(true)
    done := make(chan error, 1)
    go func() {
        _, err := gateway.Exchange(b)
        done <- err
    }()
    q := request{From:"CT1ABC", To:"CR7CKE", Subject:"Relay test", MID:"ABCDEF123456", Body:"Local test only."}
    if err := send(a, q); err != nil { t.Fatal(err) }
    if err := <-done; err != nil { t.Fatal(err) }
    if rx.got != q.MID { t.Fatal("missing message") }
}
