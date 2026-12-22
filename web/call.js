// Shared by the caller page and the staff page: join a call and play the other voices.

async function askServer(path, options = {}) {
  const response = await fetch(path, options);
  const body = await response.json();
  if (!response.ok) throw new Error(body.detail || "Something went wrong. Try again.");
  return body;
}

async function joinCall(path, headers, onEnd) {
  const { url, token } = await askServer(path, { method: "POST", headers });
  const { Room, RoomEvent, Track } = LivekitClient;
  const room = new Room({ audioCaptureDefaults: { echoCancellation: true, noiseSuppression: true } });

  room.on(RoomEvent.TrackSubscribed, (track) => {
    if (track.kind === Track.Kind.Audio) document.body.append(track.attach());
  });
  room.on(RoomEvent.TrackUnsubscribed, (track) => track.detach().forEach((el) => el.remove()));
  room.on(RoomEvent.Disconnected, onEnd);

  await room.connect(url, token);
  try {
    await room.localParticipant.setMicrophoneEnabled(true);
  } catch {
    await room.disconnect();
    throw new Error("The microphone is blocked. Allow it in your browser, then start again.");
  }
  return room;
}

async function someoneAnswers(room, seconds = 15) {
  for (let i = 0; i < seconds * 4 && !room.remoteParticipants.size; i++) {
    if (room.state === "disconnected") return true; // the caller hung up while waiting
    await new Promise((done) => setTimeout(done, 250));
  }
  return room.remoteParticipants.size > 0;
}

function showCaptions(room, box) {
  const lines = new Map(); // one line per spoken segment, updated as words arrive
  room.registerTextStreamHandler("lk.transcription", async (reader, from) => {
    const id = reader.info.attributes?.["lk.segment_id"] || reader.info.id;
    if (!lines.has(id)) {
      const line = document.createElement("p");
      const who = document.createElement("b");
      who.textContent = from.identity === room.localParticipant.identity ? "You" : "Vaani";
      line.append(who, document.createTextNode(""));
      box.append(line);
      box.hidden = false;
      lines.set(id, line.lastChild);
    }
    const words = lines.get(id);
    let text = "";
    try {
      for await (const piece of reader) {
        text += piece;
        words.data = text;
      }
    } catch {
      // The call ended in the middle of a sentence. Keep the words that arrived.
    }
  });
}
