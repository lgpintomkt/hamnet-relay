// 40 ms of 8 kHz mono logarithmic PCM. Both ends use the same compander.
function compressSample(x) {
  return Math.round(127 * Math.sign(x) * Math.log1p(255 * Math.min(1, Math.abs(x))) / Math.log(256));
}
function expandSample(x) {
  return Math.sign(x) * (256 ** (Math.abs(x) / 127) - 1) / 255;
}
if (typeof AudioWorkletProcessor !== "undefined") {
  registerProcessor("voice-capture", class extends AudioWorkletProcessor {
    constructor() {
      super();
      this.packet = new Int8Array(320);
      this.phase = this.sum = this.count = this.index = 0;
    }
    process(inputs) {
      const samples = inputs[0][0];
      if (!samples) return true;
      for (const x of samples) {
        this.sum += x;
        this.count++;
        this.phase += 8000;
        if (this.phase >= sampleRate) {
          this.phase -= sampleRate;
          this.packet[this.index++] = compressSample(this.sum / this.count);
          this.sum = this.count = 0;
          if (this.index === 320) {
            this.port.postMessage(this.packet.buffer);
            this.index = 0;
          }
        }
      }
      return true;
    }
  });
} else {
  window.voicePipe = function (ctx, destination, socket) {
    let source, capture, next = 0;
    const gain = ctx.createGain();
    gain.connect(destination);
    return {
      gain,
      play(data) {
        if (data.byteLength !== 320 || ctx.state !== "running" || next > ctx.currentTime + 0.24) return;
        const frame = ctx.createBuffer(1, 320, 8000);
        const pcm = frame.getChannelData(0);
        const packet = new Int8Array(data);
        for (let i = 0; i < 320; i++) pcm[i] = expandSample(Math.max(-127, packet[i]));
        const node = ctx.createBufferSource();
        node.buffer = frame;
        node.connect(gain);
        if (next < ctx.currentTime + 0.005) next = ctx.currentTime + 0.08;
        node.start(next);
        next += 0.04;
      },
      capture(stream) {
        this.mute();
        source = ctx.createMediaStreamSource(stream);
        capture = new AudioWorkletNode(ctx, "voice-capture", {channelCount: 1, channelCountMode: "explicit"});
        capture.port.onmessage = ({ data }) => {
          if (socket.readyState === 1 && socket.bufferedAmount < 1920) socket.send(data);
        };
        source.connect(capture);
        // Processor output is always silent. Keep it in the active graph.
        capture.connect(ctx.destination);
      },
      mute() {
        if (capture) {
          capture.port.onmessage = null;
          capture.port.close();
          source.disconnect();
          capture.disconnect();
          capture = source = null;
        }
      },
      close() { this.mute(); gain.disconnect(); },
    };
  };
}
