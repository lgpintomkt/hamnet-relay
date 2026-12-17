#!/usr/bin/env bash
# Read-only diagnostic for the currently connected WSL guest.
set -eu
docker exec -i hamnet-relay-disposable bash -s <<'CHECK'
set -eu
guest() {
    /relay-base/bin/adb -s 127.0.0.1:6520 shell "$@"
}
echo 'QSO One microphone permission'
guest dumpsys package com.qsoone.qso_one | grep -F 'android.permission.RECORD_AUDIO' || echo 'No RECORD_AUDIO entry'
echo 'QSO One recording and playback activity'
guest cmd appops get com.qsoone.qso_one RECORD_AUDIO
guest cmd appops get com.qsoone.qso_one PLAY_AUDIO
echo 'Android audio state'
guest dumpsys audio | grep -iE 'mic.*mute|mute.*mic|stream_music:|stream_voice_call:|mAudioMode|com\.qsoone\.qso_one' | tail -20 || true
echo 'Android media volume'
guest cmd media_session volume --stream 3 --get 2>&1 | tail -3
CHECK
